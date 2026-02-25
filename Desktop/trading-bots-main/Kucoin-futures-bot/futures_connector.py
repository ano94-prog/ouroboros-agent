"""
KuCoin Futures API Connector
Handles: authentication, market data, order placement, position management
"""
import time
import hmac
import hashlib
import base64
import json
import requests
import logging
from config import API_KEY, API_SECRET, API_PASSPHRASE, SYMBOL, LEVERAGE, MULTIPLIER

logger = logging.getLogger("futures_bot")

BASE_URL = "https://api-futures.kucoin.com"


def _sign_request(method: str, endpoint: str, body: str = "") -> dict:
    """Generate KuCoin Futures API signature headers."""
    timestamp = str(int(time.time() * 1000))
    str_to_sign = timestamp + method.upper() + endpoint + body
    signature = base64.b64encode(
        hmac.new(
            API_SECRET.encode("utf-8"),
            str_to_sign.encode("utf-8"),
            hashlib.sha256
        ).digest()
    ).decode("utf-8")
    passphrase = base64.b64encode(
        hmac.new(
            API_SECRET.encode("utf-8"),
            API_PASSPHRASE.encode("utf-8"),
            hashlib.sha256
        ).digest()
    ).decode("utf-8")
    return {
        "KC-API-KEY": API_KEY,
        "KC-API-SIGN": signature,
        "KC-API-TIMESTAMP": timestamp,
        "KC-API-PASSPHRASE": passphrase,
        "KC-API-KEY-VERSION": "2",
        "Content-Type": "application/json",
    }


def _request(method: str, endpoint: str, data: dict = None) -> dict:
    """Make authenticated API request."""
    body = json.dumps(data) if data else ""
    headers = _sign_request(method, endpoint, body)
    url = BASE_URL + endpoint
    try:
        if method == "GET":
            resp = requests.get(url, headers=headers, timeout=10)
        elif method == "POST":
            resp = requests.post(url, headers=headers, data=body, timeout=10)
        elif method == "DELETE":
            resp = requests.delete(url, headers=headers, timeout=10)
        else:
            return {"code": "error", "msg": f"Unknown method {method}"}

        result = resp.json()
        if result.get("code") != "200000":
            logger.error(f"API Error: {result}")
        return result
    except Exception as e:
        logger.error(f"Request failed: {method} {endpoint} -> {e}")
        return {"code": "error", "msg": str(e)}


# ============================================================
# ACCOUNT
# ============================================================
def get_account_balance() -> float:
    """Get available USDT balance in futures account."""
    try:
        result = _request("GET", "/api/v1/account-overview?currency=USDT")
        if result.get("code") == "200000":
            data = result["data"]
            return float(data.get("availableBalance", 0))
        return 0.0
    except Exception as e:
        logger.error(f"Balance fetch error: {e}")
        return 0.0


def get_account_equity() -> float:
    """Get total equity (balance + unrealized PnL)."""
    try:
        result = _request("GET", "/api/v1/account-overview?currency=USDT")
        if result.get("code") == "200000":
            data = result["data"]
            return float(data.get("accountEquity", 0))
        return 0.0
    except Exception as e:
        logger.error(f"Equity fetch error: {e}")
        return 0.0


# ============================================================
# MARKET DATA
# ============================================================
def get_ticker() -> dict:
    """Get current ticker data (price, bid, ask)."""
    try:
        result = _request("GET", f"/api/v1/ticker?symbol={SYMBOL}")
        if result.get("code") == "200000":
            return result["data"]
        return {}
    except Exception as e:
        logger.error(f"Ticker error: {e}")
        return {}


def get_klines(timeframe: str = "15min", count: int = 100) -> list:
    """
    Fetch OHLCV candles.
    timeframe: 1min, 5min, 15min, 30min, 1hour, 4hour, 1day
    """
    try:
        # KuCoin expects start time in ms
        now_ms = int(time.time() * 1000)
        tf_minutes = {
            "1min": 1, "5min": 5, "15min": 15, "30min": 30,
            "1hour": 60, "4hour": 240, "1day": 1440
        }
        minutes = tf_minutes.get(timeframe, 15)
        start_ms = now_ms - (count * minutes * 60 * 1000)

        endpoint = f"/api/v1/kline/query?symbol={SYMBOL}&granularity={minutes}&from={start_ms}&to={now_ms}"
        result = _request("GET", endpoint)
        if result.get("code") == "200000":
            return result.get("data", [])
        return []
    except Exception as e:
        logger.error(f"Klines error: {e}")
        return []


def get_mark_price() -> float:
    """Get current mark price."""
    try:
        ticker = get_ticker()
        return float(ticker.get("price", 0))
    except:
        return 0.0


# ============================================================
# POSITION MANAGEMENT
# ============================================================
def get_position() -> dict:
    """Get current position for SYMBOL."""
    try:
        # FIX: Use /api/v1/positions (plural) for Hedge Mode compatibility
        result = _request("GET", "/api/v1/positions")
        if result.get("code") == "200000":
            positions = result.get("data", [])
            for pos in positions:
                if pos.get("symbol") == SYMBOL and int(pos.get("currentQty", 0)) != 0:
                    return pos
        return {}
    except Exception as e:
        logger.error(f"Position fetch error: {e}")
        return {}


def get_all_positions() -> list:
    """Get all open positions."""
    try:
        result = _request("GET", "/api/v1/positions")
        if result.get("code") == "200000":
            return [p for p in result.get("data", []) if int(p.get("currentQty", 0)) != 0]
        return []
    except Exception as e:
        logger.error(f"Positions fetch error: {e}")
        return []


# ============================================================
# ORDER EXECUTION
# ============================================================
def set_leverage(leverage: int = LEVERAGE) -> bool:
    """Set leverage for the symbol."""
    try:
        # Check if auto deposit margin is enabled
        result = _request("POST", "/api/v1/position/margin/auto-deposit-status", {
            "symbol": SYMBOL,
            "status": True
        })
        # Set leverage
        result = _request("POST", f"/api/v2/changeCrossUserLeverage", {
            "symbol": SYMBOL,
            "leverage": str(leverage)
        })
        if result.get("code") == "200000":
            logger.info(f"Leverage set to {leverage}x for {SYMBOL}")
            return True
        logger.error(f"Leverage set failed: {result}")
        return False
    except Exception as e:
        logger.error(f"Leverage error: {e}")
        return False


def place_market_order(side: str, size: int, stop_loss: float = None,
                       take_profit: float = None, client_oid: str = None) -> dict:
    """
    Place a market order.
    side: 'buy' (long) or 'sell' (short)
    size: number of contracts
    """
    try:
        if not client_oid:
            client_oid = f"futures_{int(time.time() * 1000)}"

        # Determine position side for Hedge Mode
        pos_side = "LONG" if side == "buy" else "SHORT"
        
        order_data = {
            "clientOid": client_oid,
            "symbol": SYMBOL,
            "side": side,
            "type": "market",
            "size": size,
            "leverage": str(LEVERAGE),
            "marginMode": "CROSS",  # Match account margin mode
            "positionSide": pos_side,  # Required for Hedge Mode accounts
        }

        if stop_loss:
            order_data["stop"] = "down" if side == "buy" else "up"
            order_data["stopPriceType"] = "TP"
            order_data["stopPrice"] = str(stop_loss)

        result = _request("POST", "/api/v1/orders", order_data)
        if result.get("code") == "200000":
            order_id = result["data"]["orderId"]
            logger.info(f"Order placed: {side.upper()} {size} contracts | ID: {order_id}")
            return {"success": True, "order_id": order_id}
        else:
            logger.error(f"Order failed: {result}")
            return {"success": False, "error": result}
    except Exception as e:
        logger.error(f"Order error: {e}")
        return {"success": False, "error": str(e)}


def place_stop_order(side: str, size: int, stop_price: float,
                     stop_type: str = "down") -> dict:
    """
    Place a stop-market order (for SL/TP).
    side: 'buy' or 'sell'
    stop_type: 'down' (triggers when price falls) or 'up' (triggers when price rises)
    """
    try:
        client_oid = f"stop_{int(time.time() * 1000)}"
        order_data = {
            "clientOid": client_oid,
            "symbol": SYMBOL,
            "side": side,
            "type": "market",
            "size": size,
            "stop": stop_type,
            "stopPriceType": "TP",
            "stopPrice": str(stop_price),
        }
        result = _request("POST", "/api/v1/orders", order_data)
        if result.get("code") == "200000":
            order_id = result["data"]["orderId"]
            logger.info(f"Stop order: {side.upper()} {size} @ {stop_price} | ID: {order_id}")
            return {"success": True, "order_id": order_id}
        else:
            logger.error(f"Stop order failed: {result}")
            return {"success": False, "error": result}
    except Exception as e:
        logger.error(f"Stop order error: {e}")
        return {"success": False, "error": str(e)}


def close_position(size: int = None) -> dict:
    """Close current position (full or partial)."""
    try:
        pos = get_position()
        if not pos:
            return {"success": False, "error": "No position"}

        qty = int(pos["currentQty"])
        if qty == 0:
            return {"success": False, "error": "No position"}

        close_side = "sell" if qty > 0 else "buy"
        close_size = size if size else abs(qty)
        pos_side = "LONG" if qty > 0 else "SHORT"

        order_data = {
            "clientOid": f"close_{int(time.time() * 1000)}",
            "symbol": SYMBOL,
            "side": close_side,
            "type": "market",
            "size": close_size,
            "closeOrder": True,
            "positionSide": pos_side,  # Required for Hedge Mode
            "marginMode": "CROSS",  # Required for Hedge Mode
        }

        result = _request("POST", "/api/v1/orders", order_data)
        if result.get("code") == "200000":
            logger.info(f"Position closed: {close_side.upper()} {close_size} contracts")
            return {"success": True, "order_id": result["data"]["orderId"]}
        else:
            logger.error(f"Close failed: {result}")
            return {"success": False, "error": result}
    except Exception as e:
        logger.error(f"Close error: {e}")
        return {"success": False, "error": str(e)}


def cancel_all_stop_orders() -> bool:
    """Cancel all stop orders for symbol."""
    try:
        result = _request("DELETE", f"/api/v1/stopOrders?symbol={SYMBOL}")
        if result.get("code") == "200000":
            logger.info("All stop orders cancelled")
            return True
        return False
    except Exception as e:
        logger.error(f"Cancel stops error: {e}")
        return False


# ============================================================
# UTILITY
# ============================================================
def calculate_contracts(usdt_amount: float, price: float) -> int:
    """
    Calculate number of contracts for given USDT amount.
    Each contract = MULTIPLIER BTC (0.001 BTC)
    With leverage, margin = usdt_amount
    Position value = usdt_amount * leverage
    """
    if price <= 0:
        return 0
    # Each contract = 0.001 BTC = 0.001 * price USDT
    contract_value = MULTIPLIER * price
    # With leverage
    position_value = usdt_amount * LEVERAGE
    contracts = int(position_value / contract_value)
    return max(contracts, 0)


def init_leverage():
    """Initialize leverage on startup."""
    set_leverage(LEVERAGE)
    logger.info(f"Initialized {SYMBOL} with {LEVERAGE}x leverage")
