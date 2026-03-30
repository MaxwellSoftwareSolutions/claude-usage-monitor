# Claude Code Usage Monitor

A plugin system that monitors Claude Code usage limits, displays them on screen, tracks reset times, and auto-resumes rate-limited sessions after limits reset.

## Features

- **Live statusline** — shows usage bars directly in Claude Code's status line
- **Background daemon** — always-on monitor with desktop notifications at configurable thresholds
- **Auto-resume** — detects when rate limits reset and resumes stalled sessions automatically

## Components

| Component | File | Purpose |
|-----------|------|---------|
| Statusline | `statusline.sh` | Formats usage data for Claude Code's built-in status line |
| Daemon | `usage_daemon.py` | Background monitor, notifications, reset tracking |
| Auto-resume | `auto_resume.py` | Detects resets and resumes rate-limited sessions |
| Installer | `install.sh` | One-command setup for all components |

## Quick Start

```bash
git clone https://github.com/YOUR_USERNAME/claude-usage-monitor.git
cd claude-usage-monitor
chmod +x install.sh
./install.sh
```

The installer will:
1. Configure Claude Code's statusline to use the monitor script
2. Set up the background daemon as a systemd user service
3. Enable desktop notifications

## Manual Setup

### 1. Statusline (in-session display)

Configure Claude Code to use the statusline script:

```bash
# Copy to Claude's config
mkdir -p ~/.claude/plugins/usage-monitor
cp statusline.sh ~/.claude/plugins/usage-monitor/
chmod +x ~/.claude/plugins/usage-monitor/statusline.sh
```

Then in Claude Code, run `/statusline` and set the command to:
```
~/.claude/plugins/usage-monitor/statusline.sh
```

### 2. Background Daemon

```bash
# Install (no external dependencies — uses only Python stdlib)
python3 usage_daemon.py --install-service

# Or run manually
python3 usage_daemon.py
```

### 3. Auto-Resume

The auto-resume feature is integrated into the daemon. Enable it with:

```bash
python3 usage_daemon.py --enable-auto-resume
```

## Configuration

Create `~/.config/claude-usage-monitor/config.json`:

```json
{
  "notification_thresholds": [70, 90, 95],
  "check_interval_seconds": 30,
  "auto_resume": true,
  "auto_resume_delay_seconds": 60,
  "notification_command": "notify-send",
  "log_file": "~/.local/share/claude-usage-monitor/monitor.log"
}
```

## How It Works

### Usage Tracking
Claude Code exposes rate limit data through its statusline interface:
- **5-hour window**: Rolling usage with `used_percentage` and `resets_at`
- **7-day window**: Longer-term usage tracking
- **Context window**: Current session context utilization

The statusline script formats this into a visual bar. The daemon caches the data and monitors for resets.

### Reset Detection
The daemon tracks `resets_at` timestamps from the statusline data. When current time passes the reset time, it:
1. Waits a configurable delay (default 60s) for limits to fully clear
2. Scans for rate-limited sessions
3. Triggers auto-resume if enabled

### Auto-Resume Flow
1. Scans `~/.claude/sessions/` for session files
2. Checks agent output directories for "hit your limit" messages
3. Resumes parent sessions via `claude --resume <session-id> --print`
4. Parent sessions re-dispatch failed agents

## Requirements

- Claude Code v2.1.80+ (statusline rate_limits support)
- Python 3.8+
- Linux with `notify-send` (for desktop notifications)
- systemd (optional, for daemon auto-start)

## License

MIT
