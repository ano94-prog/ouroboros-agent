#!/usr/bin/env python3
"""
Squeeze Monitor - Alerts on squeeze events
"""
import json
import os
import sys
import numpy as np
from datetime import datetime, timezone, timedelta

STATE_FILE = '/root/kucoin_trader/state/bot_state.json'
ALERT_SENT_FILE = '/root/kucoin_trader/state/squeeze_alerts.json'
LOCK_FILE = '/tmp/squeeze_monitor.pid'

def sanitize_for_json(obj):
    """Convert numpy/pandas types to native Python types for JSON serialization"""
    if isinstance(obj, dict):
        return {k: sanitize_for_json(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [sanitize_for_json(v) for v in obj]
    elif isinstance(obj, (np.bool_)):
        return bool(obj)
    elif isinstance(obj, (np.integer, np.int64, np.int32)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float64, np.float32)):
        return float(obj)
    return obj

def is_process_running(pid):
    """Check if a process with given PID is still running"""
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ProcessLookupError):
        return False

def acquire_lock():
    """Acquire PID-based lock file with stale lock detection"""
    try:
        # Try to create lock file exclusively
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR | os.O_EXCL)
        # Write current PID
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        # Lock file exists, check if it's stale
        try:
            with open(LOCK_FILE, 'r') as f:
                old_pid = int(f.read().strip())
            if is_process_running(old_pid):
                print(f"Another instance running with PID {old_pid}, skipping")
                return False
            else:
                # Stale lock, remove it and try again
                print(f"Removing stale lock from PID {old_pid}")
                os.remove(LOCK_FILE)
                return acquire_lock()  # Retry
        except (ValueError, FileNotFoundError):
            # Corrupted or missing lock file, remove and retry
            try:
                os.remove(LOCK_FILE)
                return acquire_lock()
            except:
                return False
    except Exception as e:
        print(f"Lock acquisition error: {e}")
        return False

def release_lock():
    """Release the lock file"""
    try:
        if os.path.exists(LOCK_FILE):
            with open(LOCK_FILE, 'r') as f:
                pid = int(f.read().strip())
            if pid == os.getpid():
                os.remove(LOCK_FILE)
    except Exception as e:
        print(f"Lock release error: {e}")

def load_alerts():
    if os.path.exists(ALERT_SENT_FILE):
        with open(ALERT_SENT_FILE, 'r') as f:
            return json.load(f)
    return {'six_hour_alert': False, 'squeeze_end_alert': False, 'last_squeeze_start': None}

def save_alerts(alerts):
    with open(ALERT_SENT_FILE, 'w') as f:
        json.dump(sanitize_for_json(alerts), f, indent=2)

def send_alert(message):
    # Log to file
    log_path = '/root/kucoin_trader/logs/squeeze_monitor.log'
    with open(log_path, 'a') as f:
        f.write(f"{datetime.now(timezone.utc).isoformat()} | {message}\n")
    print(message)
    # Could add Telegram here if needed

def main():
    with open(STATE_FILE, 'r') as f:
        state = json.load(f)
    
    alerts = load_alerts()
    
    in_squeeze = state.get('in_squeeze', False)
    squeeze_start = state.get('squeeze_start_time')
    breakout_triggered = state.get('squeeze_breakout_triggered', False)
    current_squeeze_start_price = state.get('squeeze_start_price')
    
    # Check if this is a new squeeze (reset alerts)
    if squeeze_start != alerts.get('last_squeeze_start'):
        alerts = {'six_hour_alert': False, 'squeeze_end_alert': False, 'last_squeeze_start': squeeze_start}
        save_alerts(alerts)
        send_alert(f"🟡 New squeeze detected - monitoring started")
        return
    
    if in_squeeze and squeeze_start:
        # Calculate duration
        start = datetime.fromisoformat(squeeze_start)
        duration = datetime.now(timezone.utc) - start
        hours = duration.total_seconds() / 3600
        
        # Check for 6 hour milestone
        if hours >= 6 and not alerts['six_hour_alert'] and breakout_triggered:
            bb_width = state.get('last_bb_width', 0)
            start_price = state.get('squeeze_start_price', 'N/A')
            send_alert(f"🚨 SQUEEZE BREAKOUT ELIGIBLE! Duration: {hours:.1f}h | BB: {bb_width:.4f} | Start Price: ${start_price}")
            alerts['six_hour_alert'] = True
            save_alerts(alerts)
        
        # Log progress every hour
        if int(hours) > 0 and int(hours) % 1 == 0:
            pass  # Optional: hourly updates
    
    elif not in_squeeze and alerts['last_squeeze_start'] and not alerts['squeeze_end_alert']:
        # Squeeze ended
        bb_width = state.get('last_bb_width', 0)
        start_price = state.get('squeeze_start_price')
        send_alert(f"✅ SQUEEZE ENDED - BB width: {bb_width:.4f} | Monitoring complete")
        alerts['squeeze_end_alert'] = True
        save_alerts(alerts)

if __name__ == "__main__":
    if not acquire_lock():
        sys.exit(0)
    
    try:
        main()
    finally:
        release_lock()
