# Pocket Agent

A personal AI agent that lives on an Android phone and is controlled from Telegram.
It runs entirely on the phone inside [Termux](https://termux.dev): no server, no laptop.

You message your Telegram bot ("set an alarm for 6", "what's on my screen?", "every morning at 7
send me the weather"), and the agent runs headless [Claude Code](https://docs.claude.com/en/docs/claude-code)
with [Maestro](https://maestro.dev) to read and operate the phone's apps over a local ADB connection.

## Features

- **Chat control from Telegram.** Only the paired owner chat is served. Conversations keep context
  and reset automatically when they grow too large.
- **Phone control.** Claude drives apps through the Maestro MCP server (inspect screen, tap, type,
  swipe) over self-ADB at `127.0.0.1:5555`. Screenshots can be sent back to the chat.
- **Approvals on Telegram.** Every action outside a small read-only allowlist goes to you as an
  Approve / Deny message. Optional auto-approve mode (`/auto on`) still always asks for taps that may
  spend money (Pay, Checkout, Book, Order, Top up …) and for runs started by notification triggers.
- **Hard safety blocklist.** Banking, payment and e-wallet apps are denied outright, before any
  approval prompt, in tool inputs and in notifications. Add your own apps in a private blocklist file.
- **Automations.** Schedules (cron or one-shot) and Android notification triggers (forward the
  notification, or let the agent analyse it), created by just asking in chat.
- **Survives reboots.** A Termux:Boot script restores self-ADB (finds the Wireless debugging port by
  itself) and restarts the agent.
- **Small and dependency-free.** About 1,000 lines of Python using only the standard library.

## Architecture

```
Telegram  <-->  agentd.py  (long-polls the bot, job queue, /commands, automations)
                   |
                   |  claude -p  --mcp-config mcp.json  --permission-prompt-tool mcp__pocket__approve
                   v
             Claude Code  ---> maestro MCP  ---> adb 127.0.0.1:5555 ---> Android apps
                   |
                   +-------> pocket MCP (pocket_mcp.py)
                               approve (Telegram Approve/Deny + blocklist), send_photo, send_file,
                               schedule_add, trigger_add, automations_list/remove/enable,
                               recent_notifications
```

| File | Role |
|---|---|
| `agentd.py` | Telegram gateway daemon: pairing, commands, job queue, runs `claude -p`, session handling |
| `pocket_mcp.py` | stdio MCP server: approval prompts, file/photo sending, automation tools |
| `automations.py` | cron / one-shot scheduler and notification-trigger watcher |
| `policy.py` | shared safety blocklist |
| `tg.py` | tiny Telegram Bot API client |
| `bin/pocket-agent` | `on / off / status / logs / setup` |
| `bin/adb-reconnect` | restores self-ADB without a computer |
| `boot/00-pocket-agent` | Termux:Boot script |

## Safety design

1. **Deny by default.** Claude runs with a short `--allowedTools` list (read-only tools, screenshots,
   listing). Everything else goes through `mcp__pocket__approve`, which asks you on Telegram and denies
   after 5 minutes without an answer.
2. **Blocklist before approval.** Any tool input or notification matching `policy.py` (plus
   `~/.config/pocket-agent/blocklist.txt`) is refused without asking.
3. **Money taps always ask,** even in auto-approve mode.
4. **The agent's instructions** tell it to state what it will do before sending messages, deleting
   or spending, and never to retry or work around a denial.
5. **Secrets stay out of the repo.** The bot token and chat id live in
   `~/.config/pocket-agent/config.json` (mode 600).

This is a personal project, not a security product. Read the code before giving it control of your phone.

## Setup

Requirements: Android with Termux, Termux:API and Termux:Boot (F-Droid builds), Python,
`android-tools` (adb), Claude Code CLI logged in, and Maestro.

```bash
pkg install python android-tools git termux-api
git clone https://github.com/zacky-dzacky/pocket-agent ~/pocket-agent
cd ~/pocket-agent && ./install.sh
```

1. Pair Wireless debugging once (Settings > Developer options > Wireless debugging > Pair device),
   then run `adb-reconnect`. Optionally grant Termux `WRITE_SECURE_SETTINGS` so it can turn
   Wireless debugging back on after a reboot.
2. Create a bot with [@BotFather](https://t.me/BotFather), then `pocket-agent setup` and paste the token.
3. Add your bank and wallet apps to `~/.config/pocket-agent/blocklist.txt`.
4. `pocket-agent on`. A notification shows a pairing code: send `/pair <code>` to your bot.

## Telegram commands

`/new` new conversation · `/stop` cancel the running job · `/status` · `/auto on|off|status` ·
`/jobs` schedules and triggers · `/pause`, `/resume` all automations · `/help`

## License

MIT
