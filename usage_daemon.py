#!/usr/bin/env python3
"""
Claude Code Usage Monitor Daemon

Background service that:
1. Monitors usage limit state (cached by statusline script)
2. Sends desktop notifications at configurable thresholds
3. Tracks reset times and triggers auto-resume when limits clear
"""

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# --- Configuration ---

DEFAULT_CONFIG = {
    "notification_thresholds": [70, 90, 95],
    "check_interval_seconds": 30,
    "auto_resume": True,
    "auto_resume_delay_seconds": 60,
    "notification_command": "notify-send",
    "log_file": "~/.local/share/claude-usage-monitor/monitor.log",
    "state_file": "~/.local/share/claude-usage-monitor/usage-state.json",
    "claude_home": "~/.claude",
}


def load_config():
    """Load config from XDG config dir, falling back to defaults."""
    config_paths = [
        Path("~/.config/claude-usage-monitor/config.json").expanduser(),
        Path("config.json"),
    ]

    config = DEFAULT_CONFIG.copy()

    for path in config_paths:
        if path.exists():
            try:
                with open(path) as f:
                    user_config = json.load(f)
                config.update(user_config)
                break
            except (json.JSONDecodeError, OSError):
                pass

    # Expand paths
    for key in ("log_file", "state_file", "claude_home"):
        config[key] = os.path.expanduser(config[key])

    return config


# --- Notification ---


def send_notification(config, title, message, urgency="normal"):
    """Send a desktop notification."""
    cmd = config["notification_command"]

    try:
        if cmd == "notify-send":
            subprocess.run(
                ["notify-send", f"--urgency={urgency}", "--app-name=Claude Usage Monitor", title, message],
                timeout=5,
                capture_output=True,
            )
        elif cmd == "osascript":
            # macOS fallback
            subprocess.run(
                ["osascript", "-e", f'display notification "{message}" with title "{title}"'],
                timeout=5,
                capture_output=True,
            )
        else:
            subprocess.run([cmd, title, message], timeout=5, capture_output=True)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        logging.warning(f"Failed to send notification via {cmd}")


# --- State Management ---


def read_usage_state(config):
    """Read the cached usage state written by the statusline script."""
    state_file = config["state_file"]

    if not os.path.exists(state_file):
        return None

    try:
        # Only read if file was updated in the last 10 minutes
        mtime = os.path.getmtime(state_file)
        age_seconds = time.time() - mtime

        if age_seconds > 600:
            return None

        with open(state_file) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def parse_reset_time(resets_at):
    """Parse a resets_at value into a datetime object."""
    if not resets_at:
        return None

    try:
        if isinstance(resets_at, str):
            return datetime.fromisoformat(resets_at.replace("Z", "+00:00"))
        elif isinstance(resets_at, (int, float)):
            ts = resets_at / 1000 if resets_at > 1e12 else resets_at
            return datetime.fromtimestamp(ts, tz=timezone.utc)
    except (ValueError, OSError):
        return None

    return None


# --- Rate-Limited Session Detection ---


def find_rate_limited_sessions(config):
    """Find sessions/agents that were stopped due to rate limits."""
    claude_home = config["claude_home"]
    rate_limited = []

    # Check agent output files in /tmp for rate limit messages
    tmp_base = Path("/tmp")
    for claude_dir in tmp_base.glob("claude-*"):
        if not claude_dir.is_dir():
            continue

        for project_dir in claude_dir.iterdir():
            if not project_dir.is_dir():
                continue

            tasks_dir = project_dir / "tasks"
            if not tasks_dir.exists():
                continue

            # Find the session ID from the directory structure
            session_dirs = list(project_dir.iterdir())
            for session_dir in session_dirs:
                if not session_dir.is_dir():
                    continue

                task_dir = session_dir / "tasks"
                if not task_dir.exists():
                    continue

                for output_file in task_dir.glob("*.output"):
                    try:
                        content = output_file.read_text(errors="ignore")
                        if "hit your limit" in content.lower() or "resets" in content.lower():
                            rate_limited.append(
                                {
                                    "output_file": str(output_file),
                                    "session_dir": str(session_dir),
                                    "session_id": session_dir.name,
                                    "agent_id": output_file.stem,
                                }
                            )
                    except OSError:
                        continue

    # Also check sessions directory for active sessions
    sessions_dir = Path(claude_home) / "sessions"
    if sessions_dir.exists():
        for session_file in sessions_dir.glob("*.json"):
            try:
                with open(session_file) as f:
                    session = json.load(f)

                pid = session.get("pid")
                session_id = session.get("sessionId")

                if pid and session_id:
                    # Check if process is still alive
                    try:
                        os.kill(pid, 0)
                        # Process is alive — it might be waiting on rate limit
                        rate_limited.append(
                            {
                                "session_file": str(session_file),
                                "session_id": session_id,
                                "pid": pid,
                                "cwd": session.get("cwd", ""),
                                "type": "active_session",
                            }
                        )
                    except OSError:
                        # Process is dead
                        pass
            except (json.JSONDecodeError, OSError):
                continue

    return rate_limited


def resume_sessions(config, rate_limited_sessions):
    """Resume rate-limited sessions after limits reset."""
    resumed = []

    for session in rate_limited_sessions:
        session_id = session.get("session_id")
        if not session_id:
            continue

        # Only resume parent sessions (not individual agent output files)
        if session.get("type") != "active_session":
            continue

        try:
            logging.info(f"Resuming session {session_id} (cwd: {session.get('cwd', 'unknown')})")

            result = subprocess.run(
                [
                    "claude",
                    "--resume",
                    session_id,
                    "--print",
                    "Rate limits have reset. Please continue with any pending work. "
                    "Check for any background agents that were stopped due to rate limits "
                    "and re-dispatch them.",
                ],
                capture_output=True,
                text=True,
                timeout=300,
                cwd=session.get("cwd") or None,
            )

            if result.returncode == 0:
                resumed.append(session_id)
                logging.info(f"Successfully resumed session {session_id}")
            else:
                logging.warning(f"Failed to resume session {session_id}: {result.stderr[:200]}")

        except subprocess.TimeoutExpired:
            logging.warning(f"Resume timed out for session {session_id}")
        except FileNotFoundError:
            logging.error("Claude CLI not found in PATH")
            break

    return resumed


# --- Main Monitor Loop ---


class UsageMonitor:
    """Main monitoring class that tracks state and triggers actions."""

    def __init__(self, config):
        self.config = config
        self.notified_thresholds = {"five_hour": set(), "seven_day": set()}
        self.last_five_hour_pct = 0
        self.last_seven_day_pct = 0
        self.was_rate_limited = False
        self.reset_time_five = None
        self.reset_time_seven = None
        self.running = True

    def check_and_notify(self, state):
        """Check usage levels and send notifications if thresholds crossed."""
        if not state:
            return

        five_hour = state.get("five_hour", {})
        seven_day = state.get("seven_day", {})

        five_pct = five_hour.get("used_percentage", 0) or 0
        seven_pct = seven_day.get("used_percentage", 0) or 0

        # Track reset times
        five_reset = parse_reset_time(five_hour.get("resets_at"))
        seven_reset = parse_reset_time(seven_day.get("resets_at"))

        if five_reset:
            self.reset_time_five = five_reset
        if seven_reset:
            self.reset_time_seven = seven_reset

        # Check thresholds for 5-hour window
        for threshold in self.config["notification_thresholds"]:
            if five_pct >= threshold and threshold not in self.notified_thresholds["five_hour"]:
                self.notified_thresholds["five_hour"].add(threshold)
                urgency = "critical" if threshold >= 95 else "normal"
                reset_str = five_hour.get("reset_display", "")
                reset_info = f" Resets in {reset_str}" if reset_str else ""
                send_notification(
                    self.config,
                    f"Claude Usage: {five_pct:.0f}% (5h window)",
                    f"You've used {five_pct:.0f}% of your 5-hour limit.{reset_info}",
                    urgency=urgency,
                )
                logging.info(f"Notification sent: 5h window at {five_pct:.0f}% (threshold: {threshold}%)")

        # Check thresholds for 7-day window
        for threshold in self.config["notification_thresholds"]:
            if seven_pct >= threshold and threshold not in self.notified_thresholds["seven_day"]:
                self.notified_thresholds["seven_day"].add(threshold)
                urgency = "critical" if threshold >= 95 else "normal"
                reset_str = seven_day.get("reset_display", "")
                reset_info = f" Resets in {reset_str}" if reset_str else ""
                send_notification(
                    self.config,
                    f"Claude Usage: {seven_pct:.0f}% (7-day window)",
                    f"You've used {seven_pct:.0f}% of your 7-day limit.{reset_info}",
                    urgency=urgency,
                )
                logging.info(f"Notification sent: 7d window at {seven_pct:.0f}% (threshold: {threshold}%)")

        # Detect rate limit hit (100%)
        if five_pct >= 99 or seven_pct >= 99:
            if not self.was_rate_limited:
                self.was_rate_limited = True
                logging.info("Rate limit detected — monitoring for reset")
                send_notification(
                    self.config,
                    "Claude: Rate Limit Hit",
                    "You've hit the usage limit. Monitoring for reset...",
                    urgency="critical",
                )

        # Detect reset (usage drops significantly or reset time has passed)
        if self.was_rate_limited:
            reset_detected = False

            # Check if usage dropped
            if five_pct < 50 and self.last_five_hour_pct >= 99:
                reset_detected = True
            elif seven_pct < 50 and self.last_seven_day_pct >= 99:
                reset_detected = True

            # Check if reset time has passed
            now = datetime.now(timezone.utc)
            if self.reset_time_five and now > self.reset_time_five:
                reset_detected = True
            if self.reset_time_seven and now > self.reset_time_seven:
                reset_detected = True

            if reset_detected:
                self.handle_reset()

        self.last_five_hour_pct = five_pct
        self.last_seven_day_pct = seven_pct

    def handle_reset(self):
        """Handle rate limit reset — notify and optionally auto-resume."""
        logging.info("Rate limit reset detected!")
        self.was_rate_limited = False
        self.notified_thresholds = {"five_hour": set(), "seven_day": set()}

        send_notification(
            self.config,
            "Claude: Limits Reset!",
            "Rate limits have reset. "
            + ("Auto-resuming stalled sessions..." if self.config["auto_resume"] else "Ready to use."),
            urgency="normal",
        )

        if self.config["auto_resume"]:
            delay = self.config["auto_resume_delay_seconds"]
            logging.info(f"Waiting {delay}s before auto-resume...")
            time.sleep(delay)

            rate_limited = find_rate_limited_sessions(self.config)
            if rate_limited:
                logging.info(f"Found {len(rate_limited)} potentially rate-limited sessions")
                resumed = resume_sessions(self.config, rate_limited)
                if resumed:
                    send_notification(
                        self.config,
                        "Claude: Sessions Resumed",
                        f"Auto-resumed {len(resumed)} session(s) after rate limit reset.",
                    )
                    logging.info(f"Resumed {len(resumed)} sessions: {resumed}")
            else:
                logging.info("No rate-limited sessions found to resume")

    def run(self):
        """Main monitoring loop."""
        logging.info("Claude Usage Monitor started")
        logging.info(f"Check interval: {self.config['check_interval_seconds']}s")
        logging.info(f"Notification thresholds: {self.config['notification_thresholds']}")
        logging.info(f"Auto-resume: {self.config['auto_resume']}")

        while self.running:
            try:
                state = read_usage_state(self.config)
                if state:
                    self.check_and_notify(state)

                # Also check if reset time has passed even without fresh state
                now = datetime.now(timezone.utc)
                if self.was_rate_limited:
                    if (self.reset_time_five and now > self.reset_time_five) or (
                        self.reset_time_seven and now > self.reset_time_seven
                    ):
                        self.handle_reset()

                time.sleep(self.config["check_interval_seconds"])

            except KeyboardInterrupt:
                break
            except Exception as e:
                logging.error(f"Monitor error: {e}")
                time.sleep(self.config["check_interval_seconds"])

        logging.info("Claude Usage Monitor stopped")

    def stop(self, *args):
        """Signal handler for graceful shutdown."""
        self.running = False


# --- Service Installation ---


SYSTEMD_SERVICE = """[Unit]
Description=Claude Code Usage Monitor
After=network.target

[Service]
Type=simple
ExecStart={python} {script}
Restart=on-failure
RestartSec=10
Environment=DISPLAY=:0
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/%U/bus

[Install]
WantedBy=default.target
"""


def install_service():
    """Install as a systemd user service."""
    service_dir = Path("~/.config/systemd/user").expanduser()
    service_dir.mkdir(parents=True, exist_ok=True)

    service_file = service_dir / "claude-usage-monitor.service"
    script_path = Path(__file__).resolve()
    python_path = sys.executable

    service_content = SYSTEMD_SERVICE.format(python=python_path, script=script_path)

    service_file.write_text(service_content)
    print(f"Service file written to {service_file}")

    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "claude-usage-monitor.service"], check=True)
    subprocess.run(["systemctl", "--user", "start", "claude-usage-monitor.service"], check=True)

    print("Service installed and started!")
    print("  Status: systemctl --user status claude-usage-monitor")
    print("  Logs:   journalctl --user -u claude-usage-monitor -f")


# --- CLI ---


def main():
    parser = argparse.ArgumentParser(description="Claude Code Usage Monitor Daemon")
    parser.add_argument("--install-service", action="store_true", help="Install as systemd user service")
    parser.add_argument("--enable-auto-resume", action="store_true", help="Enable auto-resume in config")
    parser.add_argument("--check-once", action="store_true", help="Check usage once and exit")
    parser.add_argument("--find-rate-limited", action="store_true", help="List rate-limited sessions")
    parser.add_argument("--resume-now", action="store_true", help="Resume rate-limited sessions immediately")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")

    args = parser.parse_args()
    config = load_config()

    # Setup logging
    log_file = config["log_file"]
    os.makedirs(os.path.dirname(log_file), exist_ok=True)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_file),
            logging.StreamHandler(sys.stdout),
        ],
    )

    if args.install_service:
        install_service()
        return

    if args.enable_auto_resume:
        config_dir = Path("~/.config/claude-usage-monitor").expanduser()
        config_dir.mkdir(parents=True, exist_ok=True)
        config_file = config_dir / "config.json"
        config["auto_resume"] = True
        with open(config_file, "w") as f:
            json.dump(config, f, indent=2)
        print(f"Auto-resume enabled in {config_file}")
        return

    if args.find_rate_limited:
        sessions = find_rate_limited_sessions(config)
        if sessions:
            print(f"Found {len(sessions)} potentially rate-limited sessions:")
            for s in sessions:
                print(f"  - {s.get('session_id', 'unknown')} ({s.get('type', 'agent')})")
                if s.get("cwd"):
                    print(f"    cwd: {s['cwd']}")
                if s.get("output_file"):
                    print(f"    output: {s['output_file']}")
        else:
            print("No rate-limited sessions found")
        return

    if args.resume_now:
        sessions = find_rate_limited_sessions(config)
        if sessions:
            resumed = resume_sessions(config, sessions)
            print(f"Resumed {len(resumed)} sessions")
        else:
            print("No sessions to resume")
        return

    if args.check_once:
        state = read_usage_state(config)
        if state:
            five = state.get("five_hour", {})
            seven = state.get("seven_day", {})
            print(f"5-hour: {five.get('used_percentage', 0):.0f}% (resets: {five.get('reset_display', 'N/A')})")
            print(f"7-day:  {seven.get('used_percentage', 0):.0f}% (resets: {seven.get('reset_display', 'N/A')})")
            print(f"Context: {state.get('context_window_used_percentage', 0):.0f}%")
            print(f"Last update: {state.get('timestamp', 'unknown')}")
        else:
            print("No recent usage state available. Make sure a Claude Code session is active with the statusline configured.")
        return

    # Run daemon
    monitor = UsageMonitor(config)
    signal.signal(signal.SIGTERM, monitor.stop)
    signal.signal(signal.SIGINT, monitor.stop)
    monitor.run()


if __name__ == "__main__":
    main()
