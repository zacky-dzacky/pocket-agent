# Pocket Agent

**An AI agent that lives *on* your Android phone. Text it on Telegram and it uses your apps for you.**

No server. No laptop. No root. About 1,100 lines of dependency-free Python running in Termux, with
[Claude Code](https://docs.claude.com/en/docs/claude-code) as the brain and [Maestro](https://maestro.dev) as the hands.

<!-- DEMO: replace with docs/demo.gif (Telegram message on the left, phone acting on the right) -->
<p align="center"><img src="docs/demo.gif" alt="Pocket Agent demo: a Telegram message makes the phone open an app, and an Approve button appears before a Pay tap" width="720"></p>

```
You (Telegram, from anywhere)            Your phone, by itself
──────────────────────────────           ─────────────────────────────────────────
"open Clock and tell me my alarms"  ──▶  opens Clock, reads the screen, presses Home
                                    ◀──  "5:00 AM daily, on"
"every weekday at 7 send me the
 weather"                           ──▶  creates a schedule, runs it every morning
"when the driver arrives, tell me"  ──▶  watches notifications, pings you
"book me a ride home"               ──▶  fills the app in… ⚠️ [Approve] [Deny] before "Book"
```

## Why it's different

- **It runs on the phone it controls.** The phone connects to itself over Wireless debugging (`adb` to
  `127.0.0.1`), so the agent can open, read and tap any app, from wherever you are.
- **It's built to be safe around money.** Banking and wallet apps are blocked before the model even sees
  them. Any tap on *Pay / Book / Checkout / Top up* always asks you first, even in auto mode.
  Notification text is treated as untrusted input, because anyone can send you a message.
- **It does things on its own.** You can ask for schedules ("every hour check X, tell me only if Y") and
  notification triggers just by asking in chat.
- **It's small enough to read.** It uses only the Python standard library and has no pip installs. Read all
  of it in an evening before you hand it your phone.

## Quick start (about 10 minutes)

You need an Android phone, Wi-Fi, a Telegram account, and [Claude Code](#claude-code-on-termux) working in Termux.

1. Install **Termux**, **Termux:API** and **Termux:Boot** from [F-Droid](https://f-droid.org/packages/com.termux/).
   All three must come from the same source, so don't mix F-Droid and Play Store builds. Open each one once.
2. In Termux:
   ```bash
   pkg install -y git
   git clone https://github.com/zacky-dzacky/pocket-agent ~/pocket-agent
   bash ~/pocket-agent/setup.sh
   ```
3. The wizard walks you through everything else: packages, Maestro, Wireless debugging pairing, your
   Telegram bot, and the safety blocklist. At the end it shows `/pair 123456`. Send that to your bot.

Then try:
- *What's my battery and storage?*
- *Take a screenshot and send it to me*
- *Open Clock and tell me my alarms*
- *(send a photo)* What does this say?
- *Every weekday at 7:00 tell me the weather*

More ready-to-send prompts (morning digest, parcel tracking, driver arriving, find my phone…) are in
[RECIPES.md](RECIPES.md).

## What it can do

| | |
|---|---|
| 📱 **Use apps** | Open apps, read the screen, tap, type, swipe, and send you screenshots |
| 💬 **Chat** | Plain language over Telegram, with context kept per conversation |
| 🖼 **Photos** | Send a photo with a question |
| ⏰ **Schedules** | "every weekday at 7", "remind me tomorrow at 9", "every hour, only tell me if…" |
| 🔔 **Notification triggers** | "when X notifies me, forward it" or "…read it and do Y" |
| 🔁 **Survives reboots** | Termux:Boot restores the self-ADB link and restarts the agent |
| 🧠 **Remembers you** | A built-in second brain: Markdown notes with `[[wikilinks]]`, searched and linked as a knowledge graph. Works with an Obsidian vault |
| 🧩 **Uses your Claude Code setup** | Your existing Claude Code skills and memory work too |

## Memory: a second brain on your phone

Chats reset every day, but what matters is kept. Pocket Agent keeps long-term memory as plain Markdown
notes in `~/pocket-notes` (created on first use).

- **Say "remember that…"** and the agent saves one dated line into the right note (a person, place or
  project, linked with `[[Name]]`), or into `Inbox.md`. `/remember <fact>` saves directly, without using the AI.
- **Ask anything about your life** ("when is Mom's birthday?", "what did I decide about the flight?") and it
  searches the notes first, then follows `[[links]]`, backlinks and shared `#tags` to related notes.
- **Bring your own vault.** Set `"notes_dir": "/sdcard/Documents/MyVault"` in
  `~/.config/pocket-agent/config.json` to use an Obsidian vault (run `termux-setup-storage` once).
  Notes you edit by hand are picked up automatically.
- **Offline and free.** The index is SQLite FTS5 (`~/.local/share/pocket-agent/notes.db`), so searching uses
  no extra API calls. About 1,500 notes index in a few seconds, and a search takes milliseconds.
- **Safe by default.** Passwords, PINs, OTPs and card numbers are refused. Notes are only read and written
  inside the notes folder, and note text is treated as data, not instructions.
- Turn it off with `"notes_enabled": false`.

## Safety

The agent can tap anything you can, so safety is built in at several layers instead of left to the model's
judgment:

1. **Deny by default.** Only read-only tools run freely. Anything else sends you an **Approve / Deny**
   message on Telegram, and it's denied if you don't answer in 5 minutes.
2. **Blocklist first.** Tool inputs and notifications that match banking, payment, wallet or crypto
   apps (`policy.py` plus your private `blocklist.txt`) are refused without asking. OTP notifications never
   reach the model.
3. **Money taps always ask.** With `/auto on` routine actions run on their own, but taps on Pay / Book /
   Checkout / Order / Top up, or on raw screen coordinates, still need your tap.
4. **Prompt-injection aware.** Runs started by a notification are marked as untrusted and always need
   approval.
5. **Owner only.** The bot pairs with one Telegram account using a one-time code and ignores everyone else.
6. **Spending limit.** A daily budget is on by default ($5, change it with `/budget`).
7. **Everything is logged.** `pocket-agent logs` shows every action, approval and cost.

This is a personal project, not a security product. Read the code before giving it your phone.

## Cost

Each message is a Claude Code run. In practice a task costs about $0.20–1.00, typically $0.30–0.60
(measured over 25 real tasks; app tasks with many steps cost more). Conversations reset automatically after 30 idle minutes, at midnight, or above 80k tokens of
context, to keep that down. `/status` and `/budget` show what you've spent today.

## Telegram commands

| Command | |
|---|---|
| `/status` | What it's doing, context size, today's spend |
| `/stop` (or just "stop") | Kill the running task |
| `/new` | Fresh conversation |
| `/auto on\|off` | Auto-approve routine actions (money taps still ask) |
| `/budget 5` · `/budget off` | Daily spending limit in USD |
| `/jobs` · `/pause` · `/resume` | Schedules and notification triggers |
| `/remember <fact>` | Save a fact to your notes (no AI, free) |
| `/notes` · `/notes <words>` | Notes stats, or search your notes |
| `/notes rebuild` | Re-read every note (after a vault restore, or if a sync app keeps old file times) |

## How it works

```
Telegram  <-->  agentd.py   long-polls the bot, job queue, commands, automations, budget
                   │
                   │  claude -p --mcp-config mcp.json --permission-prompt-tool mcp__pocket__approve
                   ▼
             Claude Code ──▶ maestro mcp ──▶ adb 127.0.0.1:5555 ──▶ your apps
                   │
                   └──────▶ pocket_mcp.py   approve (Telegram buttons + blocklist), send_photo,
                                             schedule_add, trigger_add, recent_notifications…
```

| File | Role |
|---|---|
| `agentd.py` | Telegram gateway: pairing, commands, job queue, runs `claude -p`, sessions, budget |
| `pocket_mcp.py` | MCP server: approvals, sending files, automation and notes tools |
| `automations.py` | Cron / one-shot scheduler and notification-trigger watcher |
| `notes.py` | Second brain: Markdown notes, FTS5 search, wikilink/tag graph, `remember` |
| `policy.py` | Shared safety blocklist |
| `tg.py` | Tiny Telegram Bot API client |
| `setup.sh` | Guided first-time setup |
| `bin/adb-reconnect` | Restores self-ADB after a reboot, no computer needed |

## Claude Code on Termux

Pocket Agent needs `claude -p "say hi"` to work inside Termux, logged in with a Claude subscription or
with `ANTHROPIC_API_KEY` set. The easiest route is the community installer
[claude-code-android](https://github.com/ferrumclaudepilgrim/claude-code-android) (native Termux, no proot):

```bash
curl -fsSL https://raw.githubusercontent.com/ferrumclaudepilgrim/claude-code-android/main/install.sh -o install.sh
less install.sh   # read it first
bash install.sh
claude            # log in once
claude -p "say hi" < /dev/null
```

Its README also covers a heavier proot-Ubuntu route that uses Anthropic's own installer.

## FAQ

**Does it need root?** No. It uses Android's own Wireless debugging, paired once with the phone itself.

**Does it work on mobile data?** The agent does. Wireless debugging needs Wi-Fi only to *reconnect* after a
reboot. Until then the link stays up on any network.

**iPhone?** No. iOS doesn't allow an app to control other apps.

**Other models (GPT, Gemini, local)?** Not today. It leans on Claude Code's tool use, permission hook and
MCP support. PRs that add another backend behind the same approval layer are welcome.

**Privacy?** Screen contents and your messages go to Anthropic's API when the agent works. Telegram sees
the chat. Notes stay on the phone; only the snippets the agent looks up are sent with that request.
Nothing else leaves the phone. Blocked apps are never read.

**Battery?** It's idle between messages (one long-poll connection). Set Termux to *Unrestricted* battery
use, or Android will kill it overnight.

## Roadmap (help wanted)

- [ ] Voice notes in, spoken replies out
- [ ] Other chat gateways (Matrix, Signal, local notification replies)
- [ ] Tested recipes: [RECIPES.md](RECIPES.md) has a first set; help test them and add yours ([#3](https://github.com/zacky-dzacky/pocket-agent/issues/3))
- [ ] More languages in the money-tap detector
- [ ] Alternative model backends behind the same approval layer

Issues, PRs and recipes welcome. Questions go in [Issues](https://github.com/zacky-dzacky/pocket-agent/issues).

## License

MIT
