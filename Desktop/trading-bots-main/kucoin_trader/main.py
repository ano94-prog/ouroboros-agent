import os
import sys
import time
import json
import threading
import logging
from collections import deque
from datetime import datetime

from rich.live import Live
from rich.layout import Layout
from rich.panel import Panel
from rich.text import Text
from rich.table import Table
from rich.console import Group

# Add root folder to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from connection_manager import ConnectionManager
import spot_bot

class DashboardLogHandler(logging.Handler):
    def __init__(self, maxlen=20):
        super().__init__()
        self.logs = deque(maxlen=maxlen)
        self.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-6s | %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.logs.append(self.format(record))
        except Exception:
            pass

def generate_dashboard(log_handler):
    # Load state
    state_file = "state/bot_state.json"
    pos_file = "state/position.json"
    daily_file = "state/daily_stats.json"
    
    state = {}
    if os.path.exists(state_file):
        try:
            with open(state_file, "r") as f:
                state = json.load(f)
        except Exception:
            pass
            
    pos = {}
    if os.path.exists(pos_file):
        try:
            with open(pos_file, "r") as f:
                pos = json.load(f)
        except Exception:
            pass
            
    daily = {}
    if os.path.exists(daily_file):
        try:
            with open(daily_file, "r") as f:
                daily = json.load(f)
        except Exception:
            pass

    # Header Panel
    header_text = Text(justify="center")
    header_text.append("🚀 KUCOIN SPOT BOT 🚀\n", style="bold green")
    
    in_sq = state.get('in_squeeze', False)
    mode = "SQUEEZE" if in_sq else "RANGE/TREND"
    
    header_text.append(f"Mode: {mode} | ")
    header_text.append(f"Trades Today: {daily.get('trades', 0)} | ")
    header_text.append(f"Daily PnL: ${daily.get('pnl', 0.0):.2f}", style="green" if daily.get('pnl', 0) >= 0 else "red")
    
    header_panel = Panel(header_text, style="cyan")

    # Position Table
    pos_table = Table(expand=True, show_edge=False)
    pos_table.add_column("Type", style="bold")
    pos_table.add_column("Entry Price", justify="right")
    pos_table.add_column("Highest Price", justify="right")
    pos_table.add_column("Stop / BE")
    
    if pos:
        sig_type = pos.get('signal_type', pos.get('type', 'LONG'))
        pos_table.add_row(
            Text(sig_type, style="green"),
            f"${pos.get('entry_price', 0):,.2f}",
            f"${pos.get('highest_price', pos.get('entry_price', 0)):,.2f}",
            "Breakeven" if pos.get('breakeven_triggered') else "Normal"
        )
    else:
        pos_table.add_row("NONE", "-", "-", "-")
        
    pos_panel = Panel(pos_table, title="[yellow]Current Position", border_style="yellow")

    # Logs Panel
    log_text = Text()
    for log in log_handler.logs:
        if "ERROR" in log or "CRITICAL" in log:
            log_text.append(log + "\n", style="red")
        elif "WARNING" in log:
            log_text.append(log + "\n", style="yellow")
        elif "EXECUT" in log or "TRADE" in log:
            log_text.append(log + "\n", style="bold green")
        else:
            log_text.append(log + "\n", style="white")
            
    log_panel = Panel(log_text, title="[blue]Live Logs", border_style="blue", padding=(0, 1))

    return Group(header_panel, pos_panel, log_panel)

def run_bot_in_background():
    # Setup manager
    mgr = ConnectionManager(
        name="kucoin_spot",
        connect_fn=spot_bot.connect_kucoin,
        health_check_fn=spot_bot.health_check_kucoin,
        log_path="logs/watchdog_spot_win.log",
        max_retries=20,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    # Block in thread
    mgr.run_with_resilience(spot_bot.spot_trading_iteration)

if __name__ == "__main__":
    os.system("title KuCoin Spot Bot")
    
    # Intercept logs
    root_logger = logging.getLogger()
    log_handler = DashboardLogHandler(maxlen=30)
    root_logger.addHandler(log_handler)
    
    # Start bot thread
    bot_thread = threading.Thread(target=run_bot_in_background, daemon=True)
    bot_thread.start()

    # Run dashboard
    try:
        with Live(generate_dashboard(log_handler), refresh_per_second=2, screen=True) as live:
            while True:
                time.sleep(1)
                live.update(generate_dashboard(log_handler))
    except KeyboardInterrupt:
        print("\nShutting down bot. Please wait...")
        sys.exit(0)
