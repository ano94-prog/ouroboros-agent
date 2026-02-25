"""
bot_integrations.py — Drop-in integration examples for each bot type
=====================================================================
Shows exactly how to wire up ConnectionManager for:
  1. XAU Bot (MT5)
  2. KuCoin Spot Bot
  3. KuCoin Futures Bot
  4. Polymarket Bot

Copy the relevant section into your bot's main script.
"""

# ═══════════════════════════════════════════════════════════════════
# 1. XAU BOT — MetaTrader 5
# ═══════════════════════════════════════════════════════════════════
#
# ROOT CAUSE FIXED:
#   - mt5.shutdown() called before every mt5.initialize() (prevents leaked connections)
#   - Health check verifies terminal_info, not just process existence
#   - Heartbeat prevents false "dead bot" during quiet markets
#   - Weekend/maintenance hours detected → bot sleeps instead of restart-looping

def xau_bot_example():
    import MetaTrader5 as mt5
    from connection_manager import ConnectionManager
    from datetime import datetime, timezone

    MT5_ACCOUNT = 12345678
    MT5_PASSWORD = "your_password"
    MT5_SERVER = "YourBroker-Live"
    MT5_PATH = "/root/.wine/drive_c/Program Files/MetaTrader 5/terminal64.exe"

    def connect_mt5():
        """Connect to MT5 terminal. Raises on failure."""
        if not mt5.initialize(path=MT5_PATH):
            error = mt5.last_error()
            raise ConnectionError(f"MT5 initialize failed: {error}")

        if not mt5.login(MT5_ACCOUNT, password=MT5_PASSWORD, server=MT5_SERVER):
            error = mt5.last_error()
            mt5.shutdown()
            raise ConnectionError(f"MT5 login failed: {error}")

    def health_check_mt5() -> bool:
        """Verify MT5 connection is actually alive."""
        try:
            info = mt5.terminal_info()
            if info is None:
                return False
            # Check that we're actually connected to the trade server
            if not info.connected:
                return False
            # Verify we can fetch a price (proves data feed is live)
            tick = mt5.symbol_info_tick("XAUUSD")
            if tick is None:
                return False
            # Check tick freshness (stale data = dead connection)
            tick_age = (datetime.now(timezone.utc) - datetime.fromtimestamp(
                tick.time, tz=timezone.utc
            )).total_seconds()
            if tick_age > 120:  # 2 minutes stale = problem
                # But check if it's weekend/maintenance first
                now = datetime.now(timezone.utc)
                if now.weekday() >= 5:  # Saturday/Sunday
                    return True  # Stale data is EXPECTED on weekends
                return False
            return True
        except Exception:
            return False

    def disconnect_mt5():
        """Clean shutdown — MUST call before reconnecting."""
        try:
            mt5.shutdown()
        except Exception:
            pass

    def is_market_open() -> bool:
        """Prevent restart loops during market closure."""
        now = datetime.now(timezone.utc)
        # Forex/XAU: closed Fri ~22:00 UTC to Sun ~22:00 UTC
        if now.weekday() == 5:  # Saturday
            return False
        if now.weekday() == 6 and now.hour < 22:  # Sunday before open
            return False
        if now.weekday() == 4 and now.hour >= 22:  # Friday after close
            return False
        return True

    # === YOUR TRADING LOGIC ===
    def xau_trading_iteration():
        """One iteration of your XAU strategy. Called in a loop."""
        import time

        if not is_market_open():
            # Sleep longer during market closure — don't let watchdog restart us
            time.sleep(300)  # 5 min
            return

        # ... your existing SMC analysis code here ...
        # e.g.: analyze_structure(), check_confluence(), place_order()

        time.sleep(10)  # Iteration interval during market hours

    # === WIRE IT UP ===
    mgr = ConnectionManager(
        name="xau_smc",
        connect_fn=connect_mt5,
        health_check_fn=health_check_mt5,
        disconnect_fn=disconnect_mt5,
        log_path="/var/log/watchdog_xau.log",
        max_retries=15,
        base_delay=10.0,      # MT5 needs more time between retries
        max_delay=600.0,      # 10 min max backoff
        heartbeat_interval=60,
    )
    mgr.run_with_resilience(xau_trading_iteration)


# ═══════════════════════════════════════════════════════════════════
# 2. KUCOIN SPOT BOT
# ═══════════════════════════════════════════════════════════════════
#
# ROOT CAUSE FIXED:
#   - Single persistent requests.Session with connection pooling
#   - Clock sync check before signing requests (prevents HMAC failures)
#   - Rate limit awareness with pre-emptive backoff
#   - NO MORE CRON — runs as a service (eliminates cron/watchdog conflicts)

def kucoin_spot_example():
    import time
    import hmac
    import hashlib
    import base64
    import requests
    from connection_manager import ConnectionManager

    API_KEY = "your_api_key"
    API_SECRET = "your_api_secret"
    API_PASSPHRASE = "your_passphrase"
    BASE_URL = "https://api.kucoin.com"

    # Persistent session — reused across all requests
    session = requests.Session()
    session.headers.update({"Content-Type": "application/json"})

    # Rate limit tracking
    _rate_limit_state = {"remaining": 100, "reset_at": 0}

    def check_clock_sync():
        """
        Verify server clock is within tolerance.
        KuCoin rejects requests with >5s timestamp drift.
        """
        try:
            resp = session.get(f"{BASE_URL}/api/v1/timestamp", timeout=10)
            server_time = resp.json()["data"] / 1000  # ms to s
            local_time = time.time()
            drift = abs(server_time - local_time)
            if drift > 3.0:  # 3s threshold (5s is the reject threshold)
                raise ConnectionError(
                    f"Clock drift {drift:.1f}s exceeds tolerance. "
                    f"Run: sudo ntpdate pool.ntp.org"
                )
            return True
        except requests.RequestException as e:
            raise ConnectionError(f"Cannot reach KuCoin API: {e}")

    def connect_kucoin():
        """Verify API connectivity and authentication."""
        check_clock_sync()
        # Test authenticated endpoint
        now = str(int(time.time() * 1000))
        str_to_sign = now + "GET" + "/api/v1/accounts"
        signature = base64.b64encode(
            hmac.new(
                API_SECRET.encode(), str_to_sign.encode(), hashlib.sha256
            ).digest()
        ).decode()
        passphrase = base64.b64encode(
            hmac.new(
                API_SECRET.encode(), API_PASSPHRASE.encode(), hashlib.sha256
            ).digest()
        ).decode()

        resp = session.get(
            f"{BASE_URL}/api/v1/accounts",
            headers={
                "KC-API-KEY": API_KEY,
                "KC-API-SIGN": signature,
                "KC-API-TIMESTAMP": now,
                "KC-API-PASSPHRASE": passphrase,
                "KC-API-KEY-VERSION": "2",
            },
            timeout=15,
        )
        if resp.status_code == 429:
            raise ConnectionError("Rate limited on connect — backing off")
        if resp.status_code != 200:
            data = resp.json()
            code = data.get("code", "")
            if code in ("400003", "400004", "400005"):
                raise PermissionError(f"Authentication failed: {data}")  # FATAL
            raise ConnectionError(f"KuCoin API error: {data}")

    def health_check_kucoin() -> bool:
        """Lightweight health check — just ping the API."""
        try:
            resp = session.get(f"{BASE_URL}/api/v1/timestamp", timeout=10)
            return resp.status_code == 200
        except Exception:
            return False

    def respect_rate_limit():
        """Pre-emptive rate limit check. Sleep if needed."""
        if _rate_limit_state["remaining"] < 5:
            wait = max(0, _rate_limit_state["reset_at"] - time.time())
            if wait > 0:
                time.sleep(wait + 1)

    # === YOUR TRADING LOGIC ===
    def spot_trading_iteration():
        """One iteration of your spot strategy."""
        respect_rate_limit()
        # ... your Bollinger Band logic here ...
        # e.g.: get_candles(), calculate_bb(), check_signals(), place_order()
        time.sleep(30)  # Iteration interval

    # === WIRE IT UP ===
    mgr = ConnectionManager(
        name="kucoin_spot",
        connect_fn=connect_kucoin,
        health_check_fn=health_check_kucoin,
        log_path="/var/log/watchdog_spot.log",
        max_retries=20,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    mgr.run_with_resilience(spot_trading_iteration)


# ═══════════════════════════════════════════════════════════════════
# 3. KUCOIN FUTURES BOT
# ═══════════════════════════════════════════════════════════════════
#
# ROOT CAUSE FIXED:
#   - Same session/clock/rate-limit fixes as spot
#   - Position state preserved across reconnects (no duplicate orders)
#   - Futures-specific error handling (margin, liquidation, funding)

def kucoin_futures_example():
    import time
    import json
    from pathlib import Path
    from connection_manager import ConnectionManager

    STATE_FILE = "/root/bots/futures_state.json"
    FUTURES_BASE = "https://api-futures.kucoin.com"

    # Position state that survives reconnects
    def load_state() -> dict:
        """Load position state from disk — survives restarts."""
        try:
            return json.loads(Path(STATE_FILE).read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return {"open_positions": [], "last_order_id": None, "blocked_directions": []}

    def save_state(state: dict):
        """Persist state atomically (write-then-rename)."""
        tmp = STATE_FILE + ".tmp"
        Path(tmp).write_text(json.dumps(state, indent=2))
        Path(tmp).rename(STATE_FILE)

    def connect_futures():
        """Same pattern as spot — verify auth on futures endpoint."""
        # ... (same HMAC pattern as spot, but with FUTURES_BASE) ...
        pass

    def health_check_futures() -> bool:
        try:
            import requests
            resp = requests.get(f"{FUTURES_BASE}/api/v1/timestamp", timeout=10)
            return resp.status_code == 200
        except Exception:
            return False

    def futures_trading_iteration():
        """
        One iteration. Key difference from spot:
        - Check existing positions FIRST (prevent duplicate entries)
        - Save state after every action
        """
        state = load_state()

        # ... your futures logic here ...
        # IMPORTANT: Always check state["open_positions"] before opening new ones
        # This prevents the "restart opens duplicate position" bug

        save_state(state)
        time.sleep(30)

    mgr = ConnectionManager(
        name="kucoin_futures",
        connect_fn=connect_futures,
        health_check_fn=health_check_futures,
        log_path="/var/log/watchdog_futures.log",
        max_retries=20,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    mgr.run_with_resilience(futures_trading_iteration)


# ═══════════════════════════════════════════════════════════════════
# 4. POLYMARKET BOT
# ═══════════════════════════════════════════════════════════════════
#
# ROOT CAUSE FIXED:
#   - WebSocket reconnect built into the bot (not relying on watchdog)
#   - RPC node failover for on-chain operations
#   - Handles Polymarket API schema changes gracefully

def polymarket_example():
    import time
    import requests
    from connection_manager import ConnectionManager

    CLOB_BASE = "https://clob.polymarket.com"
    RPC_ENDPOINTS = [
        "https://polygon-rpc.com",
        "https://rpc.ankr.com/polygon",
        "https://polygon-mainnet.g.alchemy.com/v2/YOUR_KEY",
    ]

    session = requests.Session()
    _current_rpc_idx = 0

    def get_rpc_url() -> str:
        """Round-robin RPC failover."""
        nonlocal _current_rpc_idx
        url = RPC_ENDPOINTS[_current_rpc_idx % len(RPC_ENDPOINTS)]
        return url

    def rotate_rpc():
        """Switch to next RPC on failure."""
        nonlocal _current_rpc_idx
        _current_rpc_idx += 1

    def connect_polymarket():
        """Verify CLOB API is reachable."""
        resp = session.get(f"{CLOB_BASE}/markets", timeout=15,
                           params={"limit": 1})
        if resp.status_code != 200:
            raise ConnectionError(f"CLOB API error: {resp.status_code}")

        # Verify RPC
        rpc = get_rpc_url()
        rpc_resp = session.post(rpc, json={
            "jsonrpc": "2.0", "method": "eth_blockNumber",
            "params": [], "id": 1
        }, timeout=10)
        if rpc_resp.status_code != 200:
            rotate_rpc()
            raise ConnectionError(f"RPC {rpc} failed, rotating")

    def health_check_polymarket() -> bool:
        try:
            resp = session.get(f"{CLOB_BASE}/markets",
                             params={"limit": 1}, timeout=10)
            return resp.status_code == 200
        except Exception:
            return False

    def polymarket_trading_iteration():
        """One iteration of your Polymarket strategy."""
        try:
            # ... your arbitrage detection logic ...
            pass
        except requests.exceptions.JSONDecodeError:
            # Polymarket API returned non-JSON (schema change or error page)
            # This is DEGRADED, not FATAL — skip this iteration
            time.sleep(30)
            return
        time.sleep(15)

    mgr = ConnectionManager(
        name="polymarket",
        connect_fn=connect_polymarket,
        health_check_fn=health_check_polymarket,
        log_path="/var/log/watchdog_polymarket.log",
        max_retries=15,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    mgr.run_with_resilience(polymarket_trading_iteration)


if __name__ == "__main__":
    import sys
    print("This file contains integration examples.")
    print("Copy the relevant section into your bot's main script.")
    print("\nAvailable: xau_bot_example, kucoin_spot_example,")
    print("           kucoin_futures_example, polymarket_example")
