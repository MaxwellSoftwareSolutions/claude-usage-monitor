#!/usr/bin/env bash
# Claude Code Usage Monitor — Installer
#
# Sets up:
# 1. Statusline script for in-session usage display
# 2. Background daemon as systemd user service
# 3. Default configuration

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$HOME/.claude/plugins/usage-monitor"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/claude-usage-monitor"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/claude-usage-monitor"

echo "=== Claude Code Usage Monitor — Installer ==="
echo ""

# --- Step 1: Create directories ---
echo "[1/5] Creating directories..."
mkdir -p "$PLUGIN_DIR"
mkdir -p "$CONFIG_DIR"
mkdir -p "$DATA_DIR"
echo "  ✓ $PLUGIN_DIR"
echo "  ✓ $CONFIG_DIR"
echo "  ✓ $DATA_DIR"

# --- Step 2: Copy statusline script ---
echo ""
echo "[2/5] Installing statusline script..."
cp "$SCRIPT_DIR/statusline.sh" "$PLUGIN_DIR/statusline.sh"
chmod +x "$PLUGIN_DIR/statusline.sh"
echo "  ✓ Installed to $PLUGIN_DIR/statusline.sh"

# --- Step 3: Copy daemon ---
echo ""
echo "[3/5] Installing daemon..."
cp "$SCRIPT_DIR/usage_daemon.py" "$PLUGIN_DIR/usage_daemon.py"
chmod +x "$PLUGIN_DIR/usage_daemon.py"
echo "  ✓ Installed to $PLUGIN_DIR/usage_daemon.py"

# --- Step 4: Create default config ---
echo ""
echo "[4/5] Creating default configuration..."
if [ ! -f "$CONFIG_DIR/config.json" ]; then
    cat > "$CONFIG_DIR/config.json" << 'EOF'
{
  "notification_thresholds": [70, 90, 95],
  "check_interval_seconds": 30,
  "auto_resume": true,
  "auto_resume_delay_seconds": 60,
  "notification_command": "notify-send",
  "log_file": "~/.local/share/claude-usage-monitor/monitor.log",
  "state_file": "~/.local/share/claude-usage-monitor/usage-state.json",
  "claude_home": "~/.claude"
}
EOF
    echo "  ✓ Config written to $CONFIG_DIR/config.json"
else
    echo "  ⊘ Config already exists, skipping"
fi

# --- Step 5: Install systemd service ---
echo ""
echo "[5/5] Setting up systemd user service..."

# Check if systemd user services are available
if command -v systemctl &> /dev/null && systemctl --user status &> /dev/null; then
    python3 "$PLUGIN_DIR/usage_daemon.py" --install-service
    echo "  ✓ Systemd service installed and started"
else
    echo "  ⊘ systemd user services not available"
    echo "  → Run manually: python3 $PLUGIN_DIR/usage_daemon.py"
    echo "  → Or in tmux:   tmux new-session -d -s claude-monitor 'python3 $PLUGIN_DIR/usage_daemon.py'"
fi

# --- Done ---
echo ""
echo "=== Installation Complete ==="
echo ""
echo "Next steps:"
echo "  1. In Claude Code, run /statusline and set the command to:"
echo "     $PLUGIN_DIR/statusline.sh"
echo ""
echo "  2. Check daemon status:"
echo "     systemctl --user status claude-usage-monitor"
echo ""
echo "  3. Check usage manually:"
echo "     python3 $PLUGIN_DIR/usage_daemon.py --check-once"
echo ""
echo "  4. Find rate-limited sessions:"
echo "     python3 $PLUGIN_DIR/usage_daemon.py --find-rate-limited"
echo ""
echo "  5. Edit config:"
echo "     $CONFIG_DIR/config.json"
echo ""
