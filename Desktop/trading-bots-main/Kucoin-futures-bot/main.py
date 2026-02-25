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

# Import the bot script directly
import futures_bot
from connection_manager import ConnectionManager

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
    state_file = "state/futures_state.json"
    pos_file = "state/futures_positions.json"
    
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

    # Header Panel
    header_text = Text(justify="center")
    header_text.append("🚀 KUCOIN FUTURES BOT 🚀\n", style="bold green")
    header_text.append(f"Regime: {state.get('in_squeeze', False) and 'SQUEEZE' or 'NORMAL'} | ")
    header_text.append(f"Last Trade: {state.get('last_trade_time', 'N/A')}")
    
    header_panel = Panel(header_text, style="cyan")

    # Position Table
    pos_table = Table(expand=True, show_edge=False)
    pos_table.add_column("Direction", style="bold")
    pos_table.add_column("Contracts", justify="right")
    pos_table.add_column("Entry Price", justify="right")
    pos_table.add_column("Peak Price", justify="right")
    pos_table.add_column("Squeeze/Scalp")
    
    if pos:
        direction = pos.get('direction', 'N/A')
        color = "green" if direction == "LONG" else "red"
        pos_table.add_row(
            Text(direction, style=color),
            str(pos.get('contracts', 0)),
            f"${pos.get('entry_price', 0):,.2f}",
            f"${pos.get('peak_price', 0):,.2f}",
            "Yes" if pos.get('is_scalp', False) else "No"
        )
    else:
        pos_table.add_row("NONE", "-", "-", "-", "-")
        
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
        name="kucoin_futures",
        connect_fn=futures_bot.connect_futures,
        health_check_fn=futures_bot.health_check_futures,
        log_path="logs/watchdog_futures_win.log",
        max_retries=20,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    # Block in thread
    mgr.run_with_resilience(futures_bot.futures_trading_iteration)

if __name__ == "__main__":
    os.system("title KuCoin Futures Bot")
    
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
