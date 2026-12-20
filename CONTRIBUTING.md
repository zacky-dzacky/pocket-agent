# Contributing

Thanks for helping. A few ground rules keep Pocket Agent small and safe:

- **Standard library only.** No pip dependencies.
- **Safety first.** Changes must not weaken the approval flow, the blocklist or the money-tap check.
  If a change touches `pocket_mcp.py` or `policy.py`, explain the threat it handles or might open.
- **Test on a real phone** and say which Android version you used.
- Keep personal data (tokens, chat ids, app lists) out of commits.

Good first issues: recipes (example prompts plus what they need), more languages in `MONEY_RE`, docs.
