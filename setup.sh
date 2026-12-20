#!/data/data/com.termux/files/usr/bin/bash
# Pocket Agent guided setup. Run inside Termux:   bash setup.sh
# Walks through every step (packages, Maestro, Claude Code, self-ADB pairing, Telegram bot, pairing).
# Safe to re-run: finished steps are detected and skipped.
set -uo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
export PATH="$PREFIX/bin:$HOME/.local/bin:$HOME/.maestro/bin:$PATH"
export MAESTRO_DISABLE_UPDATE_CHECK=true
B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; N=$'\e[0m'
step(){ echo; echo "${B}== $1/8  $2 ==${N}"; }
ok(){ echo "${G}✔ $*${N}"; }
warn(){ echo "${Y}! $*${N}"; }
die(){ echo "${R}✘ $*${N}"; exit 1; }
ask(){ local a; read -rp "$1 [Y/n] " a; [[ -z $a || $a =~ ^[Yy] ]]; }
pause(){ read -rp "${1:-Press Enter to continue…} " _; }

[[ -n ${PREFIX:-} && -d /data/data/com.termux ]] || die "Run this inside Termux on Android."
echo "${B}Pocket Agent setup${N}: about 10 minutes. You'll need Wi-Fi and Telegram."

# 1 ── packages ────────────────────────────────────────────────────────────────
step 1 "Termux packages"
need=()
for p in python:python adb:android-tools java:openjdk-21 termux-notification:termux-api git:git curl:curl; do
  command -v "${p%%:*}" >/dev/null || need+=("${p##*:}")
done
if ((${#need[@]})); then
  echo "Installing: ${need[*]}"; pkg install -y "${need[@]}" || die "pkg install failed"
fi
ok "packages ready"

# 2 ── Termux:API / Termux:Boot apps ───────────────────────────────────────────
step 2 "Companion apps"
if timeout 15 termux-battery-status >/dev/null 2>&1; then ok "Termux:API app works"
else
  warn "The Termux:API *app* is missing or not allowed. Install it from the SAME place you got Termux"
  warn "(F-Droid or GitHub, never mixed), open it once, then re-run this script."
  die "Termux:API needed"
fi
echo "Also install ${B}Termux:Boot${N} (same source) and open it once, so the agent restarts after a reboot."
echo "In Android Settings → Apps → Termux and Termux:API → Battery → set ${B}Unrestricted${N}."
pause

# 3 ── Maestro ─────────────────────────────────────────────────────────────────
step 3 "Maestro (lets the agent tap and read apps)"
if command -v maestro >/dev/null; then ok "maestro $(maestro --version 2>/dev/null | tail -1)"
else
  ask "Install Maestro from get.maestro.mobile.dev?" || die "Maestro is required"
  curl -fsSL "https://get.maestro.mobile.dev" | bash || die "Maestro install failed"
  command -v maestro >/dev/null && ok "maestro installed" || die "maestro not found after install"
fi

# 4 ── Claude Code ─────────────────────────────────────────────────────────────
step 4 "Claude Code (the agent's brain)"
command -v claude >/dev/null || die "Claude Code (\`claude\`) is not installed in Termux. See the README section \"Claude Code on Termux\", then re-run."
echo "Checking that Claude Code is logged in (one short request)…"
if out=$(timeout 120 claude -p "Reply with exactly: ok" < /dev/null 2>&1) && [[ ${out,,} == *ok* ]]; then
  ok "Claude Code works"
else
  echo "$out" | tail -5
  die "Claude Code didn't answer. Run \`claude\` once and log in (or export ANTHROPIC_API_KEY), then re-run."
fi

# 5 ── self-ADB ────────────────────────────────────────────────────────────────
step 5 "Let the phone control itself (Wireless debugging)"
adb start-server >/dev/null 2>&1
adb connect 127.0.0.1:5555 >/dev/null 2>&1
if [[ $(adb -s 127.0.0.1:5555 get-state 2>/dev/null) == device ]]; then ok "already connected"
else
  cat <<TXT
One-time pairing. Easiest with split screen: Termux on one half, Settings on the other.
  a) Settings → About phone → Software information → tap ${B}Build number${N} 7 times (Developer options).
  b) Connect to ${B}Wi-Fi${N} (not mobile data / hotspot).
  c) Settings → Developer options → ${B}Wireless debugging${N} → ON → ${B}Pair device with pairing code${N}.
TXT
  for try in 1 2 3; do
    read -rp "Pairing port shown (the number after the colon, e.g. 41235): " pport
    read -rp "6-digit pairing code: " pcode
    out=$(adb pair "127.0.0.1:$pport" "$pcode" 2>&1); echo "$out"
    if [[ ${out,,} == *success* ]]; then ok "paired"; break; fi
    warn "pairing failed, try again (the code changes each time you open the pairing dialog)"
    ((try == 3)) && die "could not pair"
  done
  echo "Now look at the main Wireless debugging screen: ${B}IP address & Port${N} (different from the pairing port)."
  for try in 1 2 3; do
    read -rp "Port shown there: " cport
    out=$(timeout 10 adb connect "127.0.0.1:$cport" 2>&1); echo "$out"
    [[ $out == *"connected to"* ]] && break
    warn "could not connect to port $cport"; ((try == 3)) && die "could not connect"
  done
  adb -s "127.0.0.1:$cport" tcpip 5555 >/dev/null 2>&1
  for i in $(seq 10); do sleep 2; adb connect 127.0.0.1:5555 >/dev/null 2>&1
    [[ $(adb -s 127.0.0.1:5555 get-state 2>/dev/null) == device ]] && break; done
  [[ $(adb -s 127.0.0.1:5555 get-state 2>/dev/null) == device ]] || die "self-ADB not connected; re-run this step"
  adb disconnect "127.0.0.1:$cport" >/dev/null 2>&1
  ok "self-ADB connected at 127.0.0.1:5555"
fi

# 6 ── install files ───────────────────────────────────────────────────────────
step 6 "Install Pocket Agent"
bash "$DIR/install.sh" >/dev/null || die "install.sh failed"
ok "installed: pocket-agent, adb-reconnect, boot script"

# 7 ── blocklist ───────────────────────────────────────────────────────────────
step 7 "Safety blocklist (apps the agent must never touch)"
BL=$HOME/.config/pocket-agent/blocklist.txt
echo "Built in: any app whose name or package contains bank, wallet, pay(ment), crypto exchanges…"
cand=$(adb -s 127.0.0.1:5555 shell pm list packages -3 2>/dev/null | sed 's/^package://' | tr -d '\r' \
       | /system/bin/grep -Ei 'pay|cash|money|financ|invest|trade|securit|credit|loan|card|wallet|bank|coin' || true)
if [[ -n $cand ]]; then
  echo "These installed apps look money-related:"; echo "$cand" | sed 's/^/   /'
  if ask "Add all of them to your private blocklist?"; then
    echo "$cand" | while read -r p; do /system/bin/grep -qxF "$p" "$BL" 2>/dev/null || echo "$p" >> "$BL"; done
    ok "added to $BL"
  fi
fi
echo "Add any other bank / e-wallet apps later by editing: $BL"

# 8 ── Telegram ────────────────────────────────────────────────────────────────
step 8 "Telegram bot"
if [[ -f $HOME/.config/pocket-agent/config.json ]] && ! ask "A bot is already configured. Replace its token?"; then :
else
  cat <<TXT
  a) In Telegram, open ${B}@BotFather${N} → send /newbot
  b) Pick any name, then a username that ends in ${B}bot${N} (e.g. MyPocketAgentBot)
  c) Copy the token it sends (looks like 123456789:AA…)
TXT
  pocket-agent setup || die "token not saved"
fi
pocket-agent off >/dev/null 2>&1; pocket-agent on || die "agent failed to start: pocket-agent logs"
sleep 2
code=$(python -I -c "import json,os;print(json.load(open(os.path.expanduser('~/.config/pocket-agent/config.json'))).get('pair_code') or '')")
echo
if [[ -n $code ]]; then
  echo "${B}Last step:${N} open your bot in Telegram, tap Start, and send:   ${B}/pair $code${N}"
else
  ok "already paired"
fi
echo
ok "Done. Try: \"What's my battery?\" · \"Open Clock and tell me my alarms\" · send a photo with a question."
echo "Manage it with: pocket-agent status | logs | off | on"
