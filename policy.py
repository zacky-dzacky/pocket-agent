"""Shared safety policy for Pocket Agent (agentd, automations, pocket MCP)."""
import os

# Banking / payment / wallet apps the agent must never touch: lowercase substrings matched against
# tool inputs (package names, app labels, Maestro flows) and notification packages.
# Generic defaults below; add your own bank and wallet apps, one per line, to
# ~/.config/pocket-agent/blocklist.txt (kept private, never committed).
BLOCKED = [
    "bank", "banking", "wallet", "e-wallet", "ewallet", "paypal", "venmo", "cash app",
    "revolut", "wise.com", "com.transferwise", "spay", "samsung pay", "google pay", "apple pay",
    "binance", "coinbase",
]
_extra = os.path.expanduser("~/.config/pocket-agent/blocklist.txt")
if os.path.exists(_extra):
    with open(_extra) as f:
        BLOCKED += [l.strip().lower() for l in f if l.strip() and not l.startswith("#")]

# Notifications from these packages are never read, forwarded or matched by triggers.
NOTIF_IGNORE_PKGS = ("com.termux", "com.termux.api", "com.termux.boot", "android", "com.android.systemui")


def blocked_hit(text):
    t = (text or "").lower()
    return next((b for b in BLOCKED if b in t), None)
