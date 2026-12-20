#!/data/data/com.termux/files/usr/bin/bash
# Install Pocket Agent from this checkout (Termux). Safe to re-run.
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
PY=$(command -v python)
MAESTRO=${MAESTRO:-$HOME/.maestro/bin/maestro}
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/pocket-agent" "$HOME/.config/pocket-agent" "$HOME/.termux/boot"
cat > "$DIR/mcp.json" <<JSON
{"mcpServers": {
  "maestro": {"command": "$MAESTRO", "args": ["mcp", "--no-viewer"]},
  "pocket":  {"command": "$PY", "args": ["-I", "$DIR/pocket_mcp.py"]}
}}
JSON
for f in pocket-agent adb-reconnect; do
  sed "s#\${POCKET_AGENT_DIR:-\$HOME/pocket-agent}#$DIR#" "$DIR/bin/$f" > "$HOME/.local/bin/$f"; chmod 755 "$HOME/.local/bin/$f"
done
install -m 755 "$DIR/boot/00-pocket-agent" "$HOME/.termux/boot/00-pocket-agent"
[[ -f $HOME/.config/pocket-agent/blocklist.txt ]] || cp "$DIR/blocklist.example.txt" "$HOME/.config/pocket-agent/blocklist.txt"
command -v claude >/dev/null || echo "note: Claude Code CLI (claude) not found in PATH"
[[ -x $MAESTRO ]] || echo "note: maestro not found at $MAESTRO (set MAESTRO=/path/to/maestro)"
echo "installed. next: edit ~/.config/pocket-agent/blocklist.txt, then: pocket-agent setup && pocket-agent on"
