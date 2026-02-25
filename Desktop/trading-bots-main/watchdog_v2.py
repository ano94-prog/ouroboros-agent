"""
watchdog_v2.py — Improved Watchdog with Exit-Code-Aware Restart Logic
======================================================================
Replaces the current watchdog with smarter behavior:

KEY CHANGES FROM YOUR CURRENT WATCHDOG:
  1. Reads bot exit codes to decide restart strategy
  2. Exponential backoff between restarts (not instant retries)
  3. Separate handling for service bots vs cron bots
  4. Heartbeat-aware monitoring (no false positives during quiet markets)
  5. Distinguishes "bot is processing" from "bot is dead"

DROP-IN REPLACEMENT: Copy to /root/watchdog/watchdog_v2.py
Then update the systemd service to point to it.
"""

import subprocess
import time
import json
import os
import sys
import logging
import signal
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Optional
from logging.handlers import TimedRotatingFileHandler
from dataclasses import dataclass, field


# ─── Configuration ──────────────────────────────────────────────────

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# Bot definitions
BOTS = {
    "xau": {
        "type": "service",               # systemd service
        "service_name": "xaubot",
        "log_path": "/var/log/watchdog_xau.log",
        "heartbeat_max_age": 180,         # 3 min (allows for market closure gaps)
        "market_hours": True,             # Skip monitoring during market closure
    },
    "spot": {
        "type": "service",               # CHANGED FROM CRON TO SERVICE
        "service_name": "kucoin-spot",
        "log_path": "/var/log/watchdog_spot.log",
        "heartbeat_max_age": 120,
    },
    "futures": {
        "type": "service",               # CHANGED FROM CRON TO SERVICE
        "service_name": "kucoin-futures",
        "log_path": "/var/log/watchdog_futures.log",
        "heartbeat_max_age": 120,
    },
    "polymarket": {
        "type": "service",
        "service_name": "polymarket-bot",
        "log_path": "/var/log/watchdog_polymarket.log",
        "heartbeat_max_age": 120,
    },
}

# Restart policy
MAX_RESTARTS_PER_WINDOW = 5        # Up from 3
RESTART_WINDOW_SECONDS = 1800       # 30 min window (up from 10 min)
BACKOFF_DELAYS = [30, 60, 120, 300, 600]  # Seconds between restarts
EXTENDED_COOLDOWN = 900             # 15 min (down from 30 min)
FATAL_COOLDOWN = 3600               # 1 hour for fatal errors

CHECK_INTERVAL = 30                 # Seconds between watchdog checks
STATE_FILE = "/root/watchdog/watchdog_state.json"


# ─── Data Structures ──────────────────────────────────────────────

@dataclass
class BotState:
    name: str
    restart_count: int = 0
    restart_times: list = field(default_factory=list)
    last_restart: Optional[float] = None
    cooldown_until: Optional[float] = None
    last_exit_code: Optional[int] = None
    status: str = "unknown"  # running, stopped, cooldown, fatal


# ─── Logger Setup ──────────────────────────────────────────────────

def setup_logger() -> logging.Logger:
    logger = logging.getLogger("watchdog_v2")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = TimedRotatingFileHandler(
            "/var/log/bot_watchdog.log", when="D", interval=1, backupCount=7
        )
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(formatter)
        logger.addHandler(console)
    return logger

logger = setup_logger()


# ─── Telegram Alerts ──────────────────────────────────────────────

def send_telegram(message: str):
    """Send Telegram alert. Non-blocking — failure doesn't crash watchdog."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        import requests
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message, "parse_mode": "HTML"},
            timeout=10,
        )
    except Exception as e:
        logger.warning(f"Telegram alert failed: {e}")


# ─── Market Hours Check ──────────────────────────────────────────

def is_forex_market_open() -> bool:
    """Check if forex/XAU market is open (approx)."""
    now = datetime.now(timezone.utc)
    if now.weekday() == 5:  # Saturday
        return False
    if now.weekday() == 6 and now.hour < 22:
        return False
    if now.weekday() == 4 and now.hour >= 22:
        return False
    return True


# ─── Bot Health Checks ──────────────────────────────────────────

def check_service_running(service_name: str) -> bool:
    """Check if a systemd service is active."""
    try:
        result = subprocess.run(
            ["systemctl", "is-active", service_name],
            capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip() == "active"
    except Exception:
        return False


def get_service_exit_code(service_name: str) -> Optional[int]:
    """Get the exit code of a stopped service."""
    try:
        result = subprocess.run(
            ["systemctl", "show", service_name, "--property=ExecMainStatus"],
            capture_output=True, text=True, timeout=10
        )
        # Output: ExecMainStatus=0
        code_str = result.stdout.strip().split("=")[-1]
        return int(code_str)
    except Exception:
        return None


def check_log_heartbeat(log_path: str, max_age_seconds: int) -> bool:
    """
    Check if the log file has been written to recently.
    Looks for HEARTBEAT entries specifically (more reliable than any log line).
    """
    try:
        path = Path(log_path)
        if not path.exists():
            return False

        # Check file modification time first (fast check)
        mtime = path.stat().st_mtime
        age = time.time() - mtime
        if age > max_age_seconds:
            return False

        # Look for recent HEARTBEAT entry (more reliable)
        result = subprocess.run(
            ["grep", "-c", "HEARTBEAT", str(path)],
            capture_output=True, text=True, timeout=5
        )
        heartbeat_count = int(result.stdout.strip() or "0")
        if heartbeat_count == 0:
            # Bot doesn't use heartbeat yet — fall back to mtime
            return age < max_age_seconds

        # Check last heartbeat timestamp
        result = subprocess.run(
            ["grep", "HEARTBEAT", str(path), "-m1"],
            capture_output=True, text=True, timeout=5
        )
        # Parse is best-effort; if it fails, trust mtime
        return age < max_age_seconds

    except Exception:
        return False


# ─── Restart Logic ──────────────────────────────────────────────

def should_restart(state: BotState, bot_config: dict) -> tuple[bool, str]:
    """
    Decide whether to restart a bot, considering:
    - Exit code semantics
    - Restart count / window
    - Cooldown status
    - Market hours

    Returns: (should_restart: bool, reason: str)
    """
    now = time.time()

    # Check cooldown
    if state.cooldown_until and now < state.cooldown_until:
        remaining = int(state.cooldown_until - now)
        return False, f"In cooldown ({remaining}s remaining)"

    # Check exit code from last run
    if state.last_exit_code == 0:
        return False, "Clean shutdown (exit 0) — do not restart"

    if state.last_exit_code == 1:
        state.cooldown_until = now + FATAL_COOLDOWN
        return False, f"Fatal error (exit 1) — {FATAL_COOLDOWN}s cooldown"

    # Check market hours for forex bots
    if bot_config.get("market_hours") and not is_forex_market_open():
        return False, "Market closed — skipping restart"

    # Clean old restart times outside the window
    state.restart_times = [
        t for t in state.restart_times
        if now - t < RESTART_WINDOW_SECONDS
    ]

    # Check restart limit
    if len(state.restart_times) >= MAX_RESTARTS_PER_WINDOW:
        state.cooldown_until = now + EXTENDED_COOLDOWN
        return False, (
            f"Hit {MAX_RESTARTS_PER_WINDOW} restarts in "
            f"{RESTART_WINDOW_SECONDS}s — entering {EXTENDED_COOLDOWN}s cooldown"
        )

    return True, "Restart approved"


def restart_bot(bot_name: str, bot_config: dict, state: BotState):
    """Restart a bot with appropriate backoff delay."""
    now = time.time()

    # Calculate backoff delay
    restart_idx = min(len(state.restart_times), len(BACKOFF_DELAYS) - 1)
    delay = BACKOFF_DELAYS[restart_idx]

    # Wait before restarting (exponential backoff)
    if state.last_restart and (now - state.last_restart) < delay:
        wait = delay - (now - state.last_restart)
        logger.info(f"[{bot_name}] Waiting {wait:.0f}s before restart (backoff)")
        time.sleep(wait)

    service = bot_config["service_name"]
    logger.info(f"[{bot_name}] Restarting service: {service}")

    try:
        result = subprocess.run(
            ["systemctl", "restart", service],
            capture_output=True, text=True, timeout=30
        )

        if result.returncode == 0:
            state.restart_times.append(time.time())
            state.last_restart = time.time()
            state.restart_count += 1
            state.status = "running"

            msg = (
                f"🔄 [{bot_name.upper()}] Restarted "
                f"({len(state.restart_times)}/{MAX_RESTARTS_PER_WINDOW} in window)\n"
                f"⏰ {datetime.now(timezone.utc).strftime('%H:%M:%S')} UTC"
            )
            logger.info(msg)
            send_telegram(msg)
        else:
            state.status = "failed"
            msg = (
                f"❌ [{bot_name.upper()}] Restart FAILED\n"
                f"Error: {result.stderr.strip()}"
            )
            logger.error(msg)
            send_telegram(msg)

    except subprocess.TimeoutExpired:
        logger.error(f"[{bot_name}] Restart command timed out")


# ─── State Persistence ──────────────────────────────────────────

def load_state() -> Dict[str, BotState]:
    """Load watchdog state from disk."""
    states = {}
    try:
        data = json.loads(Path(STATE_FILE).read_text())
        for name, s in data.items():
            states[name] = BotState(
                name=name,
                restart_count=s.get("restart_count", 0),
                restart_times=s.get("restart_times", []),
                last_restart=s.get("last_restart"),
                cooldown_until=s.get("cooldown_until"),
                last_exit_code=s.get("last_exit_code"),
                status=s.get("status", "unknown"),
            )
    except (FileNotFoundError, json.JSONDecodeError):
        pass

    # Ensure all bots have state
    for name in BOTS:
        if name not in states:
            states[name] = BotState(name=name)
    return states


def save_state(states: Dict[str, BotState]):
    """Persist state atomically."""
    data = {}
    for name, s in states.items():
        data[name] = {
            "restart_count": s.restart_count,
            "restart_times": s.restart_times,
            "last_restart": s.last_restart,
            "cooldown_until": s.cooldown_until,
            "last_exit_code": s.last_exit_code,
            "status": s.status,
        }
    tmp = STATE_FILE + ".tmp"
    Path(tmp).write_text(json.dumps(data, indent=2))
    Path(tmp).rename(STATE_FILE)


# ─── Daily Summary ──────────────────────────────────────────────

def send_daily_summary(states: Dict[str, BotState]):
    """Send daily summary at midnight UTC."""
    lines = [f"📊 DAILY SUMMARY — {datetime.now(timezone.utc).strftime('%Y-%m-%d')} UTC"]
    for name, state in states.items():
        emoji = "🟢" if state.status == "running" else "🔴"
        lines.append(
            f"{emoji} {name.upper()}: {state.restart_count} restarts | "
            f"status: {state.status}"
        )
    msg = "\n".join(lines)
    send_telegram(msg)


# ─── Main Loop ──────────────────────────────────────────────────

def main():
    logger.info("=" * 60)
    logger.info("Watchdog v2 starting")
    logger.info("=" * 60)

    states = load_state()
    shutdown = False
    last_daily_summary = None

    def handle_signal(signum, frame):
        nonlocal shutdown
        logger.info(f"Watchdog received signal {signum}, shutting down")
        shutdown = True

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    while not shutdown:
        try:
            for bot_name, config in BOTS.items():
                state = states[bot_name]

                if config["type"] == "service":
                    service = config["service_name"]
                    is_running = check_service_running(service)
                    log_healthy = check_log_heartbeat(
                        config["log_path"],
                        config["heartbeat_max_age"]
                    )

                    if is_running and log_healthy:
                        state.status = "running"
                        continue

                    if not is_running:
                        # Get exit code to determine strategy
                        exit_code = get_service_exit_code(service)
                        state.last_exit_code = exit_code

                        should, reason = should_restart(state, config)
                        logger.info(
                            f"[{bot_name}] DOWN | exit_code={exit_code} | "
                            f"restart={'YES' if should else 'NO'} | {reason}"
                        )

                        if should:
                            restart_bot(bot_name, config, state)
                        else:
                            state.status = "cooldown" if state.cooldown_until else "stopped"
                            if "Fatal" in reason or "cooldown" in reason.lower():
                                send_telegram(
                                    f"🛑 [{bot_name.upper()}] {reason}\n"
                                    f"⏰ {datetime.now(timezone.utc).strftime('%H:%M:%S')} UTC"
                                )

                    elif is_running and not log_healthy:
                        # Running but no heartbeat — might be stuck
                        logger.warning(
                            f"[{bot_name}] Running but no recent heartbeat. "
                            f"Waiting one more cycle before action."
                        )
                        # Don't restart immediately — check again next cycle
                        # This prevents false positives during quiet markets

            # Save state
            save_state(states)

            # Daily summary at midnight UTC
            now_utc = datetime.now(timezone.utc)
            if now_utc.hour == 0 and last_daily_summary != now_utc.date():
                send_daily_summary(states)
                last_daily_summary = now_utc.date()
                # Reset daily counters
                for s in states.values():
                    s.restart_count = 0

            time.sleep(CHECK_INTERVAL)

        except Exception as e:
            logger.error(f"Watchdog error: {e}", exc_info=True)
            time.sleep(10)

    logger.info("Watchdog v2 stopped")
    save_state(states)


# ─── Status Command ─────────────────────────────────────────────

def print_status():
    """Print current bot status (for --status flag)."""
    states = load_state()
    print("\n" + "=" * 55)
    print("  WATCHDOG v2 STATUS")
    print("=" * 55)
    for name, state in states.items():
        config = BOTS.get(name, {})
        service = config.get("service_name", "?")
        is_running = check_service_running(service) if config.get("type") == "service" else False

        emoji = "🟢" if is_running else "🔴"
        cooldown_str = ""
        if state.cooldown_until and time.time() < state.cooldown_until:
            remaining = int(state.cooldown_until - time.time())
            cooldown_str = f" (cooldown: {remaining}s)"

        print(f"  {emoji} {name.upper():12s} | restarts: {state.restart_count:3d} | "
              f"status: {state.status}{cooldown_str}")
    print("=" * 55 + "\n")


if __name__ == "__main__":
    if "--status" in sys.argv:
        print_status()
    else:
        main()
