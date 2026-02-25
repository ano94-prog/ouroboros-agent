"""
KuCoin Futures Risk Manager
Tracks: daily trades, consecutive losses, circuit breaker, drawdown guard
"""
import json
import os
import logging
from datetime import datetime, timezone, timedelta
from config import (
    DAILY_TRADE_LIMIT, DRAWDOWN_GUARD, CIRCUIT_BREAKER_LOSSES,
    CIRCUIT_BREAKER_HOURS, COOLDOWN_MINUTES, STATE_FILE,
)

logger = logging.getLogger("futures_bot")


def _ensure_dirs():
    """Create state directory if needed."""
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)


def load_state() -> dict:
    """Load persistent state."""
    _ensure_dirs()
    default = {
        "daily_trades": 0,
        "daily_wins": 0,
        "daily_losses": 0,
        "consecutive_losses": 0,
        "last_trade_date": "",
        "last_trade_time": "",
        "circuit_breaker_until": "",
        "total_trades": 0,
        "total_pnl": 0.0,
        "is_paused": False,
        "pause_reason": "",
    }
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r") as f:
                saved = json.load(f)
                # Merge with defaults for any missing keys
                for k, v in default.items():
                    if k not in saved:
                        saved[k] = v
                return saved
        return default
    except Exception as e:
        logger.error(f"Load state error: {e}")
        return default


def save_state(state: dict):
    """Save persistent state."""
    _ensure_dirs()
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f, indent=2)
    except Exception as e:
        logger.error(f"Save state error: {e}")


def can_trade(state: dict, equity: float) -> tuple:
    """
    Check if trading is allowed.
    Returns: (allowed: bool, reason: str)
    """
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()

    # Reset daily counters if new day
    if state["last_trade_date"] != today:
        state["daily_trades"] = 0
        state["daily_wins"] = 0
        state["daily_losses"] = 0
        state["last_trade_date"] = today
        state["is_paused"] = False
        state["pause_reason"] = ""
        save_state(state)
        logger.info("Daily counters reset")

    # Drawdown guard - check equity (balance + unrealized PnL), not available balance
    if equity < DRAWDOWN_GUARD:
        state["is_paused"] = True
        state["pause_reason"] = f"DRAWDOWN: Equity ${equity:.2f} < ${DRAWDOWN_GUARD}"
        save_state(state)
        return False, state["pause_reason"]

    # Daily trade limit
    if state["daily_trades"] >= DAILY_TRADE_LIMIT:
        return False, f"DAILY LIMIT: {state['daily_trades']}/{DAILY_TRADE_LIMIT} trades"

    # Circuit breaker
    if state["circuit_breaker_until"]:
        cb_until = datetime.fromisoformat(state["circuit_breaker_until"])
        if now < cb_until:
            remaining = (cb_until - now).total_seconds() / 3600
            return False, f"CIRCUIT BREAKER: {remaining:.1f}h remaining ({CIRCUIT_BREAKER_LOSSES} consecutive losses)"
        else:
            # Reset circuit breaker
            state["circuit_breaker_until"] = ""
            state["consecutive_losses"] = 0
            save_state(state)
            logger.info("Circuit breaker cleared")

    # Cooldown between trades
    if state["last_trade_time"]:
        last = datetime.fromisoformat(state["last_trade_time"])
        elapsed = (now - last).total_seconds() / 60
        if elapsed < COOLDOWN_MINUTES:
            remaining = COOLDOWN_MINUTES - elapsed
            return False, f"COOLDOWN: {remaining:.0f}min remaining"

    return True, "OK"


def record_trade(state: dict, pnl: float, direction: str) -> dict:
    """Record trade result and update state."""
    now = datetime.now(timezone.utc)

    state["daily_trades"] += 1
    state["total_trades"] += 1
    state["total_pnl"] = round(state["total_pnl"] + pnl, 4)
    state["last_trade_time"] = now.isoformat()

    if pnl >= 0:
        state["daily_wins"] += 1
        state["consecutive_losses"] = 0
        logger.info(f"WIN: {direction} +${pnl:.2f} | Day: {state['daily_wins']}W {state['daily_losses']}L")
    else:
        state["daily_losses"] += 1
        state["consecutive_losses"] += 1
        logger.info(f"LOSS: {direction} -${abs(pnl):.2f} | Consecutive: {state['consecutive_losses']}")

        # Check circuit breaker
        if state["consecutive_losses"] >= CIRCUIT_BREAKER_LOSSES:
            cb_until = now + timedelta(hours=CIRCUIT_BREAKER_HOURS)
            state["circuit_breaker_until"] = cb_until.isoformat()
            state["is_paused"] = True
            state["pause_reason"] = f"CIRCUIT BREAKER: {CIRCUIT_BREAKER_LOSSES} consecutive losses"
            logger.warning(f"⚠️ CIRCUIT BREAKER TRIGGERED: Pausing for {CIRCUIT_BREAKER_HOURS}h")

    save_state(state)
    return state
