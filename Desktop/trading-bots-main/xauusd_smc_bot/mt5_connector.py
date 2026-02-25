"""
MetaApi Cloud Connector (Linux-compatible replacement for MT5 Python package)
Connects to your Pepperstone MT5 via MetaApi's cloud infrastructure.

Enhanced with:
- Auto-reconnection with exponential backoff
- Connection health checks / heartbeat
- Position modification (trailing stop / breakeven)
- Deal history retrieval (trade outcome tracking)
"""

import asyncio
import pandas as pd
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple, List
import logging

from metaapi_cloud_sdk import MetaApi

from config import (
    METAAPI_TOKEN, METAAPI_ACCOUNT_ID, SYMBOL, MAGIC_NUMBER, PIP_SIZE,
    RECONNECT_MAX_RETRIES, RECONNECT_BASE_DELAY, HEARTBEAT_INTERVAL,
)

logger = logging.getLogger("xauusd_bot")

# Global references
_api: Optional[MetaApi] = None
_account = None
_connection = None
_last_heartbeat: datetime = datetime.min.replace(tzinfo=timezone.utc)


# ============================================================
# CONNECTION
# ============================================================
async def connect_mt5() -> bool:
    """Connect to MT5 via MetaApi cloud."""
    global _api, _account, _connection, _last_heartbeat

    try:
        _api = MetaApi(token=METAAPI_TOKEN)
        _account = await _api.metatrader_account_api.get_account(METAAPI_ACCOUNT_ID)

        # Wait for account to deploy and connect
        initial_state = _account.state
        deployed_states = ['DEPLOYING', 'DEPLOYED']

        if initial_state not in deployed_states:
            logger.info("Deploying MetaApi account...")
            await _account.deploy()

        logger.info("Waiting for API server to connect to MT5...")
        await _account.wait_connected()

        # Create RPC connection for trading
        _connection = _account.get_rpc_connection()
        await _connection.connect()
        await _connection.wait_synchronized()

        info = await _connection.get_account_information()
        logger.info(f"MT5 connected via MetaApi. Account: {info.get('login', 'N/A')}, "
                     f"Balance: ${info.get('balance', 0):.2f}")

        _last_heartbeat = datetime.now(timezone.utc)
        return True

    except Exception as e:
        logger.error(f"MetaApi connection failed: {e}")
        return False


async def reconnect_mt5() -> bool:
    """Attempt to reconnect with exponential backoff."""
    global _connection, _account

    for attempt in range(1, RECONNECT_MAX_RETRIES + 1):
        delay = RECONNECT_BASE_DELAY * (2 ** (attempt - 1))
        logger.warning(f"Reconnection attempt {attempt}/{RECONNECT_MAX_RETRIES} "
                       f"(waiting {delay}s)...")
        await asyncio.sleep(delay)

        try:
            # Try to close existing connection gracefully
            if _connection:
                try:
                    await _connection.close()
                except Exception:
                    pass

            # Re-establish connection
            if await connect_mt5():
                logger.info(f"Reconnected successfully on attempt {attempt}")
                return True

        except Exception as e:
            logger.error(f"Reconnection attempt {attempt} failed: {e}")

    logger.critical(f"All {RECONNECT_MAX_RETRIES} reconnection attempts failed")
    return False


async def check_connection_health() -> bool:
    """
    Heartbeat check — verify connection is alive.
    Returns True if healthy, False if needs reconnection.
    """
    global _last_heartbeat

    try:
        # Quick ping: fetch account info
        info = await _connection.get_account_information()
        if info and info.get('login'):
            _last_heartbeat = datetime.now(timezone.utc)
            return True
        return False
    except Exception as e:
        logger.warning(f"Health check failed: {e}")
        return False


async def ensure_connected() -> bool:
    """
    Ensure we have a healthy connection.
    Auto-reconnects if the heartbeat interval has passed or connection is dead.
    """
    global _last_heartbeat

    now = datetime.now(timezone.utc)
    seconds_since_heartbeat = (now - _last_heartbeat).total_seconds()

    # Only check if heartbeat interval has passed
    if seconds_since_heartbeat < HEARTBEAT_INTERVAL:
        return True

    logger.info("Running connection heartbeat check...")
    if await check_connection_health():
        return True

    logger.warning("Connection unhealthy — attempting reconnection...")
    return await reconnect_mt5()


async def disconnect_mt5():
    """Disconnect from MetaApi."""
    global _connection, _account
    try:
        if _connection:
            await _connection.close()
        # Optionally undeploy to save costs on MetaApi
        # if _account:
        #     await _account.undeploy()
        logger.info("MetaApi disconnected")
    except Exception as e:
        logger.error(f"Disconnect error: {e}")


async def get_account_info() -> dict:
    """Get current account information."""
    try:
        info = await _connection.get_account_information()
        return {
            "login": info.get('login', 0),
            "balance": info.get('balance', 0),
            "equity": info.get('equity', 0),
            "margin": info.get('margin', 0),
            "free_margin": info.get('freeMargin', 0),
            "leverage": info.get('leverage', 0),
            "profit": info.get('profit', 0),
            "currency": info.get('currency', 'USD'),
        }
    except Exception as e:
        logger.error(f"Account info error: {e}")
        return {}


# ============================================================
# MARKET DATA
# ============================================================
async def get_candles(symbol: str, timeframe: str, count: int = 100) -> Optional[pd.DataFrame]:
    """Fetch OHLCV candles via MetaApi - uses limit to get most recent candles."""
    global _account
    try:
        if _account is None:
            logger.error("Account not connected")
            return None
        
        # Use limit parameter to get most recent N candles (not start_time!)
        candles = await _account.get_historical_candles(symbol, timeframe, limit=count)
        
        if not candles or len(candles) == 0:
            logger.error(f"No candles for {symbol} {timeframe}")
            return None
        
        rows = []
        for c in candles:
            t = c.get('time')
            if isinstance(t, str):
                t = pd.Timestamp(t).tz_localize('UTC') if pd.Timestamp(t).tzinfo is None else pd.Timestamp(t)
            elif isinstance(t, datetime):
                if t.tzinfo is None:
                    t = t.replace(tzinfo=timezone.utc)
            rows.append({
                'time': t,
                'open': c['open'],
                'high': c['high'],
                'low': c['low'],
                'close': c['close'],
                'volume': c.get('tickVolume', c.get('volume', 0)),
            })
        df = pd.DataFrame(rows)
        df['time'] = pd.to_datetime(df['time'], utc=True)
        df = df.sort_values('time').reset_index(drop=True)
        
        if len(df) > 0:
            logger.info(f"Fetched {len(df)} candles for {symbol} {timeframe} ({df['time'].iloc[0]} to {df['time'].iloc[-1]})")
        return df
    except Exception as e:
        logger.error(f"Candle fetch error ({symbol} {timeframe}): {e}", exc_info=True)
        return None

def _timeframe_to_delta(timeframe: str, count: int) -> timedelta:
    multipliers = {
        "1m": 1, "5m": 5, "15m": 15, "30m": 30,
        "1h": 60, "4h": 240, "1d": 1440, "1w": 10080,
    }
    minutes = multipliers.get(timeframe, 15) * count
    return timedelta(minutes=int(minutes * 1.5))


async def get_current_price(symbol: str) -> Optional[Tuple[float, float]]:
    """Get current bid/ask. Returns (bid, ask)."""
    try:
        tick = await _connection.get_symbol_price(symbol)
        return tick['bid'], tick['ask']
    except Exception as e:
        logger.error(f"Price fetch error: {e}")
        return None


async def get_spread_pips(symbol: str) -> float:
    """Get current spread in pips."""
    prices = await get_current_price(symbol)
    if prices is None:
        return 999
    bid, ask = prices
    return round((ask - bid) / PIP_SIZE, 1)


# ============================================================
# SESSION DETECTION
# ============================================================
def get_current_session() -> str:
    """Determine current trading session based on UTC time.
    ASIA removed - spreads too wide.
    Tradeable: LONDON (08-13 UTC), NEW_YORK (13-21 UTC)"""
    now = datetime.now(timezone.utc)
    hour = now.hour
    # ASIA removed per spec Feb 23
    if 8 <= hour < 13:
        return "LONDON"
    elif 13 <= hour < 21:
        return "NEW_YORK"
    else:
        return "OFF"  # Outside tradeable hours


def get_session_start_time(session: str) -> datetime:
    today = datetime.now(timezone.utc).date()
    session_starts = {"LONDON": 8, "NEW_YORK": 13, "OFF": 21}
    hour = session_starts.get(session, 0)
    return datetime(today.year, today.month, today.day, hour, 0, 0, tzinfo=timezone.utc)


async def get_session_candles(
    symbol: str,
    timeframe: str,
    session: str
) -> Optional[pd.DataFrame]:
    """Get candles from start of current session."""
    candles = await get_candles(symbol, timeframe, count=100)
    if candles is None or len(candles) == 0:
        return None

    session_start = get_session_start_time(session)
    
    # Ensure both times are UTC for comparison
    if candles['time'].dt.tz is None:
        candles['time'] = candles['time'].dt.tz_localize('UTC')
    
    mask = candles['time'] >= session_start
    session_candles = candles[mask]

    if len(session_candles) == 0:
        logger.warning(f"No candles found for session {session} (start: {session_start})")
        return None
    
    logger.info(f"Session candles for {session}: {len(session_candles)} (from {session_start})")
    return session_candles.reset_index(drop=True)


# ============================================================
# ORDER EXECUTION
# ============================================================
async def place_order(
    symbol: str,
    direction: str,
    lot_size: float,
    sl_price: float,
    tp_price: float,
    comment: str = "XAUUSD_SMC"
) -> Optional[str]:
    """
    Place a market order with SL and TP via MetaApi.
    Returns order ID string or None on failure.
    """
    try:
        action_type = "ORDER_TYPE_BUY" if direction == "LONG" else "ORDER_TYPE_SELL"

        result = await _connection.create_market_buy_order(
            symbol=symbol,
            volume=lot_size,
            stop_loss=sl_price,
            take_profit=tp_price,
            options={
                'comment': comment,
                'magic': MAGIC_NUMBER,
            }
        ) if direction == "LONG" else await _connection.create_market_sell_order(
            symbol=symbol,
            volume=lot_size,
            stop_loss=sl_price,
            take_profit=tp_price,
            options={
                'comment': comment,
                'magic': MAGIC_NUMBER,
            }
        )

        if result and result.get('stringCode') == 'TRADE_RETCODE_DONE':
            order_id = result.get('orderId', 'unknown')
            logger.info(f"Order placed. ID: {order_id}, Comment: {result.get('comment', '')}")
            return str(order_id)
        else:
            logger.error(f"Order failed: {result}")
            return None

    except Exception as e:
        logger.error(f"Order execution error: {e}")
        return None


async def get_open_positions(symbol: str = None) -> List[dict]:
    """Get all open positions."""
    try:
        positions = await _connection.get_positions()
        if not positions:
            return []

        result = []
        for p in positions:
            if symbol and p.get('symbol') != symbol:
                continue
            if p.get('magic') != MAGIC_NUMBER and MAGIC_NUMBER != 0:
                continue
            result.append({
                "ticket": p.get('id', ''),
                "symbol": p.get('symbol', ''),
                "type": "LONG" if p.get('type') == 'POSITION_TYPE_BUY' else "SHORT",
                "volume": p.get('volume', 0),
                "open_price": p.get('openPrice', 0),
                "current_price": p.get('currentPrice', 0),
                "sl": p.get('stopLoss', 0),
                "tp": p.get('takeProfit', 0),
                "profit": p.get('profit', 0),
                "magic": p.get('magic', 0),
                "comment": p.get('comment', ''),
            })
        return result

    except Exception as e:
        logger.error(f"Get positions error: {e}")
        return []


async def modify_position(
    ticket: str,
    sl_price: float = None,
    tp_price: float = None,
) -> bool:
    """Modify SL/TP on an existing position (for trailing stop / breakeven)."""
    try:
        kwargs = {}
        if sl_price is not None:
            kwargs['stop_loss'] = sl_price
        if tp_price is not None:
            kwargs['take_profit'] = tp_price

        if not kwargs:
            return True  # Nothing to modify

        result = await _connection.modify_position(ticket, **kwargs)

        if result and result.get('stringCode') == 'TRADE_RETCODE_DONE':
            logger.info(f"Position {ticket} modified: SL={sl_price}, TP={tp_price}")
            return True
        else:
            logger.error(f"Modify position failed: {result}")
            return False

    except Exception as e:
        logger.error(f"Modify position error: {e}")
        return False


async def close_position(ticket: str) -> bool:
    """Close a specific position by ID."""
    try:
        result = await _connection.close_position(ticket)
        if result and result.get('stringCode') == 'TRADE_RETCODE_DONE':
            logger.info(f"Position {ticket} closed")
            return True
        logger.error(f"Close position failed: {result}")
        return False
    except Exception as e:
        logger.error(f"Close position error: {e}")
        return False


async def close_all_positions(symbol: str = SYMBOL) -> int:
    """Close all open positions for symbol."""
    positions = await get_open_positions(symbol)
    closed = 0
    for pos in positions:
        if await close_position(pos['ticket']):
            closed += 1
    return closed


async def get_deal_history(days_back: int = 7) -> List[dict]:
    """
    Fetch closed deal history from MetaApi.
    Used to detect trade outcomes (TP hit, SL hit, manual close).
    """
    try:
        start_time = datetime.now(timezone.utc) - timedelta(days=days_back)
        end_time = datetime.now(timezone.utc)

        deals = await _connection.get_deals_by_time_range(
            start_time=start_time,
            end_time=end_time
        )

        if not deals:
            return []

        result = []
        for d in deals:
            if d.get('magic') != MAGIC_NUMBER and MAGIC_NUMBER != 0:
                continue
            if d.get('symbol') and d.get('symbol') != SYMBOL:
                continue
            result.append({
                "deal_id": d.get('id', ''),
                "order_id": d.get('orderId', ''),
                "position_id": d.get('positionId', ''),
                "symbol": d.get('symbol', ''),
                "type": d.get('type', ''),
                "entry_type": d.get('entryType', ''),
                "volume": d.get('volume', 0),
                "price": d.get('price', 0),
                "profit": d.get('profit', 0),
                "commission": d.get('commission', 0),
                "swap": d.get('swap', 0),
                "time": d.get('time', ''),
                "comment": d.get('comment', ''),
                "magic": d.get('magic', 0),
            })
        return result

    except Exception as e:
        logger.error(f"Deal history error: {e}")
        return []
