#!/usr/bin/env bash
# Claude Code Usage Monitor — Statusline Script
#
# Called by Claude Code's statusline feature.
# Receives JSON on stdin, outputs formatted usage bar.
#
# Setup: In Claude Code run /statusline and set command to this script path.

set -euo pipefail

STATE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/claude-usage-monitor"
STATE_FILE="$STATE_DIR/usage-state.json"
mkdir -p "$STATE_DIR"

# Pipe stdin JSON directly into python
python3 -c "
import json, sys, os
from datetime import datetime, timezone

state_file = '$STATE_FILE'
input_data = sys.stdin.read()

try:
    data = json.loads(input_data)
except Exception:
    sys.exit(0)

rate_limits = data.get('rate_limits', {})
context = data.get('context_window', {})

if not rate_limits:
    sys.exit(0)

def make_bar(pct, width=6):
    filled = round(pct / 100 * width)
    empty = width - filled
    if pct >= 90:
        return '\033[31m' + chr(9608) * filled + chr(9617) * empty + '\033[0m'
    elif pct >= 70:
        return '\033[33m' + chr(9608) * filled + chr(9617) * empty + '\033[0m'
    else:
        return '\033[32m' + chr(9608) * filled + chr(9617) * empty + '\033[0m'

def format_reset_time(resets_at):
    if not resets_at:
        return ''
    try:
        if isinstance(resets_at, str):
            reset_dt = datetime.fromisoformat(resets_at.replace('Z', '+00:00'))
        elif isinstance(resets_at, (int, float)):
            reset_dt = datetime.fromtimestamp(resets_at / 1000 if resets_at > 1e12 else resets_at, tz=timezone.utc)
        else:
            return ''
        now = datetime.now(timezone.utc)
        total_seconds = int((reset_dt - now).total_seconds())
        if total_seconds <= 0:
            return 'now'
        elif total_seconds < 3600:
            return f'{total_seconds // 60}m'
        else:
            return f'{total_seconds // 3600}h{(total_seconds % 3600) // 60:02d}m'
    except Exception:
        return ''

five_hour = rate_limits.get('five_hour', {})
seven_day = rate_limits.get('seven_day', {})

five_pct = five_hour.get('used_percentage', 0) or 0
seven_pct = seven_day.get('used_percentage', 0) or 0
five_reset = format_reset_time(five_hour.get('resets_at'))
seven_reset = format_reset_time(seven_day.get('resets_at'))
ctx_pct = context.get('used_percentage', 0) or 0

parts = []

bar = make_bar(five_pct)
reset_str = f' ↻{five_reset}' if five_reset else ''
parts.append(f'5h:{bar} {five_pct:.0f}%{reset_str}')

bar = make_bar(seven_pct)
reset_str = f' ↻{seven_reset}' if seven_reset else ''
parts.append(f'7d:{bar} {seven_pct:.0f}%{reset_str}')

if ctx_pct:
    parts.append(f'ctx:{ctx_pct:.0f}%')

print(' | '.join(parts))

# Cache state for the background daemon
state = {
    'timestamp': datetime.now(timezone.utc).isoformat(),
    'five_hour': {
        'used_percentage': five_pct,
        'resets_at': five_hour.get('resets_at'),
        'reset_display': five_reset
    },
    'seven_day': {
        'used_percentage': seven_pct,
        'resets_at': seven_day.get('resets_at'),
        'reset_display': seven_reset
    },
    'context_window_used_percentage': ctx_pct,
    'raw_rate_limits': rate_limits
}

try:
    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    with open(state_file, 'w') as f:
        json.dump(state, f, indent=2)
except Exception:
    pass
"
