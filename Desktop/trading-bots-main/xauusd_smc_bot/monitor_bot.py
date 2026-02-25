#!/usr/bin/env python3
"""
XAUUSD Bot Health Monitor
Runs every 2 minutes via cron
Sends Telegram alerts on issues, auto-restarts if needed
"""

import os
import sys
import subprocess
import time
import re
from datetime import datetime, timezone
from notifications import send_message

BOT_LOG = "/root/projects/xauusd_smc_bot/xauusd_bot.log"
STATE_FILE = "/tmp/xau_monitor_state.json"
MAX_DISCONNECT_MINUTES = 2
RESTART_THRESHOLD = 3  # Restart after 3 consecutive disconnects

def get_last_log_lines(n=50):
    """Get last N lines from bot log"""
    try:
        result = subprocess.run(
            ["tail", "-n", str(n), BOT_LOG],
            capture_output=True,
            text=True,
            timeout=5
        )
        return result.stdout
    except:
        return ""

def check_bot_status():
    """Check if bot process is running"""
    try:
        result = subprocess.run(
            ["systemctl", "is-active", "xauusd-bot"],
            capture_output=True,
            text=True,
            timeout=5
        )
        return result.stdout.strip() == "active"
    except:
        return False

def check_connection_health():
    """Analyze log for connection issues"""
    log_content = get_last_log_lines(100)
    
    # Check for recent successful connection
    connected = '"authenticated":true' in log_content
    
    # Check for disconnect patterns
    disconnects = log_content.count("connection dropped")
    reconnects = log_content.count("connection established")
    errors = log_content.count("ERROR")
    
    # Get timestamp of last activity
    last_activity = None
    for line in log_content.split('\n'):
        if '2026-' in line:
            try:
                timestamp_str = line.split(',')[0]
                last_activity = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S")
                break
            except:
                continue
    
    # Calculate minutes since last activity
    mins_since_activity = 999
    if last_activity:
        mins_since_activity = (datetime.now() - last_activity).total_seconds() / 60
    
    return {
        'connected': connected,
        'disconnects': disconnects,
        'reconnects': reconnects,
        'errors': errors,
        'mins_since_activity': mins_since_activity,
        'healthy': connected and disconnects < 3 and mins_since_activity < 5
    }

def restart_bot():
    """Restart the bot service"""
    try:
        subprocess.run(
            ["systemctl", "restart", "xauusd-bot"],
            capture_output=True,
            timeout=10
        )
        return True
    except:
        return False

def load_state():
    """Load monitor state"""
    import json
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, 'r') as f:
                return json.load(f)
        except:
            pass
    return {
        'consecutive_failures': 0,
        'last_alert': None,
        'last_restart': None
    }

def save_state(state):
    """Save monitor state"""
    import json
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f)

def should_alert(state):
    """Check if we should send alert (throttle to every 10 min)"""
    if not state['last_alert']:
        return True
    
    last = datetime.fromisoformat(state['last_alert'])
    mins_since = (datetime.now(timezone.utc) - last).total_seconds() / 60
    return mins_since > 10

def main():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    
    # Check bot running
    if not check_bot_status():
        send_message(f"🚨 XAU Bot DOWN at {now}\nProcess not running! Restarting...")
        restart_bot()
        save_state({'consecutive_failures': 0, 'last_alert': datetime.now(timezone.utc).isoformat(), 'last_restart': datetime.now(timezone.utc).isoformat()})
        return
    
    # Check connection health
    health = check_connection_health()
    state = load_state()
    
    # If healthy, reset counter
    if health['healthy']:
        if state['consecutive_failures'] > 0:
            send_message(f"✅ XAU Bot recovered at {now}\nConnection stable now.")
        save_state({'consecutive_failures': 0, 'last_alert': None, 'last_restart': state.get('last_restart')})
        return
    
    # Increment failure counter
    state['consecutive_failures'] += 1
    
    # Send alert if threshold reached
    if state['consecutive_failures'] >= 2 and should_alert(state):
        msg = f"⚠️ XAU Bot UNSTABLE at {now}\n"
        msg += f"Disconnects: {health['disconnects']}\n"
        msg += f"Mins since activity: {health['mins_since_activity']:.1f}\n"
        msg += f"Consecutive failures: {state['consecutive_failures']}"
        
        if state['consecutive_failures'] >= RESTART_THRESHOLD:
            msg += f"\n\n🔄 AUTO-RESTARTING..."
            restart_bot()
            state['last_restart'] = datetime.now(timezone.utc).isoformat()
        
        send_message(msg)
        state['last_alert'] = datetime.now(timezone.utc).isoformat()
    
    save_state(state)

if __name__ == "__main__":
    main()
