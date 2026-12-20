"""Tiny Telegram Bot API client (stdlib only). Shared by agentd.py and pocket_mcp.py."""
import json, os, urllib.request, urllib.error, uuid

CONF = os.path.expanduser("~/.config/pocket-agent/config.json")
STATE = os.path.expanduser("~/.local/share/pocket-agent")


def load_conf():
    with open(CONF) as f:
        return json.load(f)


def save_conf(c):
    tmp = CONF + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(c, f, indent=2)
    os.replace(tmp, CONF)


class Bot:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def call(self, method, http_timeout=40, **params):
        data = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
        req = urllib.request.Request(self.base + method, data, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=http_timeout) as r:
                return json.load(r).get("result")
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            raise RuntimeError(f"telegram {method}: {e.code} {body}") from None

    def send(self, chat_id, text, **kw):
        """Send text, split into Telegram-sized chunks. Returns the last message."""
        text = text or "(empty reply)"
        msg = None
        for i in range(0, len(text), 4000):
            msg = self.call("sendMessage", chat_id=chat_id, text=text[i:i + 4000], **kw)
        return msg

    def send_file(self, chat_id, path, caption=None, kind="photo"):
        """Upload a local file as photo or document (multipart)."""
        boundary = uuid.uuid4().hex
        field = "photo" if kind == "photo" else "document"
        parts = [("chat_id", str(chat_id))] + ([("caption", caption[:1000])] if caption else [])
        body = b""
        for k, v in parts:
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        with open(path, "rb") as f:
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
                     f'filename="{os.path.basename(path)}"\r\n\r\n').encode() + f.read() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        method = "sendPhoto" if kind == "photo" else "sendDocument"
        req = urllib.request.Request(self.base + method, body,
                                     {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r).get("result")
