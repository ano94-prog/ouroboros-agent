#!/usr/bin/env python3
"""
KuCoin Futures BTC Bot - Main Entry Point
Runs via cron every 60 seconds.
Strategy: Bollinger Band Mean Reversion + RSI (LONG & SHORT)
Leverage: 2x | Capital: $50 USDT
"""
import os
import sys
import json
import time
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timezone

# Add project dir to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (
    SYMBOL, LEVERAGE, LOG_DIR, LOG_FILE, TRADES_LOG,
    POSITIONS_FILE, MAX_POSITION_PCT, NORMAL_POSITION_PCT,
    MAX_POSITION_USD, HARD_SL_PCT, PARTIAL_EXIT_PCT,
    ENTRY_TIMEFRAME, TREND_TIMEFRAME,
)
from futures_connector import (
    get_account_balance, get_account_equity, get_ticker,
    get_klines, get_mark_price, get_position,
    place_market_order, close_position, calculate_contracts,
    init_leverage, cancel_all_stop_orders,
)
from strategy import generate_signal, check_exit_signal
from risk_manager import load_state, save_state, can_trade, record_trade
from notifications import (
    notify_trade_open, notify_trade_close, notify_status,
    notify_error, notify_circuit_breaker, send_telegram,
)

# ============================================================
# LOGGING SETUP
# ============================================================
os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs("state", exist_ok=True)

logger = logging.getLogger("futures_bot")
logger.setLevel(logging.INFO)

# File handler
fh = RotatingFileHandler(
    os.path.join(LOG_DIR, LOG_FILE),
    maxBytes=5 * 1024 * 1024,
    backupCount=3,
)
fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logger.addHandler(fh)

# Console handler
ch = logging.StreamHandler()
ch.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logger.addHandler(ch)

# PID lock to prevent overlapping runs
PID_FILE = os.path.join("state", "futures_bot.pid")


def acquire_lock() -> bool:
    """Prevent multiple instances from running."""
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r") as f:
                old_pid = int(f.read().strip())
            # Check if process still running
            os.kill(old_pid, 0)
            # Process exists — skip this run
            return False
        except (ProcessLookupError, ValueError):
            # Stale PID file — remove it
            os.remove(PID_FILE)

    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))
    return True


def release_lock():
    """Release PID lock."""
    try:
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
    except:
        pass


# ============================================================
# POSITION STATE
# ============================================================
def load_position_state() -> dict:
    """Load tracked position from file."""
    try:
        if os.path.exists(POSITIONS_FILE):
            with open(POSITIONS_FILE, "r") as f:
                return json.load(f)
    except:
        pass
    return {}


def save_position_state(pos: dict):
    """Save tracked position to file."""
    try:
        os.makedirs(os.path.dirname(POSITIONS_FILE), exist_ok=True)
        with open(POSITIONS_FILE, "w") as f:
            json.dump(pos, f, indent=2)
    except Exception as e:
        logger.error(f"Save position state error: {e}")


def clear_position_state():
    """Clear tracked position."""
    save_position_state({})


# ============================================================
# TRADE LOGGING
# ============================================================
def log_trade(trade_data: dict):
    """Append trade to log file."""
    try:
        filepath = os.path.join(LOG_DIR, TRADES_LOG)
        with open(filepath, "a") as f:
            f.write(json.dumps(trade_data) + "\n")
    except Exception as e:
        logger.error(f"Trade log error: {e}")


# ============================================================
# PARSE KLINES
# ============================================================
def parse_klines(raw_klines: list) -> tuple:
    """
    Parse KuCoin kline data into close prices and volumes.
    KuCoin format: [time, open, high, low, close, volume]
    """
    if not raw_klines:
        return [], []

    closes = []
    volumes = []
    for candle in raw_klines:
        try:
            closes.append(float(candle[4]))    # close price
            volumes.append(float(candle[5]))   # volume
        except (IndexError, ValueError):
            continue

    return closes, volumes


# ============================================================
# MAIN CYCLE
# ============================================================
def run_cycle():
    """Single bot cycle — called every minute."""
    now = datetime.now(timezone.utc)
    logger.info(f"=== Cycle Start: {now.strftime('%Y-%m-%d %H:%M:%S')} UTC ===")

    # ──── 1. Get account info ────
    balance = get_account_balance()
    equity = get_account_equity()
    if balance <= 0:
        logger.error("Cannot fetch balance. Skipping cycle.")
        return

    logger.info(f"Balance: ${balance:.2f} | Equity: ${equity:.2f}")

    # ──── 2. Load state ────
    state = load_state()

    # ──── 3. Check current position ────
    position = get_position()
    has_position = bool(position)
    tracked = load_position_state()

    # ──── 4. If position exists → manage it ────
    if has_position:
        qty = int(position.get("currentQty", 0))
        direction = "LONG" if qty > 0 else "SHORT"
        entry_price = float(position.get("avgEntryPrice", 0))
        mark_price = float(position.get("markPrice", 0)) or get_mark_price()
        unrealized_pnl = float(position.get("unrealisedPnl", 0))

        # Update peak price for trailing stop
        peak = float(tracked.get("peak_price", 0))
        if direction == "LONG":
            peak = max(peak, mark_price) if peak > 0 else mark_price
        elif direction == "SHORT":
            peak = min(peak, mark_price) if peak > 0 else mark_price

        tracked["peak_price"] = peak
        save_position_state(tracked)

        logger.info(
            f"Position: {direction} {abs(qty)} contracts | "
            f"Entry: ${entry_price:,.2f} | Mark: ${mark_price:,.2f} | "
            f"PnL: ${unrealized_pnl:+.2f} | Peak: ${peak:,.2f}"
        )

        # Get current candles for exit analysis
        klines_15m = get_klines(ENTRY_TIMEFRAME, 30)
        closes_15m, _ = parse_klines(klines_15m)

        if len(closes_15m) < 20:
            logger.warning("Not enough candle data for exit analysis")
            return

        # Check exit signals (with scalping mode if applicable)
        is_scalp = tracked.get("is_scalp", False)
        exit_signal = check_exit_signal(
            direction=direction,
            entry_price=entry_price,
            current_price=mark_price,
            peak_price=peak,
            close_prices_15m=closes_15m,
            is_scalp=is_scalp,
        )

        if exit_signal["exit"]:
            exit_type = exit_signal["exit_type"]
            reason = exit_signal["reason"]

            if exit_type == "PARTIAL_TP" and not tracked.get("partial_taken"):
                # Close 50% of position
                partial_size = max(1, abs(qty) // 2)
                result = close_position(size=partial_size)
                if result.get("success"):
                    tracked["partial_taken"] = True
                    save_position_state(tracked)
                    pnl_est = unrealized_pnl * (partial_size / abs(qty))
                    logger.info(f"PARTIAL EXIT: {partial_size} contracts | {reason}")
                    send_telegram(f"📊 Partial exit: {partial_size} contracts | {reason}")
            else:
                # Full exit
                result = close_position()
                if result.get("success"):
                    # Calculate approximate PnL
                    pnl = unrealized_pnl
                    duration = 0
                    if tracked.get("entry_time"):
                        entry_time = datetime.fromisoformat(tracked["entry_time"])
                        duration = int((now - entry_time).total_seconds() / 60)

                    # Record trade
                    state = record_trade(state, pnl, direction)

                    # Log trade
                    log_trade({
                        "timestamp": now.isoformat(),
                        "direction": direction,
                        "entry": entry_price,
                        "exit": mark_price,
                        "pnl": round(pnl, 4),
                        "reason": reason,
                        "duration_min": duration,
                        "contracts": abs(qty),
                    })

                    # Notify
                    notify_trade_close(direction, entry_price, mark_price, pnl, reason, duration)

                    if state.get("consecutive_losses", 0) >= 3:
                        notify_circuit_breaker()

                    clear_position_state()
                    logger.info(f"CLOSED: {direction} | PnL: ${pnl:+.2f} | {reason}")
                else:
                    logger.error(f"Failed to close position: {result}")
                    notify_error(f"Close failed: {result}")

        return  # Don't look for new entries while in position

    # ──── 5. No position → check if tracked position closed without us ────
    if tracked and tracked.get("entry_price"):
        # We had a tracked position but broker shows none — it was closed externally
        logger.warning("Tracked position no longer on broker — was closed externally")
        # Try to record approximate result
        entry_price = tracked.get("entry_price", 0)
        direction = tracked.get("direction", "UNKNOWN")
        mark = get_mark_price()
        if entry_price > 0 and mark > 0:
            if direction == "LONG":
                pnl_est = (mark - entry_price) / entry_price * balance * 0.01
            elif direction == "SHORT":
                pnl_est = (entry_price - mark) / entry_price * balance * 0.01
            else:
                pnl_est = 0
            state = record_trade(state, pnl_est, direction)
            logger.info(f"External close recorded: {direction} ~${pnl_est:+.2f}")
        clear_position_state()

    # ──── 6. Check if we can trade ────
    allowed, reason = can_trade(state, equity)
    if not allowed:
        logger.info(f"Trading blocked: {reason}")
        return

    # ──── 7. Get market data ────
    ticker = get_ticker()
    if not ticker:
        logger.error("Cannot fetch ticker")
        return

    current_price = float(ticker.get("price", 0))
    if current_price <= 0:
        logger.error("Invalid price")
        return

    # Fetch candles
    klines_15m = get_klines(ENTRY_TIMEFRAME, 100)
    klines_1h = get_klines(TREND_TIMEFRAME, 50)

    closes_15m, volumes_15m = parse_klines(klines_15m)
    closes_1h, _ = parse_klines(klines_1h)

    if len(closes_15m) < 25:
        logger.warning(f"Not enough 15m candles: {len(closes_15m)}")
        return

    # ──── 8. Track squeeze duration ────
    squeeze_duration_hours = 0
    
    # Get current BB width
    from strategy import calculate_bollinger_bands
    bb = calculate_bollinger_bands(closes_15m)
    bb_width = bb["width"]
    
    # Track squeeze state
    squeeze_start_time = state.get("squeeze_start_time")
    was_in_squeeze = state.get("in_squeeze", False)
    
    if bb_width < 0.008:  # SQUEEZE threshold (CHANGED: was 0.015)
        if not was_in_squeeze:
            # Just entered squeeze - set state first
            state["squeeze_start_time"] = now.isoformat()
            state["in_squeeze"] = True
            # Send alert only once (check flag from state file)
            if not state.get("squeeze_alert_sent", False):
                state["squeeze_alert_sent"] = True
                logger.info(f"🔄 SQUEEZE STARTED - BB width: {bb_width:.4f}")
                send_telegram(f"📊 <b>SQUEEZE STARTED</b>\nBB Width: {bb_width:.4f}\nThreshold: 0.008\nScalping in 6h...")
                save_state(state)
        else:
            # Continuing squeeze
            if squeeze_start_time:
                squeeze_start = datetime.fromisoformat(squeeze_start_time)
                squeeze_duration = now - squeeze_start
                squeeze_duration_hours = squeeze_duration.total_seconds() / 3600
                
                # Alert when hitting 6 hours (scalping mode)
                if squeeze_duration_hours >= 6 and not state.get("scalp_mode_alert_sent"):
                    logger.info(f"🎯 SCALPING MODE ACTIVATED - Squeeze {squeeze_duration_hours:.1f}h")
                    send_telegram(f"🎯 <b>SCALPING MODE ACTIVE</b>\nSqueeze: {squeeze_duration_hours:.1f}h\nBB: {bb_width:.4f}\nTaking micro-scalps now!")
                    state["scalp_mode_alert_sent"] = True
    else:
        # Not in squeeze
        if was_in_squeeze:
            logger.info(f"✅ SQUEEZE ENDED - Was in squeeze for {squeeze_duration_hours:.1f}h")
        state["in_squeeze"] = False
        state["squeeze_start_time"] = None
        state["squeeze_alert_sent"] = False  # Reset for next squeeze
        state["scalp_mode_alert_sent"] = False
        squeeze_duration_hours = 0
    
    save_state(state)
    
    # ──── 9. Generate signal ────
    signal = generate_signal(closes_15m, closes_1h, volumes_15m, current_price, squeeze_duration_hours)
    
    # Update BB width from signal indicators if available
    if signal and "indicators" in signal:
        bb_width = signal["indicators"].get("bb_width", bb_width)

    # Enhanced logging
    rsi_val = signal['indicators'].get('rsi_15m', 'N/A')
    bb_w = signal['indicators'].get('bb_width', bb_width)
    mode = signal['regime']
    if signal.get('is_scalp'):
        mode = "SCALP"
    
    logger.info(f"BB Width: {bb_w:.4f} | RSI: {rsi_val} | Mode: {mode} | Signal: {signal['direction']}")

    if signal["direction"] == "NONE":
        logger.info(f"No signal: {signal['reason']}")
        return

    # ──── 9. Calculate position size ────
    position_pct = signal["position_pct"]
    usdt_amount = min(balance * position_pct, MAX_POSITION_USD)
    contracts = calculate_contracts(usdt_amount, current_price)

    if contracts < 1:
        logger.warning(f"Position too small: ${usdt_amount:.2f} = {contracts} contracts")
        return

    # ──── 10. Execute trade ────
    side = "buy" if signal["direction"] == "LONG" else "sell"
    is_scalp = signal.get("is_scalp", False)
    
    # HARD STOP LOSS CALCULATION
    sl_pct = 0.01  # Default 1% SL
    if is_scalp:
        sl_pct = 0.002
    
    stop_price = current_price * (1 - sl_pct) if side == "buy" else current_price * (1 + sl_pct)
    stop_price = round(stop_price, 1)

    if is_scalp:
        logger.info(f"EXECUTING SCALP: {signal['direction']} {contracts} contracts @ ~${current_price:,.2f} | SL: ${stop_price:,.2f}")
    else:
        logger.info(f"EXECUTING: {signal['direction']} {contracts} contracts @ ~${current_price:,.2f} | SL: ${stop_price:,.2f}")

    result = place_market_order(side=side, size=contracts, stop_loss=stop_price)

    if result.get("success"):
        # Save position tracking
        pos_state = {
            "direction": signal["direction"],
            "entry_price": current_price,
            "entry_time": now.isoformat(),
            "contracts": contracts,
            "signal_strength": signal["strength"],
            "signal_regime": signal["regime"],
            "peak_price": current_price,
            "partial_taken": False,
            "order_id": result["order_id"],
            "is_scalp": is_scalp,
        }
        save_position_state(pos_state)

        # Update state
        state["last_trade_time"] = now.isoformat()
        state["last_trade_date"] = now.date().isoformat()
        save_state(state)

        # Notify
        notify_trade_open(signal["direction"], contracts, current_price, signal)

        # Log
        log_trade({
            "timestamp": now.isoformat(),
            "action": "OPEN",
            "direction": signal["direction"],
            "entry": current_price,
            "contracts": contracts,
            "strength": signal["strength"],
            "regime": signal["regime"],
            "reason": signal["reason"],
        })

        logger.info(f"✅ TRADE OPENED: {signal['direction']} {contracts} contracts @ ${current_price:,.2f}")
    else:
        logger.error(f"Order failed: {result}")
        notify_error(f"Order failed: {result.get('error', 'unknown')}")


# ============================================================
# ENTRY POINT
# ============================================================
def main():
    """Main entry — called by cron."""
    if not acquire_lock():
        # Another instance running — skip
        sys.exit(0)

    try:
        # First run notification
        state = load_state()
        if not state.get("last_trade_date") or state["last_trade_date"] != datetime.now(timezone.utc).date().isoformat():
            balance = get_account_balance()
            equity = get_account_equity()
            position = get_position()
            if balance > 0:
                notify_status(balance, equity, position)
                init_leverage()

        run_cycle()
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
        notify_error(f"Fatal: {str(e)[:200]}")
    finally:
        release_lock()


if __name__ == "__main__":
    main()
