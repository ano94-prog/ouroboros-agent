import os
import sys
import time
import json
import threading
import logging
from collections import deque
import asyncio

from rich.live import Live
from rich.layout import Layout
from rich.panel import Panel
from rich.text import Text
from rich.table import Table
from rich.console import Group

# Add root folder to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot

class DashboardLogHandler(logging.Handler):
    def __init__(self, maxlen=30):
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
    state_file = "risk_state.json"
    pos_file = "active_trades.json"
    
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
    header_text.append("🚀 XAUUSD SMC BOT 🚀\n", style="bold yellow")
    
    header_text.append(f"Trades Today: {state.get('daily_losses', 0)} losses | ")
    header_text.append(f"Weekly PnL: ${state.get('weekly_pnl', 0.0):.2f}", style="green" if state.get('weekly_pnl', 0) >= 0 else "red")
    
    header_panel = Panel(header_text, style="cyan")

    # Position Table
    pos_table = Table(expand=True, show_edge=False)
    pos_table.add_column("Ticket", style="bold")
    pos_table.add_column("Direction")
    pos_table.add_column("Entry Price", justify="right")
    pos_table.add_column("Stop Loss", justify="right")
    pos_table.add_column("Take Profit", justify="right")
    
    if pos:
        for ticket, trade in pos.items():
            direction = trade.get('type', 'N/A')
            color = "green" if direction == "BUY" else "red"
            pos_table.add_row(
                str(ticket),
                Text(direction, style=color),
                f"${trade.get('entry_price', 0):,.2f}",
                f"${trade.get('sl', 0):,.2f}",
                f"${trade.get('tp', 0):,.2f}"
            )
    else:
        pos_table.add_row("NONE", "-", "-", "-", "-")
        
    pos_panel = Panel(pos_table, title="[yellow]Active Trades", border_style="yellow")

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
    asyncio.run(bot.run_bot())

if __name__ == "__main__":
    os.system("title XAUUSD SMC Bot")
    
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
