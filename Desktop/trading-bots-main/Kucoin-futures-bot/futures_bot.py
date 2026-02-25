#!/usr/bin/env python3
"""
KuCoin Futures Trading Bot - Systemd Service Version
Integrated with ConnectionManager for high resilience.
"""

import sys
import os
import time
import requests
import json
import logging

# Add root directory to path to import connection_manager
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from connection_manager import ConnectionManager

import futures_connector
from cron_futures import run_cycle, acquire_lock

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-8s | %(message)s")
logger = logging.getLogger("futures_bot")

# Create persistent session
session = requests.Session()
session.headers.update({"Content-Type": "application/json"})

def _patched_request(method: str, endpoint: str, data: dict = None) -> dict:
    body = json.dumps(data) if data else ""
    headers = futures_connector._sign_request(method, endpoint, body)
    url = futures_connector.BASE_URL + endpoint
    
    if method == "GET":
        resp = session.get(url, headers=headers, timeout=10)
    elif method == "POST":
        resp = session.post(url, headers=headers, data=body, timeout=10)
    elif method == "DELETE":
        resp = session.delete(url, headers=headers, timeout=10)
    else:
        return {"code": "error", "msg": f"Unknown method {method}"}
    
    resp.raise_for_status()
    result = resp.json()
    if result.get("code") != "200000":
        logger.error(f"API Error: {result}")
    return result

# Monkey patch futures_connector to use persistent session
futures_connector._request = _patched_request

def check_clock_sync():
    resp = session.get(f"{futures_connector.BASE_URL}/api/v1/timestamp", timeout=10)
    resp.raise_for_status()
    server_time = resp.json()["data"] / 1000  # ms to s
    drift = abs(server_time - time.time())
    if drift > 3.0:
        raise ConnectionError(f"Clock drift {drift:.1f}s > 3s limit. Run ntpdate sync.")

def connect_futures():
    """Verify API connectivity, auth, and clock sync."""
    check_clock_sync()
    balance = futures_connector.get_account_balance()
    logger.info(f"Connected to KuCoin Futures. Balance: {balance} USDT")

def health_check_futures() -> bool:
    """Lightweight health check via timestamp ping."""
    try:
        resp = session.get(f"{futures_connector.BASE_URL}/api/v1/timestamp", timeout=10)
        return resp.status_code == 200
    except Exception:
        return False

def futures_trading_iteration():
    """One iteration of the futures trading loop."""
    # Ensure no multiple instances run the logic
    # Actually since it's a daemon now, we don't strictly need a PID lock but it avoids overlap
    run_cycle()
    time.sleep(30)

if __name__ == "__main__":
    mgr = ConnectionManager(
        name="kucoin_futures",
        connect_fn=connect_futures,
        health_check_fn=health_check_futures,
        log_path="logs/watchdog_futures.log",
        max_retries=20,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    # Run the resilient loop
    mgr.run_with_resilience(futures_trading_iteration)
