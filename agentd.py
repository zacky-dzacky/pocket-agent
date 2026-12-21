#!/data/data/com.termux/files/usr/bin/python
"""agentd: Pocket Agent's Telegram gateway. Long-polls the bot, runs each message through
headless `claude -p` (+ maestro mcp + pocket mcp for approvals), replies in the chat.

Only the paired owner chat is served. Commands: /new /stop /status /budget /jobs /pause /resume /help. /pair <code> to pair.
Also runs automations (automations.py): schedules and notification triggers.
"""
import json, os, random, signal, subprocess, sys, threading, time, traceback, uuid, queue
from datetime import date, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tg import Bot, load_conf, save_conf, STATE
import automations
import notes

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
SESSION = os.path.join(STATE, "session.json")
OFFSET = os.path.join(STATE, "tg-offset")
APPROVALS = os.path.join(STATE, "approvals")
LOG = os.path.join(STATE, "agentd.log")
COST = os.path.join(STATE, "cost.json")
INBOX = os.path.join(STATE, "inbox")
MCP = os.path.join(HERE, "mcp.json")
JOB_TIMEOUT = 15 * 60

SAFE_TOOLS = [  # run without asking; everything else goes to Approve/Deny on Telegram
    "Read", "Glob", "Grep", "WebSearch", "WebFetch", "TodoWrite",
    "mcp__maestro__list_devices", "mcp__maestro__inspect_screen", "mcp__maestro__take_screenshot",
    "mcp__maestro__cheat_sheet", "mcp__pocket__send_photo", "mcp__pocket__send_file",
    "mcp__pocket__automations_list", "mcp__pocket__recent_notifications",
    "mcp__pocket__notes_search", "mcp__pocket__notes_related", "mcp__pocket__notes_recent", "mcp__pocket__remember",
    "Bash(date)", "Bash(termux-battery-status)", "Bash(termux-wifi-connectioninfo)",
    "Bash(adb -s 127.0.0.1:5555 exec-out screencap -p:*)", "Bash(settings get:*)",
]
SYSTEM = """You are Pocket Agent, the owner's personal agent running on their Android phone (Termux) and \
reached through Telegram. Replies are read on a phone: plain text, short, no markdown tables or headers.
- Phone control: use the maestro MCP tools on device 127.0.0.1:5555 (inspect_screen before acting; \
finish by pressing Home unless told otherwise). Prefer the existing skills (see ~/.claude/skills) when one fits.
- To show the owner the screen: `adb -s 127.0.0.1:5555 exec-out screencap -p > $PREFIX/tmp/shot.png`, then mcp__pocket__send_photo.
- Approvals: depending on the owner's setting, actions run automatically or go to the owner for Approve/Deny; taps that may spend money \
(Book, Bayar, Pay, Checkout, Beli, Order, Top up) always ask. If denied, do not retry or work around it. Never split or rename a paying step to avoid the check.
- NEVER open, read or operate banking, payment or e-wallet apps (see the blocklist in policy.py). Refuse and say so.
- Before sending a message to someone, deleting things, or spending money, state exactly what you will do and wait for the owner's go-ahead in chat.
- Automations: for "every day at…", "remind me at…", "every hour check…" use mcp__pocket__schedule_add (cron in local time, or at for one-shot); \
for "when I get a notification from…" use mcp__pocket__trigger_add (find the package with recent_notifications; prefer action=forward \
unless the owner wants it analysed). Confirm what you created with its id and next run.
- If something fails, say what you saw; do not guess. Today is {today}."""

work = queue.Queue()
current = {"proc": None, "started": None, "text": None}
lock = threading.Lock()


def log(*a):
    line = f"{datetime.now():%F %T} " + " ".join(str(x) for x in a)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def read_json(p, default):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(p, obj):
    with open(p + ".tmp", "w") as f:
        json.dump(obj, f)
    os.replace(p + ".tmp", p)


DEFAULT_BUDGET = 5.0      # USD per day; config: daily_budget_usd (0 = no limit)


def budget():
    return float(load_conf().get("daily_budget_usd", DEFAULT_BUDGET) or 0)


def spent_today():
    c = read_json(COST, {})
    return c.get("usd", 0.0) if c.get("date") == str(date.today()) else 0.0


def add_cost(usd):
    write_json(COST, {"date": str(date.today()), "usd": round(spent_today() + (usd or 0), 4)})


def budget_line():
    b = budget()
    return f"Spent today: ${spent_today():.2f}" + (f" of ${b:.2f} budget" if b else " (no budget limit)")


def over_budget():
    b = budget()
    return b and spent_today() >= b


IDLE_RESET_MIN = 30        # new conversation after this many idle minutes (config: idle_reset_min)
MAX_CONTEXT = 80_000       # new conversation once context passes this many tokens (config: max_context_tokens)
PROJECT_DIR = os.path.join(HOME, ".claude", "projects", "".join(c if c.isalnum() else "-" for c in HOME))


def session_id(reset=False):
    """Current chat session id, or None to start fresh. Also returns why it was reset (or "")."""
    s = read_json(SESSION, {})
    conf = load_conf()
    why = ""
    if reset:
        why = "manual"
    elif s.get("sid"):
        idle = (time.time() - s.get("last", time.time())) / 60
        if s.get("date") != str(date.today()):
            why = "new day"
        elif idle > conf.get("idle_reset_min", IDLE_RESET_MIN):
            why = f"idle {idle:.0f} min"
        elif s.get("ctx", 0) > conf.get("max_context_tokens", MAX_CONTEXT):
            why = f"context {s['ctx'] // 1000}k tokens"
    if why:
        if s.get("sid"):
            log(f"session reset ({why}) after {s.get('ctx', 0) // 1000}k tokens")
        s = {"date": str(date.today()), "sid": None}
        write_json(SESSION, s)
    return s.get("sid"), why


def context_tokens(sid):
    """Size of the conversation's context as of its last reply (from the session transcript)."""
    last = None
    try:
        with open(os.path.join(PROJECT_DIR, f"{sid}.jsonl")) as f:
            for line in f:
                if '"usage"' not in line:
                    continue
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                u = (m.get("message") or {}).get("usage") if m.get("type") == "assistant" else None
                if u:
                    last = u
    except OSError:
        return 0
    if not last:
        return 0
    return last.get("input_tokens", 0) + last.get("cache_read_input_tokens", 0) + last.get("cache_creation_input_tokens", 0)


def typing(bot, chat, stop):
    while not stop.wait(4.5):
        try:
            bot.call("sendChatAction", chat_id=chat, action="typing", http_timeout=10)
        except Exception:
            pass


def notes_line():
    try:
        p = notes.system_prompt()
        return "\n" + p if p else ""
    except Exception as e:
        log("notes disabled for this run:", e)
        return ""


def run_claude(bot, chat, text, fresh=False, system_extra="", kind="chat"):
    """fresh=True: one-off session (automations), doesn't touch the chat session."""
    sid, why = (None, "") if fresh else session_id()
    cmd = ["claude", "-p", text, "--output-format", "json",
           "--strict-mcp-config", "--mcp-config", MCP,
           "--permission-prompt-tool", "mcp__pocket__approve",
           "--allowedTools", ",".join(SAFE_TOOLS + load_conf().get("extra_allowed_tools", [])),
           "--append-system-prompt", SYSTEM.format(today=f"{datetime.now():%A %d %B %Y %H:%M}") + notes_line()
           + ("\n" + system_extra if system_extra else "")]
    cmd += ["--resume", sid] if sid else ["--session-id", str(uuid.uuid4())]
    env = dict(os.environ, POCKET_CHAT_ID=str(chat), POCKET_JOB_KIND=kind)
    stop = threading.Event()
    if not fresh:
        threading.Thread(target=typing, args=(bot, chat, stop), daemon=True).start()
    try:
        if not fresh:
            bot.call("sendChatAction", chat_id=chat, action="typing", http_timeout=10)
        p = subprocess.Popen(cmd, cwd=HOME, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        with lock:
            current.update(proc=p, started=time.time(), text=text)
        try:
            out, err = p.communicate(timeout=JOB_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGTERM)
            out, err = p.communicate()
            return "⌛ Took longer than 15 min, stopped."
        if p.returncode < 0 or p.returncode in (130, 137, 143):
            return "🛑 Stopped."
        try:
            r = json.loads(out)
        except ValueError:
            log("claude bad output rc", p.returncode, out[-500:], err[-1500:])
            if sid and "No conversation found" in (out + err):
                session_id(reset=True)
                return "⚠️ Session expired, started fresh. Please send that again."
            return f"⚠️ claude failed (rc {p.returncode}): {(err or out)[-800:]}"
        if r.get("session_id") and not fresh:
            ctx = context_tokens(r["session_id"])
            write_json(SESSION, {"date": str(date.today()), "sid": r["session_id"], "last": time.time(), "ctx": ctx})
        add_cost(r.get("total_cost_usd", 0))
        log(f"done turns={r.get('num_turns')} cost=${r.get('total_cost_usd', 0):.3f} {r.get('duration_ms', 0)/1000:.0f}s")
        reply = r.get("result") or ""
        if r.get("is_error"):
            reply = "⚠️ " + (reply or r.get("subtype", "error"))
        if why and why != "manual":
            reply = f"🆕 (fresh conversation: {why})\n\n" + reply
        return reply
    finally:
        stop.set()
        with lock:
            current.update(proc=None, started=None, text=None)


def auto_line():
    """One-line auto-approve state, with today's count from the log."""
    on = load_conf().get("auto_approve", False)
    today = f"{date.today()}"
    n = asked = 0
    try:
        with open(LOG) as f:
            for line in f:
                if line.startswith(today) and " approval " in line:
                    if "auto-approved" in line:
                        n += 1
                    elif "approved:" in line or "denied:" in line or "timeout:" in line:
                        asked += 1
    except OSError:
        pass
    if on:
        return f"Auto-approve: ON ({n} auto-approved, {asked} asked today; still asks for money taps + trigger runs)"
    return f"Auto-approve: OFF (asks before actions outside the safe list; {asked} asked today)"


def worker(bot):
    while True:
        job = work.get()
        chat = load_conf()["chat_id"]
        try:
            if over_budget():
                log(f"skipped {job['kind']} job: over budget ({budget_line()})")
                if job["kind"] == "chat":
                    bot.send(chat, f"💸 Daily budget reached. {budget_line()}.\nRaise it with /budget <usd> (e.g. /budget 10) or /budget off.")
                elif read_json(COST, {}).get("warned") != str(date.today()):
                    c = read_json(COST, {}); c["warned"] = str(date.today()); write_json(COST, c)
                    bot.send(chat, f"💸 Daily budget reached, automations are skipped until tomorrow. {budget_line()}. /budget to change.")
                continue
            if job["kind"] == "chat":
                log("job:", job["text"][:200])
                bot.send(chat, run_claude(bot, chat, job["text"]), reply_to_message_id=job.get("mid"))
            else:
                log(f"{job['kind']} job: {job['name']}")
                reply = run_claude(bot, chat, job["text"], fresh=True, system_extra=job.get("system", ""), kind=job["kind"]).strip()
                if reply.strip(" .") == "SILENT":
                    log(f"{job['kind']} {job['name']}: silent")
                else:
                    bot.send(chat, f"{job['header']}\n\n{reply}")
        except Exception as e:
            log("job error:", traceback.format_exc())
            try:
                bot.send(chat, f"⚠️ {e}")
            except Exception:
                pass


def on_callback(bot, owner, cq):
    data = cq.get("data", "")
    if cq["from"]["id"] != owner or not data.startswith("ap:"):
        bot.call("answerCallbackQuery", callback_query_id=cq["id"], text="Not allowed")
        return
    _, aid, d = data.split(":")
    if not all(c in "0123456789abcdef" for c in aid):
        return
    with open(os.path.join(APPROVALS, aid), "w") as f:
        f.write(d)
    verdict = "✅ Approved" if d == "y" else "❌ Denied"
    bot.call("answerCallbackQuery", callback_query_id=cq["id"], text=verdict)
    m = cq.get("message")
    if m:
        try:
            bot.call("editMessageText", chat_id=m["chat"]["id"], message_id=m["message_id"],
                     text=(m.get("text", "") + f"\n\n{verdict}")[:4096])
        except Exception as e:
            log("edit failed:", e)


def save_photo(bot, file_id, mid):
    """Download a Telegram photo into the inbox and return its path."""
    import urllib.request
    os.makedirs(INBOX, exist_ok=True)
    f = bot.call("getFile", file_id=file_id)
    path = os.path.join(INBOX, f"{mid}.jpg")
    url = bot.base.replace("/bot", "/file/bot", 1) + f["file_path"]
    with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as out:
        out.write(r.read())
    return path


def on_message(bot, conf, msg):
    chat, uid = msg["chat"]["id"], msg.get("from", {}).get("id")
    text = (msg.get("text") or msg.get("caption") or "").strip()
    owner = conf.get("chat_id")
    if owner is None:  # pairing mode
        if msg["chat"]["type"] == "private" and text == f"/pair {conf.get('pair_code')}":
            conf.update(chat_id=chat, owner_id=uid)
            conf.pop("pair_code", None)
            save_conf(conf)
            log("paired with chat", chat)
            bot.send(chat, "✅ Paired. I'm your Pocket Agent. Try one of these:\n"
                           "• What's my battery and storage?\n• Open Clock and tell me my alarms\n"
                           "• Take a screenshot and send it to me\n• Every weekday at 7:00 tell me the weather\n"
                           "• When I get a WhatsApp from Mom, forward it to me\n\n"
                           f"Daily budget: ${budget():.2f} (/budget to change). /help for commands.")
        else:
            log("ignored (unpaired) message from", chat)
        return
    if chat != owner or uid != conf.get("owner_id"):
        log("ignored message from stranger", chat, uid)
        return
    if msg.get("photo"):
        try:
            path = save_photo(bot, msg["photo"][-1]["file_id"], msg["message_id"])
            text = (text or "What is in this picture?") + f"\n\n[The owner sent a photo, saved at {path}. Look at it with the Read tool.]"
        except Exception as e:
            log("photo download failed:", e)
            bot.send(chat, f"⚠️ Couldn't download the photo: {e}")
            return
    if not text:
        bot.send(chat, "I understand text and photos for now.")
        return
    cmd = text.split()[0].split("@")[0].lower()
    if text.lower().strip(" .!") in ("stop", "cancel", "berhenti"):
        cmd = "/stop"
    if cmd in ("/start", "/help"):
        bot.send(chat, "Send me a task in plain words.\n/new – fresh conversation\n/stop – kill the running task\n/status – what I'm doing\n"
                       "/auto on|off|status – auto-approve actions\n/budget [usd|off] – daily spending limit\n/jobs – schedules & notification triggers\n/pause, /resume – pause all automations\n\n"
                       "You can also send a photo with a question.\n\nAutomations: just ask, e.g. \"every weekday at 7:00 tell me the weather\" or \"when Grab says the driver arrived, tell me\".")
    elif cmd == "/new":
        session_id(reset=True)
        bot.send(chat, "🆕 Fresh conversation.")
    elif cmd == "/stop":
        with lock:
            p = current["proc"]
        drained = 0
        while not work.empty():
            work.get_nowait(); drained += 1
        if p:
            os.killpg(p.pid, signal.SIGTERM)
        bot.send(chat, f"🛑 Stopping{' the running task' if p else ' (nothing running)'}" + (f", dropped {drained} queued" if drained else "") + ".")
    elif cmd == "/auto":
        arg = (text.split() + [""])[1].lower()
        c = load_conf()
        if arg in ("on", "off"):
            c["auto_approve"] = arg == "on"
            save_conf(c)
        on = c.get("auto_approve", False)
        if arg in ("on", "off"):
            bot.send(chat, ("✅ Auto-approve ON: actions run without asking. Still asks for: taps that may spend money, "
                            "runs started by notification triggers. Banking apps stay blocked. /auto off to ask for everything.")
                     if on else "🔐 Auto-approve OFF: every action outside the safe list asks first. /auto on to change.")
        else:  # /auto or /auto status
            bot.send(chat, auto_line() + "\n/auto on · /auto off")
    elif cmd == "/budget":
        arg = (text.split() + [""])[1].lower().lstrip("$")
        c = load_conf()
        if arg == "off":
            c["daily_budget_usd"] = 0
            save_conf(c)
        elif arg:
            try:
                c["daily_budget_usd"] = max(0.0, float(arg))
                save_conf(c)
            except ValueError:
                bot.send(chat, "Usage: /budget 5  (USD per day) · /budget off")
                return
        bot.send(chat, "💰 " + budget_line() + ". Resets at midnight.\n/budget <usd> · /budget off")
    elif cmd == "/jobs":
        bot.send(chat, automations.summary())
    elif cmd in ("/remember", "/notes"):
        arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
        try:
            if not notes.enabled():
                bot.send(chat, "Notes are off (config notes_enabled=false).")
            elif cmd == "/remember":
                bot.send(chat, "🧠 " + notes.remember(arg) if arg else "Usage: /remember Mom's birthday is 12 March")
            elif arg.lower() == "rebuild":
                bot.send(chat, "🧠 " + notes.rebuild())
            else:
                bot.send(chat, (notes.search(arg) if arg else "🧠 " + notes.stats() + "\n/notes <words> to search · /notes rebuild")[:3900])
        except Exception as e:
            bot.send(chat, f"⚠️ {e}")
    elif cmd == "/pause":
        open(automations.PAUSED, "w").close()
        bot.send(chat, "⏸ Automations paused (schedules and triggers). /resume to continue.")
    elif cmd == "/resume":
        if os.path.exists(automations.PAUSED):
            os.remove(automations.PAUSED)
        bot.send(chat, "▶️ Automations running.")
    elif cmd == "/status":
        with lock:
            t, s = current["text"], current["started"]
        t = t and t.split("\n<notification")[0]
        ss = read_json(SESSION, {})
        conf = load_conf()
        ctx = (f"Conversation: {ss.get('ctx', 0) // 1000}k / {conf.get('max_context_tokens', MAX_CONTEXT) // 1000}k tokens, "
               f"idle {(time.time() - ss.get('last', time.time())) / 60:.0f} min (auto-reset after "
               f"{conf.get('idle_reset_min', IDLE_RESET_MIN)} min)") if ss.get("sid") else "Conversation: fresh"
        bot.send(chat, (f"Working {time.time()-s:.0f}s on: {t[:200]}\nQueued: {work.qsize()}" if t else "Idle.")
                 + "\n" + ctx + "\n" + budget_line() + "\n" + auto_line() + ("\n⏸ Automations paused" if automations.paused() else ""))
    else:
        busy = current["proc"] is not None or not work.empty()
        work.put({"kind": "chat", "text": text, "mid": msg["message_id"]})
        if busy:
            bot.send(chat, f"⏳ Queued (#{work.qsize()}).")


def main():
    os.makedirs(APPROVALS, exist_ok=True)
    conf = load_conf()
    bot = Bot(conf["token"])
    me = bot.call("getMe")
    log(f"agentd up as @{me['username']}")
    try:  # command menu shown when typing "/" in Telegram
        bot.call("setMyCommands", commands=[
            {"command": "status", "description": "What I'm doing, context size, auto-approve"},
            {"command": "new", "description": "Start a fresh conversation"},
            {"command": "stop", "description": "Kill the running task"},
            {"command": "auto", "description": "Auto-approve: on / off / status"},
            {"command": "budget", "description": "Daily spending limit and today's spend"},
            {"command": "jobs", "description": "Schedules and notification triggers"},
            {"command": "remember", "description": "Save a fact to your notes"},
            {"command": "notes", "description": "Search your notes / notes stats"},
            {"command": "pause", "description": "Pause all automations"},
            {"command": "resume", "description": "Resume automations"},
            {"command": "help", "description": "How to use me"}])
    except Exception as e:
        log("setMyCommands failed:", e)
    if conf.get("chat_id") is None:
        conf.setdefault("pair_code", f"{random.SystemRandom().randrange(10**6):06d}")
        save_conf(conf)
        log(f"PAIRING: send  /pair {conf['pair_code']}  to @{me['username']}")
        subprocess.run(["termux-notification", "--id", "pocket-agent-pair", "--title", "Pocket Agent pairing",
                        "--content", f"Send /pair {conf['pair_code']} to @{me['username']}"], check=False)
    threading.Thread(target=worker, args=(bot,), daemon=True).start()

    def notify(text):
        c = load_conf().get("chat_id")
        if c is not None:
            try:
                bot.send(c, text)
            except Exception as e:
                log("notify failed:", e)

    def enqueue(job):
        if load_conf().get("chat_id") is not None:
            work.put(job)
    automations.start(enqueue, notify, log)
    offset = int(read_json(OFFSET, 0))
    while True:
        try:
            ups = bot.call("getUpdates", http_timeout=60, offset=offset, timeout=50,
                           allowed_updates=["message", "callback_query"])
        except Exception as e:
            log("poll error:", e)
            time.sleep(5)
            continue
        for u in ups or []:
            offset = u["update_id"] + 1
            write_json(OFFSET, offset)
            try:
                conf = load_conf()
                if "callback_query" in u and conf.get("chat_id") is not None:
                    on_callback(bot, conf["owner_id"], u["callback_query"])
                elif "message" in u:
                    on_message(bot, conf, u["message"])
            except Exception:
                log("update error:", traceback.format_exc())


if __name__ == "__main__":
    main()
