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

import resilient_bot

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
    # Header Panel
    header_text = Text(justify="center")
    header_text.append("🚀 POLYMARKET BOT 🚀\n", style="bold magenta")
    header_text.append("Market Arbitrage & Directional Trading Active | RPC Failover Enabled")
    
    header_panel = Panel(header_text, style="cyan")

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
            
    log_panel = Panel(log_text, title="[blue]Live Operations Logs", border_style="blue", padding=(0, 1))

    return Group(header_panel, log_panel)

def run_bot_in_background():
    from connection_manager import AsyncConnectionManager
    mgr = AsyncConnectionManager(
        name="polymarket",
        connect_fn=resilient_bot.connect_polymarket,
        health_check_fn=resilient_bot.health_check_polymarket,
        log_path="logs/watchdog_polymarket.log",
        max_retries=15,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    asyncio.run(mgr.run_with_resilience(resilient_bot.polymarket_trading_iteration))

if __name__ == "__main__":
    os.system("title Polymarket Trading Bot")
    
    # Intercept logs
    root_logger = logging.getLogger()
    log_handler = DashboardLogHandler(maxlen=40)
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
