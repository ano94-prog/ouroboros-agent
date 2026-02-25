"""
Risk Management Module
- Dynamic position sizing based on equity
- Position sizing risk warnings (minimum lot violation detection)
- Session-based/Daily/Weekly loss tracking
- Stop loss and take profit calculation
- Full trade journal with outcomes
"""

import json
import csv
import os
import logging
from datetime import datetime, date, timezone
from dataclasses import dataclass, asdict, field
from typing import Tuple, Optional, List

logger = logging.getLogger(__name__)

from config import PIP_SIZE, PIP_VALUE_PER_LOT, TRADE_JOURNAL_FILE, SESSIONS


@dataclass
class RiskState:
    # Session tracking
    session_losses: int = 0
    session_wins: int = 0
    current_session: str = ""
    is_session_stopped: bool = False
    session_long_losses: int = 0
    session_short_losses: int = 0
    blocked_direction: str = ""
    
    # Daily tracking enhancements
    daily_trades: int = 0
    last_trade_time: str = ""
    daily_drawdown: float = 0.0  # Track daily drawdown %
    starting_equity_today: float = 0.0
    
    # Daily tracking (total across all sessions)
    daily_losses: int = 0
    daily_wins: int = 0
    is_day_stopped: bool = False
    last_trade_date: str = ""
    
    # Weekly tracking
    weekly_losses: int = 0
    weekly_wins: int = 0
    is_week_stopped: bool = False
    week_start_date: str = ""
    week_start_equity: float = 0.0
    
    # Monthly tracking (NEW - 20% hard cap)
    monthly_losses: int = 0
    monthly_wins: int = 0
    is_month_stopped: bool = False
    month_start_date: str = ""
    month_start_equity: float = 0.0
    month_peak_equity: float = 0.0
    current_drawdown_pct: float = 0.0
    
    # Totals
    total_trades: int = 0
    total_pnl: float = 0.0
    
    # Track open position tickets for outcome detection
    open_tickets: list = field(default_factory=list)


STATE_FILE = "risk_state.json"


def load_risk_state() -> RiskState:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, 'r') as f:
                data = json.load(f)
                return RiskState(**data)
        except (json.JSONDecodeError, TypeError):
            pass
    return RiskState()


def save_risk_state(state: RiskState):
    tmp_file = STATE_FILE + '.tmp'
    try:
        with open(tmp_file, 'w') as f:
            json.dump(asdict(state), f, indent=2)
        os.replace(tmp_file, STATE_FILE)
    except Exception as e:
        logger.error(f"Failed to save risk state: {e}")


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


def reset_session_counters(state: RiskState) -> RiskState:
    """Reset session counters when session changes."""
    current = get_current_session()
    if state.current_session != current:
        state.session_losses = 0
        state.session_wins = 0
        state.is_session_stopped = False
        state.session_long_losses = 0
        state.session_short_losses = 0
        state.blocked_direction = ""
        state.current_session = current
    return state


def is_direction_blocked(state: RiskState, direction: str) -> Tuple[bool, str]:
    """Check if a direction is blocked due to consecutive losses."""
    if direction == "LONG" and state.session_long_losses >= 2:
        return True, f"LONG blocked: {state.session_long_losses} consecutive LONG losses this session"
    if direction == "SHORT" and state.session_short_losses >= 2:
        return True, f"SHORT blocked: {state.session_short_losses} consecutive SHORT losses this session"
    return False, ""


def reset_daily_counters(state: RiskState, current_equity: float = 0) -> RiskState:
    """Reset daily counters at midnight UTC."""
    today = datetime.now(timezone.utc).date().isoformat()
    if state.last_trade_date != today:
        state.daily_losses = 0
        state.daily_wins = 0
        state.daily_trades = 0
        state.is_day_stopped = False
        state.session_losses = 0
        state.session_wins = 0
        state.is_session_stopped = False
        state.session_long_losses = 0
        state.session_short_losses = 0
        state.blocked_direction = ""
        state.daily_drawdown = 0.0
        state.starting_equity_today = current_equity if current_equity > 0 else state.starting_equity_today
        state.last_trade_date = today
        state.last_trade_time = ""
    return state


def reset_weekly_counters(state: RiskState, current_equity: float) -> RiskState:
    today = datetime.now(timezone.utc).date()
    if today.weekday() == 0:  # Monday
        monday_str = today.isoformat()
        if state.week_start_date != monday_str:
            state.weekly_losses = 0
            state.weekly_wins = 0
            state.is_week_stopped = False
            state.week_start_date = monday_str
            state.week_start_equity = current_equity
    elif not state.week_start_date:
        state.week_start_date = today.isoformat()
        state.week_start_equity = current_equity
    return state


def reset_monthly_counters(state: RiskState, current_equity: float) -> RiskState:
    """Reset monthly counters at start of new month."""
    today = datetime.now(timezone.utc).date()
    current_month = today.strftime("%Y-%m")
    
    if state.month_start_date != current_month:
        state.monthly_losses = 0
        state.monthly_wins = 0
        state.is_month_stopped = False
        state.month_start_date = current_month
        state.month_start_equity = current_equity
        state.month_peak_equity = current_equity
        state.current_drawdown_pct = 0.0
        save_risk_state(state)
        logger.info(f"NEW MONTH – CIRCUIT BREAKER RESET for {current_month}")
    elif not state.month_start_date:
        state.month_start_date = current_month
        state.month_start_equity = current_equity
        state.month_peak_equity = current_equity
    
    # Update peak equity if higher
    if current_equity > state.month_peak_equity:
        state.month_peak_equity = current_equity
    
    return state


def check_monthly_drawdown(state: RiskState, current_equity: float, max_drawdown_pct: float = 20.0) -> Tuple[bool, str]:
    """Check if monthly drawdown limit has been hit."""
    if state.month_peak_equity <= 0 or current_equity <= 0:
        return True, ""
    
    drawdown_pct = ((state.month_peak_equity - current_equity) / state.month_peak_equity) * 100
    state.current_drawdown_pct = drawdown_pct
    
    if drawdown_pct >= max_drawdown_pct:
        state.is_month_stopped = True
        save_risk_state(state)
        return False, f"MONTHLY CIRCUIT BREAKER ACTIVATED: {drawdown_pct:.2f}% drawdown (max {max_drawdown_pct}%)"
    
    return True, ""


def check_cooldown(state: RiskState, cooldown_minutes: int = 30) -> Tuple[bool, str]:
    """Check if enough time has passed since last trade."""
    if not state.last_trade_time:
        return True, ""
    try:
        last_trade = datetime.fromisoformat(state.last_trade_time)
        elapsed = (datetime.now(timezone.utc) - last_trade).total_seconds() / 60
        if elapsed < cooldown_minutes:
            remaining = cooldown_minutes - elapsed
            return False, f"COOLDOWN: {remaining:.0f} min remaining"
        return True, ""
    except (ValueError, TypeError):
        return True, ""


def check_daily_drawdown(state: RiskState, current_equity: float, max_drawdown_pct: float = 5.0) -> Tuple[bool, str]:
    """Check if daily drawdown limit has been hit."""
    if state.starting_equity_today <= 0 or current_equity <= 0:
        return True, ""
    
    drawdown_pct = ((state.starting_equity_today - current_equity) / state.starting_equity_today) * 100
    state.daily_drawdown = drawdown_pct
    
    if drawdown_pct >= max_drawdown_pct:
        state.is_day_stopped = True
        save_risk_state(state)
        return False, f"DAILY DRAWDOWN CIRCUIT BREAKER: {drawdown_pct:.2f}% (max {max_drawdown_pct}%)"
    
    return True, ""


def can_trade(
    state: RiskState, 
    max_session: int = 3,  # 7% / 2.5% ≈ 3 trades
    max_daily_losses: int = 4,
    max_weekly: int = 4,
    max_monthly: int = 20,  # 20% monthly cap (hard shutdown)
    max_trades_per_day: int = 4,
    cooldown_minutes: int = 30,
    current_equity: float = 0,
    max_drawdown_pct: float = 5.0,
    max_monthly_drawdown_pct: float = 20.0
) -> Tuple[bool, str]:
    """Check if trading is allowed based on all limits."""
    state = reset_session_counters(state)
    state = reset_daily_counters(state, current_equity)
    state = reset_monthly_counters(state, current_equity)

    # Check monthly first (highest priority)
    if state.is_month_stopped:
        return False, f"MONTHLY CIRCUIT BREAKER: Trading disabled. Manual reset required."
    
    # Check monthly drawdown
    if current_equity > 0:
        allowed, reason = check_monthly_drawdown(state, current_equity, max_monthly_drawdown_pct)
        if not allowed:
            return False, reason

    # Check weekly
    if state.is_week_stopped or state.weekly_losses >= max_weekly:
        state.is_week_stopped = True
        save_risk_state(state)
        return False, f"WEEK STOPPED: {state.weekly_losses} losses (max {max_weekly})"

    # Check daily drawdown circuit breaker
    if current_equity > 0:
        allowed, reason = check_daily_drawdown(state, current_equity, max_drawdown_pct)
        if not allowed:
            return False, reason

    # Check daily loss limit
    if state.is_day_stopped or state.daily_losses >= max_daily_losses:
        state.is_day_stopped = True
        save_risk_state(state)
        return False, f"DAY STOPPED: {state.daily_losses} losses (max {max_daily_losses})"

    # Check max trades per day
    if state.daily_trades >= max_trades_per_day:
        return False, f"DAILY TRADE LIMIT: {state.daily_trades}/{max_trades_per_day} trades"

    # Check cooldown
    allowed, reason = check_cooldown(state, cooldown_minutes)
    if not allowed:
        return False, reason

    # Check session limit
    if state.is_session_stopped or state.session_losses >= max_session:
        state.is_session_stopped = True
        save_risk_state(state)
        session = state.current_session
        return False, f"SESSION STOPPED: {state.session_losses} losses in {session} (max {max_session})"

    return True, f"OK | Trades: {state.daily_trades}/{max_trades_per_day} | Session: {state.current_session}"


def record_trade_result(state: RiskState, pnl: float, direction: str = "") -> RiskState:
    """Record trade outcome and update all counters."""
    state = reset_session_counters(state)
    
    state.total_trades += 1
    state.daily_trades += 1
    state.total_pnl += pnl
    state.last_trade_time = datetime.now(timezone.utc).isoformat()

    if pnl < 0:
        state.session_losses += 1
        state.daily_losses += 1
        state.weekly_losses += 1
        state.monthly_losses += 1  # NEW: Track monthly losses
        # Track consecutive direction losses
        if direction == "LONG":
            state.session_long_losses += 1
            state.session_short_losses = 0  # Reset opposite direction
            if state.session_long_losses >= 2:
                state.blocked_direction = "LONG"
        elif direction == "SHORT":
            state.session_short_losses += 1
            state.session_long_losses = 0  # Reset opposite direction
            if state.session_short_losses >= 2:
                state.blocked_direction = "SHORT"
    else:
        state.session_wins += 1
        state.daily_wins += 1
        state.weekly_wins += 1
        state.monthly_wins += 1  # NEW: Track monthly wins
        # Reset consecutive losses for winning direction
        if direction == "LONG":
            state.session_long_losses = 0
        elif direction == "SHORT":
            state.session_short_losses = 0

    save_risk_state(state)
    return state


def add_open_ticket(state: RiskState, ticket: str) -> RiskState:
    """Track a newly opened position ticket."""
    if ticket not in state.open_tickets:
        state.open_tickets.append(ticket)
    save_risk_state(state)
    return state


def remove_open_ticket(state: RiskState, ticket: str) -> RiskState:
    """Remove a closed position ticket."""
    if ticket in state.open_tickets:
        state.open_tickets.remove(ticket)
    save_risk_state(state)
    return state


# Track recent trade prices for zone-based re-entry filter
RECENT_TRADES_FILE = "recent_trades.json"


def load_recent_trades() -> list:
    """Load recent trade entries for zone filtering."""
    if os.path.exists(RECENT_TRADES_FILE):
        try:
            with open(RECENT_TRADES_FILE, 'r') as f:
                return json.load(f)
        except (json.JSONDecodeError, TypeError):
            return []
    return []


def save_recent_trade(entry_price: float, direction: str):
    """Save trade entry for zone filtering."""
    trades = load_recent_trades()
    trades.append({
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'entry_price': entry_price,
        'direction': direction
    })
    # Keep only last 10 trades
    trades = trades[-10:]
    tmp_file = RECENT_TRADES_FILE + '.tmp'
    try:
        with open(tmp_file, 'w') as f:
            json.dump(trades, f, indent=2)
        os.replace(tmp_file, RECENT_TRADES_FILE)
    except Exception as e:
        logger.error(f"Failed to save recent trade: {e}")


def is_in_reentry_zone(current_price: float, buffer_pips: float = 100) -> Tuple[bool, str]:
    """Check if current price is within buffer zone of recent trades."""
    trades = load_recent_trades()
    if not trades:
        return False, ""
    
    for trade in trades:
        try:
            trade_time = datetime.fromisoformat(trade['timestamp'])
            # Only check trades from last 4 hours
            if (datetime.now(timezone.utc) - trade_time).total_seconds() > 14400:
                continue
            
            entry = trade['entry_price']
            price_diff = abs(current_price - entry)
            if price_diff <= buffer_pips * PIP_SIZE:
                return True, f"REENTRY ZONE: ${current_price} within {buffer_pips} pips of prior trade ${entry}"
        except (ValueError, TypeError, KeyError):
            continue
    
    return False, ""


def clear_old_trades(max_age_hours: int = 24):
    """Clear trades older than max_age_hours."""
    trades = load_recent_trades()
    now = datetime.now(timezone.utc)
    fresh_trades = []
    for trade in trades:
        try:
            trade_time = datetime.fromisoformat(trade['timestamp'])
            if (now - trade_time).total_seconds() < max_age_hours * 3600:
                fresh_trades.append(trade)
        except (ValueError, TypeError):
            continue
    
    tmp_file = RECENT_TRADES_FILE + '.tmp'
    try:
        with open(tmp_file, 'w') as f:
            json.dump(fresh_trades, f, indent=2)
        os.replace(tmp_file, RECENT_TRADES_FILE)
    except Exception as e:
        logger.error(f"Failed to clear old trades: {e}")


@dataclass
class PositionSizeResult:
    lot_size: float
    risk_amount: float
    actual_risk: float
    intended_risk_pct: float
    actual_risk_pct: float
    is_minimum_lot: bool
    warnings: List[str]


def calculate_position_size(
    equity: float,
    risk_pct: float,
    sl_pips: float,
) -> PositionSizeResult:
    """
    Calculate lot size for Pepperstone XAUUSD with risk validation.

    Pepperstone: 1 pip = $0.01 price movement
    - 1.0 lot (100 oz) = $1.00 per pip
    - 0.01 lot (1 oz)  = $0.01 per pip

    Now returns a PositionSizeResult with warnings when actual risk
    exceeds intended risk (minimum lot violation).
    """
    risk_amount = equity * (risk_pct / 100.0)
    raw_lot_size = risk_amount / (sl_pips * PIP_VALUE_PER_LOT)
    lot_size = max(0.01, round(raw_lot_size, 2))

    # Calculate actual risk with the rounded lot size
    actual_risk = lot_size * sl_pips * PIP_VALUE_PER_LOT
    actual_risk_pct = (actual_risk / equity * 100) if equity > 0 else 0

    is_minimum_lot = lot_size == 0.01 and raw_lot_size < 0.01

    warnings = []
    if is_minimum_lot:
        warnings.append(
            f"MINIMUM LOT VIOLATION: Intended risk {risk_pct}% (${risk_amount:.4f}) "
            f"but minimum 0.01 lot = actual risk {actual_risk_pct:.1f}% (${actual_risk:.2f})"
        )

    if actual_risk_pct > risk_pct * 3:
        warnings.append(
            f"HIGH RISK: Actual risk ({actual_risk_pct:.1f}%) is {actual_risk_pct/risk_pct:.0f}x "
            f"the intended {risk_pct}%. Consider increasing account equity."
        )

    return PositionSizeResult(
        lot_size=lot_size,
        risk_amount=risk_amount,
        actual_risk=actual_risk,
        intended_risk_pct=risk_pct,
        actual_risk_pct=round(actual_risk_pct, 2),
        is_minimum_lot=is_minimum_lot,
        warnings=warnings,
    )


def calculate_sl_tp(
    entry_price: float,
    direction: str,
    sl_pips: float,
    rr_ratio: float = 3.0,
    spread_pips: float = 0.0,
) -> Tuple[float, float]:
    """
    Pepperstone XAUUSD: 1 pip = $0.01
    30 pips SL = $0.30 price distance
    1:3 RR → TP = 90 pips = $0.90 price distance
    
    Includes dynamic spread protection to prevent spread from eating RR ratio.
    """
    sl_distance = (sl_pips + spread_pips) * PIP_SIZE
    tp_distance = ((sl_pips * rr_ratio) + spread_pips) * PIP_SIZE

    if direction == "LONG":
        sl_price = entry_price - sl_distance
        tp_price = entry_price + tp_distance
    else:
        sl_price = entry_price + sl_distance
        tp_price = entry_price - tp_distance

    return round(sl_price, 2), round(tp_price, 2)


def calculate_breakeven_sl(
    entry_price: float,
    direction: str,
    offset_pips: float = 2,
) -> float:
    """Calculate SL price for breakeven (entry + small offset for profit lock)."""
    offset = offset_pips * PIP_SIZE
    if direction == "LONG":
        return round(entry_price + offset, 2)
    else:
        return round(entry_price - offset, 2)


def calculate_trailing_sl(
    current_price: float,
    direction: str,
    trail_distance_pips: float,
) -> float:
    """Calculate trailing SL based on current price and trail distance."""
    distance = trail_distance_pips * PIP_SIZE
    if direction == "LONG":
        return round(current_price - distance, 2)
    else:
        return round(current_price + distance, 2)


def should_move_to_breakeven(
    entry_price: float,
    current_price: float,
    direction: str,
    sl_pips: float,
    trigger_rr: float = 1.0,
) -> bool:
    """Check if price has moved enough to trigger breakeven."""
    sl_distance = sl_pips * PIP_SIZE
    trigger_distance = sl_distance * trigger_rr

    if direction == "LONG":
        return current_price >= entry_price + trigger_distance
    else:
        return current_price <= entry_price - trigger_distance


def should_start_trailing(
    entry_price: float,
    current_price: float,
    direction: str,
    sl_pips: float,
    trigger_rr: float = 2.0,
) -> bool:
    """Check if price has moved enough to start trailing stop."""
    sl_distance = sl_pips * PIP_SIZE
    trigger_distance = sl_distance * trigger_rr

    if direction == "LONG":
        return current_price >= entry_price + trigger_distance
    else:
        return current_price <= entry_price - trigger_distance


def get_weekly_performance(state: RiskState, current_equity: float) -> dict:
    if state.week_start_equity > 0:
        weekly_pnl = current_equity - state.week_start_equity
        weekly_pct = (weekly_pnl / state.week_start_equity) * 100
    else:
        weekly_pnl = 0
        weekly_pct = 0

    total_weekly_trades = state.weekly_wins + state.weekly_losses
    win_rate = (state.weekly_wins / total_weekly_trades * 100) if total_weekly_trades > 0 else 0

    return {
        "week_start_equity": state.week_start_equity,
        "current_equity": current_equity,
        "weekly_pnl": round(weekly_pnl, 2),
        "weekly_pct": round(weekly_pct, 2),
        "weekly_target_pct": 10.0,
        "on_target": weekly_pct >= 10.0,
        "wins": state.weekly_wins,
        "losses": state.weekly_losses,
        "win_rate": round(win_rate, 1),
        "remaining_loss_budget": max(0, 4 - state.weekly_losses),
    }


def project_growth(starting_capital: float, weekly_pct: float, weeks: int) -> list:
    projection = []
    capital = starting_capital
    for w in range(1, weeks + 1):
        capital *= (1 + weekly_pct / 100)
        projection.append({"week": w, "capital": round(capital, 2)})
    return projection


# ============================================================
# TRADE JOURNAL (full outcomes)
# ============================================================
def log_trade_outcome(
    ticket: str,
    entry_time: str,
    exit_time: str,
    direction: str,
    entry_price: float,
    exit_price: float,
    sl_price: float,
    tp_price: float,
    lot_size: float,
    pnl: float,
    exit_reason: str,
    confluence_score: int = 0,
    duration_minutes: float = 0,
):
    """
    Log a complete trade with entry AND exit to the trade journal.
    This provides full outcome tracking for strategy analysis.
    """
    file_exists = os.path.exists(TRADE_JOURNAL_FILE)
    fieldnames = [
        'ticket', 'entry_time', 'exit_time', 'direction',
        'entry_price', 'exit_price', 'sl_price', 'tp_price',
        'lot_size', 'pnl', 'exit_reason', 'confluence_score',
        'duration_minutes',
    ]

    with open(TRADE_JOURNAL_FILE, 'a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerow({
            'ticket': ticket,
            'entry_time': entry_time,
            'exit_time': exit_time,
            'direction': direction,
            'entry_price': entry_price,
            'exit_price': exit_price,
            'sl_price': sl_price,
            'tp_price': tp_price,
            'lot_size': lot_size,
            'pnl': round(pnl, 4),
            'exit_reason': exit_reason,
            'confluence_score': confluence_score,
            'duration_minutes': round(duration_minutes, 1),
        })
