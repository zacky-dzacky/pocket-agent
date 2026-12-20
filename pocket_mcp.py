#!/data/data/com.termux/files/usr/bin/python
"""pocket MCP server (stdio, stdlib only), started by `claude -p` inside agentd.

Tools:
  approve    - the --permission-prompt-tool: asks the owner on Telegram (Approve/Deny buttons),
               hard-denies anything touching banking/payment apps, denies after a timeout.
  send_photo - send a local image (e.g. a screenshot) to the owner's Telegram chat.
  send_file  - send any local file as a document.
  notes_search / notes_related / notes_recent / remember - the second brain (notes.py).
Env from agentd: POCKET_CHAT_ID (owner chat), POCKET_RUN_ID (current job).
"""
import json, os, sys, time, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tg import Bot, load_conf, STATE

APPROVALS = os.path.join(STATE, "approvals")
TIMEOUT = 300  # seconds to wait for a tap before denying

from policy import BLOCKED, blocked_hit  # noqa: E402  (shared with agentd/automations)
import automations as auto  # noqa: E402
import notes  # noqa: E402

conf = load_conf()
bot = Bot(conf["token"])
CHAT = int(os.environ.get("POCKET_CHAT_ID") or conf["chat_id"])


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def audit(verdict, tool, inp):
    """Record every permission decision in agentd.log."""
    from datetime import datetime
    line = json.dumps(inp, ensure_ascii=False)[:160]
    with open(os.path.join(STATE, "agentd.log"), "a") as f:
        f.write(f"{datetime.now():%F %T} approval {verdict}: {tool} {line}\n")


def summarize(tool, inp):
    if tool == "Bash":
        return f"$ {inp.get('command', '')}" + (f"\n({inp['description']})" if inp.get("description") else "")
    if tool in ("Write", "Edit"):
        return f"{tool} {inp.get('file_path', '')}\n" + (inp.get("content") or inp.get("new_string") or "")[:600]
    if tool == "mcp__maestro__run":
        return "Maestro flow:\n" + json.dumps(inp, ensure_ascii=False, indent=1)[:1500]
    return json.dumps(inp, ensure_ascii=False, indent=1)[:1500]


MONEY_RE = __import__("re").compile(
    r"\b(book|booking|pesan sekarang|pesan go\w*|bayar|pay|pay now|checkout|check out|beli|buy|order|place order|top ?up|konfirmasi pembayaran|lanjut bayar)\b",
    __import__("re").I)


def money_risky(tool, inp):
    """True if the action may spend money: a Maestro tap on Book/Bayar/Pay/Checkout/Beli/Order/Top up…"""
    if tool == "mcp__maestro__run":
        y = inp.get("yaml", "") or json.dumps(inp)
        lines = y.splitlines()
        for i, line in enumerate(lines):
            low = line.lower()
            if "tap" in low and MONEY_RE.search(line):
                return True
            # a tap by screen coordinates can't be checked: treat as risky
            if "point:" in low and any("tap" in l.lower() for l in lines[max(0, i - 2):i + 1]):
                return True
        return False
    if tool == "Bash":
        c = inp.get("command", "")
        return "input tap" in c or ("input text" in c and MONEY_RE.search(c) is not None)
    return False


def approve(args):
    tool, inp = args.get("tool_name", "?"), args.get("input", {}) or {}
    blob = (tool + " " + json.dumps(inp, ensure_ascii=False)).lower()
    hit = next((b for b in BLOCKED if b in blob), None)
    if hit:
        audit(f"BLOCKED({hit})", tool, inp)
        bot.send(CHAT, f"⛔ Blocked automatically ({hit}): banking/payment apps are off limits.\n\n{summarize(tool, inp)[:800]}")
        return {"behavior": "deny", "message": f"Blocked by policy: banking/payment apps ({hit}) are never automated. Do not retry or work around this."}
    money = money_risky(tool, inp)
    kind = os.environ.get("POCKET_JOB_KIND", "chat")
    if load_conf().get("auto_approve") and not money and kind != "trigger":
        audit("auto-approved", tool, inp)
        return {"behavior": "allow", "updatedInput": inp}
    aid = uuid.uuid4().hex[:10]
    path = os.path.join(APPROVALS, aid)
    os.makedirs(APPROVALS, exist_ok=True)
    head = "⚠️ MAY SPEND MONEY — approve?" if money else (
        "🔐 Approve? (started by a notification trigger)" if kind == "trigger" else "🔐 Approve this action?")
    msg = bot.send(CHAT, f"{head}\n\n{tool}\n{summarize(tool, inp)}",
                   reply_markup={"inline_keyboard": [[
                       {"text": "✅ Approve", "callback_data": f"ap:{aid}:y"},
                       {"text": "❌ Deny", "callback_data": f"ap:{aid}:n"}]]})
    deadline = time.time() + TIMEOUT
    decision = None
    while time.time() < deadline:
        if os.path.exists(path):
            decision = open(path).read().strip()
            os.remove(path)
            break
        time.sleep(0.5)
    audit({"y": "approved", "n": "denied", None: "timeout"}[decision], tool, inp)
    if decision is None:
        try:
            bot.call("editMessageReplyMarkup", chat_id=CHAT, message_id=msg["message_id"], reply_markup={"inline_keyboard": []})
            bot.send(CHAT, "⌛ No answer in 5 min, denied.", reply_to_message_id=msg["message_id"])
        except Exception as e:
            log("timeout cleanup:", e)
        return {"behavior": "deny", "message": "The owner did not answer the approval request in time. Stop and report."}
    if decision == "y":
        return {"behavior": "allow", "updatedInput": inp}
    return {"behavior": "deny", "message": "The owner denied this action. Do not retry it; ask what to do instead."}


def send_file(args, kind):
    p = os.path.expanduser(args["path"])
    if not os.path.isfile(p):
        return f"error: no such file {p}"
    bot.send_file(CHAT, p, args.get("caption"), kind=kind)
    return f"sent {os.path.basename(p)}"


# ---------- automations (schedules + notification triggers) ----------
def _new_id():
    return uuid.uuid4().hex[:6]


def schedule_add(a):
    name, prompt = a["name"].strip(), a["prompt"].strip()
    item = {"id": _new_id(), "name": name, "prompt": prompt, "enabled": True,
            "created": time.strftime("%Y-%m-%dT%H:%M")}
    if a.get("cron"):
        auto.parse_cron(a["cron"])
        item["cron"] = " ".join(a["cron"].split())
    elif a.get("at"):
        from datetime import datetime
        at = datetime.fromisoformat(a["at"])
        if at <= datetime.now():
            raise ValueError(f"'at' {at} is in the past")
        item["at"] = at.isoformat(timespec="minutes")
    else:
        raise ValueError("give either cron (5 fields) or at (ISO local time, e.g. 2026-12-20T07:00)")
    hit = blocked_hit(prompt)
    if hit:
        raise ValueError(f"blocked by policy: banking/payment apps ({hit})")
    items = auto.read_json(auto.SCHEDULES, [])
    items.append(item)
    auto.write_json(auto.SCHEDULES, items)
    nr = auto.next_run(item)
    return f"added schedule [{item['id']}] {name}; next run {nr:%a %d %b %Y %H:%M}" if nr else f"added [{item['id']}] but it never fires: check the time"


def trigger_add(a):
    import re
    pkg = (a.get("package") or "").strip()
    if not pkg:
        raise ValueError("package is required (e.g. com.whatsapp); use recent_notifications to find it")
    hit = blocked_hit(pkg + " " + a.get("prompt", ""))
    if hit:
        raise ValueError(f"blocked by policy: banking/payment apps ({hit})")
    for k in ("title_re", "text_re"):
        if a.get(k):
            re.compile(a[k])
    action = a.get("action", "forward")
    if action not in ("forward", "agent"):
        raise ValueError("action must be 'forward' (just send it to the owner, free) or 'agent' (run Claude on it)")
    item = {"id": _new_id(), "name": a["name"].strip(), "package": pkg,
            "title_re": a.get("title_re") or None, "text_re": a.get("text_re") or None,
            "action": action, "prompt": a.get("prompt") or None,
            "cooldown_min": float(a.get("cooldown_min", 1)), "enabled": True}
    items = auto.read_json(auto.TRIGGERS, [])
    items.append(item)
    auto.write_json(auto.TRIGGERS, items)
    return f"added trigger [{item['id']}] {item['name']}"


def remove(a):
    rid = a["id"].strip()
    for path in (auto.SCHEDULES, auto.TRIGGERS):
        items = auto.read_json(path, [])
        keep = [i for i in items if i["id"] != rid]
        if len(keep) != len(items):
            auto.write_json(path, keep)
            return f"removed [{rid}]"
    return f"no automation with id {rid}"


def set_enabled(a):
    rid, on = a["id"].strip(), bool(a["enabled"])
    for path in (auto.SCHEDULES, auto.TRIGGERS):
        items = auto.read_json(path, [])
        for i in items:
            if i["id"] == rid:
                i["enabled"] = on
                auto.write_json(path, items)
                return f"[{rid}] {'enabled' if on else 'disabled'}"
    return f"no automation with id {rid}"


def recent_notifications(a):
    rows = []
    for n in auto.safe_notifications()[: int(a.get("limit", 20))]:
        rows.append(f"{n.get('packageName')} | {(n.get('title') or '')[:60]} | {(n.get('content') or '')[:80]}")
    return "Current notifications (banking apps hidden):\n" + ("\n".join(rows) or "(none)")


TOOLS = [
    {"name": "approve", "description": "Permission prompt handler (used by Claude Code itself; do not call directly).",
     "inputSchema": {"type": "object", "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"},
                                                      "tool_use_id": {"type": "string"}}, "required": ["tool_name", "input"]}},
    {"name": "send_photo", "description": "Send a local image file (e.g. a screenshot path) to the owner on Telegram.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "caption": {"type": "string"}}, "required": ["path"]}},
    {"name": "send_file", "description": "Send any local file to the owner on Telegram as a document.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "caption": {"type": "string"}}, "required": ["path"]}},
    {"name": "schedule_add", "description": "Create a scheduled task: at the given time the agent runs `prompt` unattended and sends the owner the result. Use cron for repeating (5 fields, local time, e.g. '0 7 * * 1-5' = weekdays 07:00) or at for one-shot (ISO local time). In prompt, say 'reply SILENT if ...' to only message when something is true.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "prompt": {"type": "string"},
                     "cron": {"type": "string"}, "at": {"type": "string"}}, "required": ["name", "prompt"]}},
    {"name": "trigger_add", "description": "Create a notification trigger. When a new Android notification from `package` matches title_re/text_re (case-insensitive regex, optional), either forward it to the owner on Telegram (action=forward, free) or run the agent with `prompt` plus the notification (action=agent). cooldown_min limits how often it fires.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "package": {"type": "string"},
                     "title_re": {"type": "string"}, "text_re": {"type": "string"},
                     "action": {"type": "string", "enum": ["forward", "agent"]}, "prompt": {"type": "string"},
                     "cooldown_min": {"type": "number"}}, "required": ["name", "package"]}},
    {"name": "automations_list", "description": "List all schedules and notification triggers with ids and next run times.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "automation_remove", "description": "Delete a schedule or trigger by id.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "automation_enable", "description": "Turn a schedule or trigger on or off by id.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}, "enabled": {"type": "boolean"}}, "required": ["id", "enabled"]}},
    {"name": "notes_search", "description": "Search the owner's long-term notes (second brain) by words; ranked, with snippets and note paths. Use before answering questions about the owner, their people, plans or past chats.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["query"]}},
    {"name": "notes_related", "description": "Knowledge-graph hop for one note (name or path): notes it links to, notes linking to it ([[wikilinks]] backlinks), and notes sharing its tags.",
     "inputSchema": {"type": "object", "properties": {"note": {"type": "string"}}, "required": ["note"]}},
    {"name": "notes_recent", "description": "Notes changed in the last N days (default 7).",
     "inputSchema": {"type": "object", "properties": {"days": {"type": "number"}}}},
    {"name": "remember", "description": "Save a lasting fact or preference to the notes: appends a dated line to `note` (a person/place/project name; created if missing) or to Inbox. Use [[Name]] in the fact to link other notes. Refuses passwords, PINs, OTPs, card numbers.",
     "inputSchema": {"type": "object", "properties": {"fact": {"type": "string"}, "note": {"type": "string"},
                     "tags": {"type": "array", "items": {"type": "string"}}}, "required": ["fact"]}},
    {"name": "recent_notifications", "description": "Show current Android notifications (package | title | text), to find the package name and wording for a trigger. Banking apps are hidden.",
     "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
]


def handle(m):
    meth, mid = m.get("method"), m.get("id")
    if meth == "initialize":
        return {"protocolVersion": m["params"].get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "pocket", "version": "0.1"}}
    if meth == "tools/list":
        return {"tools": TOOLS}
    if meth == "tools/call":
        name, args = m["params"]["name"], m["params"].get("arguments", {}) or {}
        try:
            if name == "approve":
                out = json.dumps(approve(args))
            elif name in ("send_photo", "send_file"):
                out = send_file(args, "photo" if name == "send_photo" else "document")
            elif name == "schedule_add":
                out = schedule_add(args)
            elif name == "trigger_add":
                out = trigger_add(args)
            elif name == "automations_list":
                out = auto.summary()
            elif name == "automation_remove":
                out = remove(args)
            elif name == "automation_enable":
                out = set_enabled(args)
            elif name.startswith("notes_") or name == "remember":
                if not notes.enabled():
                    raise ValueError("notes are turned off (config notes_enabled=false)")
                if name == "notes_search":
                    out = notes.search(args["query"], args.get("limit", 8))
                elif name == "notes_related":
                    out = notes.related(args["note"])
                elif name == "notes_recent":
                    out = notes.recent(args.get("days", 7))
                elif name == "remember":
                    out = notes.remember(args["fact"], args.get("note"), args.get("tags"))
                else:
                    raise ValueError(f"unknown tool {name}")
            elif name == "recent_notifications":
                out = recent_notifications(args)
            else:
                raise ValueError(f"unknown tool {name}")
            return {"content": [{"type": "text", "text": out}]}
        except Exception as e:
            log("tool error:", repr(e))
            if name == "approve":  # fail closed
                return {"content": [{"type": "text", "text": json.dumps({"behavior": "deny", "message": f"approval failed: {e}"})}]}
            return {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
    if meth == "ping":
        return {}
    if mid is not None:
        raise LookupError(meth)
    return None


for line in sys.stdin:
    try:
        m = json.loads(line)
    except ValueError:
        continue
    if "id" not in m:  # notification
        continue
    try:
        res = {"jsonrpc": "2.0", "id": m["id"], "result": handle(m)}
    except LookupError as e:
        res = {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": f"method not found: {e}"}}
    sys.stdout.write(json.dumps(res) + "\n")
    sys.stdout.flush()
