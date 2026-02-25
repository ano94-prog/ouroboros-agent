#!/usr/bin/env python3
"""
KuCoin Spot Trading Bot - Systemd Service Version
Integrated with ConnectionManager for high resilience.
"""

import sys
import os
import time
import requests
import json
import logging
from datetime import datetime, timezone

# Add root directory to path to import connection_manager
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from connection_manager import ConnectionManager
from cron_bot import TradingBot, KuCoinAPI, sanitize_for_json

# Configure root logger
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-8s | %(message)s")
logger = logging.getLogger("spot_bot")

class PersistentKuCoinAPI(KuCoinAPI):
    """
    Overrides KuCoinAPI to use a single persistent requests.Session()
    Raises ConnectionError on failure instead of silently failing,
    letting the ConnectionManager handle backoff and reconnects.
    """
    def __init__(self):
        super().__init__()
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})
        self.rate_limit = {"remaining": 100, "reset_at": 0}

    def _sync_clock(self):
        resp = self.session.get(f"{self.base_url}/api/v1/timestamp", timeout=10)
        resp.raise_for_status()
        server_time = resp.json()["data"] / 1000  # ms to s
        drift = abs(server_time - time.time())
        if drift > 3.0:
            raise ConnectionError(f"Clock drift {drift:.1f}s > 3s limit. Run ntpdate sync.")

    def get_klines(self, symbol, interval='15min', limit=50):
        # Override to use persistent session
        url = f"{self.base_url}/api/v1/market/candles?symbol={symbol}&type={interval}&limit={limit}"
        r = self.session.get(url, timeout=10)
        r.raise_for_status()
        data = r.json()['data']
        import pandas as pd
        df = pd.DataFrame(data, columns=['timestamp', 'open', 'close', 'high', 'low', 'volume', 'turnover'])
        df = df.astype({'open': float, 'close': float, 'high': float, 'low': float, 'volume': float})
        df = df.iloc[::-1]
        return df

    def get_price(self, symbol):
        url = f"{self.base_url}/api/v1/market/orderbook/level1?symbol={symbol}"
        r = self.session.get(url, timeout=10)
        r.raise_for_status()
        data = r.json()['data']
        return float(data['price']), float(data.get('bestBid', 0)), float(data.get('bestAsk', 0))

    def get_balance(self, currency='USDT'):
        now = str(int(time.time() * 1000))
        endpoint = "/api/v1/accounts"
        sig, passphrase = self._sign(now, "GET", endpoint)
        headers = {
            "KC-API-KEY": self.api_key,
            "KC-API-SIGN": sig,
            "KC-API-TIMESTAMP": now,
            "KC-API-PASSPHRASE": passphrase,
            "KC-API-KEY-VERSION": "2"
        }
        r = self.session.get(f"{self.base_url}{endpoint}", headers=headers, timeout=10)
        r.raise_for_status()
        for acc in r.json().get('data', []):
            if acc.get('currency') == currency and acc.get('type') == 'trade':
                return float(acc.get('available', 0))
        return 0.0

    def place_order(self, symbol, side, size):
        now = str(int(time.time() * 1000))
        endpoint = "/api/v1/orders"
        body = json.dumps({
            "clientOid": str(int(time.time() * 1000)),
            "side": side,
            "symbol": symbol,
            "type": "market",
            "size": str(round(size, 6))
        })
        sig, passphrase = self._sign(now, "POST", endpoint, body)
        headers = {
            "KC-API-KEY": self.api_key,
            "KC-API-SIGN": sig,
            "KC-API-TIMESTAMP": now,
            "KC-API-PASSPHRASE": passphrase,
            "KC-API-KEY-VERSION": "2"
        }
        r = self.session.post(f"{self.base_url}{endpoint}", headers=headers, data=body, timeout=10)
        r.raise_for_status()
        return r.json()


class ResilientTradingBot(TradingBot):
    def __init__(self):
        super().__init__()
        self.api = PersistentKuCoinAPI()

    def run(self):
        # Override to just run one loop iteration safely
        super().run()


bot = ResilientTradingBot()

def connect_kucoin():
    """Verify API connectivity, auth, and clock sync."""
    bot.api._sync_clock()
    # Test authenticated endpoint
    balance = bot.api.get_balance()
    logger.info(f"Connected to KuCoin. Balance: {balance} USDT")

def health_check_kucoin() -> bool:
    """Lightweight health check via timestamp ping."""
    try:
        resp = bot.api.session.get(f"{bot.api.base_url}/api/v1/timestamp", timeout=10)
        return resp.status_code == 200
    except Exception:
        return False

def spot_trading_iteration():
    """One iteration of the spot trading loop."""
    bot.run()
    # Check rate limit quota state here optionally
    time.sleep(30)

if __name__ == "__main__":
    mgr = ConnectionManager(
        name="kucoin_spot",
        connect_fn=connect_kucoin,
        health_check_fn=health_check_kucoin,
        log_path="logs/watchdog_spot.log",
        max_retries=20,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    # Run the resilient loop
    mgr.run_with_resilience(spot_trading_iteration)
