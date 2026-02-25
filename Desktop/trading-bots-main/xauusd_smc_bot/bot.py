"""
XAUUSD SMC Bot - Main Loop (MetaApi Cloud — Linux Compatible)

Enhanced with:
- Trade outcome tracking (TP/SL hit detection)
- Active trade management (trailing stop, breakeven)
- Position sizing risk warnings
- Telegram notifications
- Auto-reconnection
- Weekend/holiday awareness
- Improved spread check order

Usage:
    python bot.py          # Live mode
    python bot.py --dry    # Dry run (analysis only, no trades)
"""

import asyncio
import time
import logging
from logging.handlers import RotatingFileHandler
import csv
import os
import sys
import json
from datetime import datetime, timezone, timedelta

try:
    import httpx
    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False

from config import (
    SYMBOL, RISK_PER_TRADE_PCT, MIN_RR_RATIO, PIP_SIZE, PIP_VALUE_PER_LOT,
    SL_PIPS_MIN, SL_PIPS_MAX, MAX_LOSSES_PER_SESSION, MAX_LOSSES_PER_DAY, MAX_LOSSES_PER_WEEK,
    MAX_MONTHLY_DRAWDOWN_PCT,  # NEW: 20% monthly hard cap
    MAX_TRADES_PER_DAY, COOLDOWN_MINUTES, MAX_DAILY_DRAWDOWN_PCT,
    MIN_CONFLUENCE_SCORE, FVG_MIN_SIZE_PIPS, LIQ_SWEEP_LOOKBACK,
    LIQ_SWEEP_THRESHOLD_PIPS, LOG_FILE, LOG_MAX_BYTES, LOG_BACKUP_COUNT,
    TRADE_LOG_FILE,
    ENTRY_TIMEFRAME, STRUCTURE_TIMEFRAME, BIAS_TIMEFRAME, SESSIONS,
    MIN_EQUITY_TO_TRADE,
    # Trade management
    BREAKEVEN_TRIGGER_RR, BREAKEVEN_OFFSET_PIPS,
    TRAILING_STOP_TRIGGER_RR, TRAILING_STOP_DISTANCE_PIPS,
    # ATR-Based SL
    ATR_PERIOD, ATR_MULTIPLIER_MIN, ATR_MULTIPLIER_MAX,
    # Execution safeguards
    REENTRY_BUFFER_PIPS, CHOP_FILTER_ENABLED, CHOP_BB_WIDTH_THRESHOLD,
    MIN_ATR_FOR_TRADING,
    TELEGRAM_ENABLED, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
    WEEKEND_SHUTDOWN, FRIDAY_CLOSE_HOUR,
)
from mt5_connector import (
    connect_mt5, disconnect_mt5, get_account_info,
    get_candles, get_current_price, get_spread_pips,
    get_current_session, get_session_candles,
    place_order, get_open_positions, modify_position,
    ensure_connected,
)
from smc_engine import evaluate_confluence, SetupDirection
from risk_manager import (
    load_risk_state, save_risk_state, can_trade,
    calculate_position_size, calculate_sl_tp,
    reset_weekly_counters, reset_session_counters, get_weekly_performance, project_growth,
    record_trade_result, add_open_ticket, remove_open_ticket,
    calculate_breakeven_sl, calculate_trailing_sl,
    should_move_to_breakeven, should_start_trailing,
    log_trade_outcome, is_direction_blocked,
)


# ============================================================
# LOGGING
# ============================================================
def setup_logging():
    log_format = "%(asctime)s [%(levelname)s] %(message)s"
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    # Rotating file handler (prevents unbounded log growth)
    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding='utf-8',
    )
    file_handler.setFormatter(logging.Formatter(log_format))
    root_logger.addHandler(file_handler)

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(logging.Formatter(log_format))
    root_logger.addHandler(console_handler)

    return logging.getLogger("xauusd_bot")


logger = setup_logging()


# ============================================================
# TELEGRAM NOTIFICATIONS
# ============================================================
async def send_telegram(message: str):
    """Send a notification via Telegram bot."""
    if not TELEGRAM_ENABLED or not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return

    if not HTTPX_AVAILABLE:
        logger.debug("httpx not installed, skipping Telegram notification")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
    }

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                logger.warning(f"Telegram send failed: {resp.status_code}")
    except Exception as e:
        logger.warning(f"Telegram error: {e}")


# ============================================================
# WEEKEND / MARKET HOURS CHECK
# ============================================================
def is_market_closed() -> bool:
    """
    Check if market is closed (weekends + Friday evening).
    Forex/Gold market: Closed from Friday ~21:00 UTC to Sunday ~22:00 UTC.
    """
    if not WEEKEND_SHUTDOWN:
        return False

    now = datetime.now(timezone.utc)
    weekday = now.weekday()  # 0=Monday, 6=Sunday

    # Saturday (5) - fully closed
    if weekday == 5:
        return True

    # Sunday (6) - closed until ~22:00 UTC
    if weekday == 6 and now.hour < 22:
        return True

    # Friday evening - stop trading after configured hour
    if weekday == 4 and now.hour >= FRIDAY_CLOSE_HOUR:
        return True

    return False


# ============================================================
# TRADE LOG (entry only, existing format)
# ============================================================
def log_trade(trade_data: dict):
    file_exists = os.path.exists(TRADE_LOG_FILE)
    with open(TRADE_LOG_FILE, 'a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=[
            'timestamp', 'session', 'direction', 'entry_price',
            'sl_price', 'tp_price', 'lot_size', 'confluence_score',
            'daily_bias', 'amd_phase', 'fib_golden', 'fvg', 'liq_sweep',
            'risk_amount', 'actual_risk_pct', 'risk_warnings', 'ticket'
        ])
        if not file_exists:
            writer.writeheader()
        writer.writerow(trade_data)


# ============================================================
# OPEN TRADE TRACKING (for outcome detection)
# ============================================================
ACTIVE_TRADES_FILE = "active_trades.json"


def save_active_trade(trade_info: dict):
    """Save trade info for outcome tracking when position closes."""
    trades = load_active_trades()
    trades[str(trade_info['ticket'])] = trade_info
    tmp_file = ACTIVE_TRADES_FILE + '.tmp'
    try:
        with open(tmp_file, 'w') as f:
            json.dump(trades, f, indent=2)
        os.replace(tmp_file, ACTIVE_TRADES_FILE)
    except Exception as e:
        logger.error(f"Failed to save active trade: {e}")


def load_active_trades() -> dict:
    """Load all active trades being tracked."""
    if os.path.exists(ACTIVE_TRADES_FILE):
        try:
            with open(ACTIVE_TRADES_FILE, 'r') as f:
                return json.load(f)
        except (json.JSONDecodeError, TypeError):
            pass
    return {}


def remove_active_trade(ticket: str):
    """Remove a trade from active tracking (it closed)."""
    trades = load_active_trades()
    if str(ticket) in trades:
        trades.pop(str(ticket), None)
        tmp_file = ACTIVE_TRADES_FILE + '.tmp'
        try:
            with open(tmp_file, 'w') as f:
                json.dump(trades, f, indent=2)
            os.replace(tmp_file, ACTIVE_TRADES_FILE)
        except Exception as e:
            logger.error(f"Failed to remove active trade: {e}")


# ============================================================
# POSITION MONITORING & TRADE MANAGEMENT
# ============================================================
async def manage_open_positions():
    """
    Monitor open positions for:
    1. Detect closed positions → record outcome (TP/SL/manual)
    2. Move SL to breakeven after 1:1 RR
    3. Trail SL after 2:1 RR
    
    CRITICAL: Always check broker positions regardless of local tracking state.
    """
    risk_state = load_risk_state()
    active_trades = load_active_trades()

    # ALWAYS get broker positions first - never skip this
    open_positions = await get_open_positions(SYMBOL)
    open_tickets = {str(pos['ticket']) for pos in open_positions}
    tracked_tickets = set(risk_state.open_tickets) if risk_state.open_tickets else set()

    # --- 0. Handle untracked broker positions (add to tracking) ---
    for pos in open_positions:
        ticket = str(pos['ticket'])
        if ticket not in tracked_tickets and ticket not in active_trades:
            logger.warning(f"⚠️ Untracked position detected: {ticket}. Adding to tracking.")
            # Add minimal tracking info
            trade_info = {
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'session': get_current_session(),
                'direction': pos['type'],
                'entry_price': pos['open_price'],
                'sl_price': pos['sl'],
                'tp_price': pos['tp'],
                'lot_size': pos['volume'],
                'sl_pips': 35,  # default
                'confluence_score': 0,
                'ticket': ticket,
            }
            save_active_trade(trade_info)
            risk_state = add_open_ticket(risk_state, ticket)

    # --- 1. Detect closed positions ---
    # Check ALL tracked tickets (from risk_state), not just active_trades file
    all_tracked = set(active_trades.keys()) | tracked_tickets
    for ticket in all_tracked:
        if ticket not in open_tickets:
            # Get trade info from active_trades or create minimal from broker data
            trade_info = active_trades.get(ticket, {})
            if not trade_info:
                logger.warning(f"Position {ticket} closed but no tracking data. Using broker data.")
            # Position has been closed! Determine outcome
            entry_price = trade_info.get('entry_price', 0)
            sl_price = trade_info.get('sl_price', 0)
            tp_price = trade_info.get('tp_price', 0)
            direction = trade_info.get('direction', 'LONG')
            lot_size = trade_info.get('lot_size', 0.01)
            entry_time = trade_info.get('timestamp', '')
            confluence_score = trade_info.get('confluence_score', 0)

            # Get current price for exit price estimation
            prices = await get_current_price(SYMBOL)
            current_price = prices[0] if prices else entry_price
            
            # Determine exit reason and exit price based on where price is vs SL/TP
            # The actual exit price should be close to SL or TP if those were hit
            if direction == "LONG":
                if current_price >= tp_price * 0.999:
                    exit_reason = "TP_HIT"
                    exit_price = tp_price  # Use TP as exit price
                elif current_price <= sl_price * 1.001:
                    exit_reason = "SL_HIT"
                    # For LONG, if price is below SL, the SL was likely moved (breakeven/trailing)
                    # Use current price if it's higher than original SL (indicates moved SL)
                    if current_price > sl_price:
                        exit_price = current_price
                    else:
                        exit_price = sl_price
                else:
                    exit_reason = "MANUAL_CLOSE"
                    exit_price = current_price
                pnl_pips = (exit_price - entry_price) / PIP_SIZE
            else:
                if current_price <= tp_price * 1.001:
                    exit_reason = "TP_HIT"
                    exit_price = tp_price
                elif current_price >= sl_price * 0.999:
                    exit_reason = "SL_HIT"
                    # For SHORT, if price is below original SL, SL was moved
                    if current_price < sl_price:
                        exit_price = current_price
                    else:
                        exit_price = sl_price
                else:
                    exit_reason = "MANUAL_CLOSE"
                    exit_price = current_price
                pnl_pips = (entry_price - exit_price) / PIP_SIZE

            pnl = pnl_pips * lot_size * PIP_VALUE_PER_LOT

            # Record the outcome with direction
            risk_state = record_trade_result(risk_state, pnl, direction)
            risk_state = remove_open_ticket(risk_state, ticket)
            remove_active_trade(ticket)

            # Calculate duration
            try:
                entry_dt = datetime.fromisoformat(entry_time)
                duration = (datetime.now(timezone.utc) - entry_dt).total_seconds() / 60
            except (ValueError, TypeError):
                duration = 0

            # Log to trade journal
            log_trade_outcome(
                ticket=ticket,
                entry_time=entry_time,
                exit_time=datetime.now(timezone.utc).isoformat(),
                direction=direction,
                entry_price=entry_price,
                exit_price=exit_price,
                sl_price=sl_price,
                tp_price=tp_price,
                lot_size=lot_size,
                pnl=pnl,
                exit_reason=exit_reason,
                confluence_score=confluence_score,
                duration_minutes=duration,
            )

            emoji = "✅" if pnl >= 0 else "❌"
            logger.info(f"{emoji} TRADE CLOSED: {ticket} | {exit_reason} | PnL: ${pnl:.4f} ({pnl_pips:.1f} pips)")

            await send_telegram(
                f"{emoji} <b>Trade Closed</b>\n"
                f"Ticket: {ticket}\n"
                f"Direction: {direction}\n"
                f"Exit Reason: {exit_reason}\n"
                f"PnL: ${pnl:.4f} ({pnl_pips:.1f} pips)\n"
                f"Duration: {duration:.0f} min"
            )

    # --- 2 & 3. Manage still-open positions (breakeven + trailing) ---
    # Calculate live ATR for dynamic trailing stop
    live_atr_pips = 0.0
    if open_positions:
        try:
            m15_candles = await get_candles(SYMBOL, ENTRY_TIMEFRAME, count=50)
            if m15_candles is not None and len(m15_candles) >= ATR_PERIOD + 5:
                highs = m15_candles['high'].tail(ATR_PERIOD + 1).values
                lows = m15_candles['low'].tail(ATR_PERIOD + 1).values
                closes = m15_candles['close'].tail(ATR_PERIOD + 1).values
                
                atr_values = []
                for i in range(1, len(highs)):
                    tr1 = highs[i] - lows[i]
                    tr2 = abs(highs[i] - closes[i-1])
                    tr3 = abs(lows[i] - closes[i-1])
                    atr_values.append(max(tr1, tr2, tr3))
                
                atr = sum(atr_values) / len(atr_values) if atr_values else 0
                live_atr_pips = atr / PIP_SIZE
        except Exception as e:
            logger.error(f"Failed to fetch live ATR for trailing stop: {e}")

    for pos in open_positions:
        ticket = str(pos['ticket'])
        trade_info = active_trades.get(ticket, {})
        
        # TIME STOP: Flatten stale trades preventing capital lock-up
        entry_time_str = trade_info.get('timestamp')
        if entry_time_str:
            try:
                entry_dt = datetime.fromisoformat(entry_time_str)
                elapsed_hours = (datetime.now(timezone.utc) - entry_dt).total_seconds() / 3600
                if elapsed_hours >= 5.0:  # 5 hours time stop filter
                    logger.warning(f"🕒 TIME STOP: Position {ticket} stale ({elapsed_hours:.1f} hrs). Closing to free capital.")
                    from mt5_connector import close_position
                    success = await close_position(ticket)
                    if success:
                        await send_telegram(f"🕒 <b>Time Stop</b>\nTicket: {ticket}\nElapsed: {elapsed_hours:.1f} hrs\nTrade flattened to preserve capital.")
                        continue  # Skip trailing/breakeven for closed position
            except Exception:
                pass
        
        # Use position data if tracking data missing
        entry_price = trade_info.get('entry_price', pos['open_price'])
        current_price = pos['current_price']
        direction = pos['type']
        current_sl = pos['sl']
        sl_pips = trade_info.get('sl_pips', 35)
        
        # Check for breakeven trigger
        if should_move_to_breakeven(entry_price, current_price, direction, sl_pips, BREAKEVEN_TRIGGER_RR):
            be_sl = calculate_breakeven_sl(entry_price, direction, BREAKEVEN_OFFSET_PIPS)

            # Only move SL if it would improve the position
            if direction == "LONG" and be_sl > current_sl:
                logger.info(f"🔒 Moving SL to breakeven for {ticket}: {current_sl} → {be_sl}")
                await modify_position(ticket, sl_price=be_sl)
                await send_telegram(f"🔒 <b>Breakeven</b>\nTicket: {ticket}\nSL: {current_sl} → {be_sl}")
            elif direction == "SHORT" and (current_sl == 0 or be_sl < current_sl):
                logger.info(f"🔒 Moving SL to breakeven for {ticket}: {current_sl} → {be_sl}")
                await modify_position(ticket, sl_price=be_sl)
                await send_telegram(f"🔒 <b>Breakeven</b>\nTicket: {ticket}\nSL: {current_sl} → {be_sl}")

        # Check for trailing stop trigger
        if should_start_trailing(entry_price, current_price, direction, sl_pips, TRAILING_STOP_TRIGGER_RR):
            # Dynamic ATR trailing stop: 1.5x ATR, fallback to flat config if ATR is 0
            trail_dist = round(live_atr_pips * 1.5) if live_atr_pips > 0 else TRAILING_STOP_DISTANCE_PIPS
            trail_dist = max(trail_dist, 10.0)  # Ensure a minimum trailing distance of 10 pips
            trail_sl = calculate_trailing_sl(current_price, direction, trail_dist)

            if direction == "LONG" and trail_sl > current_sl:
                logger.info(f"📈 Trailing SL for {ticket}: {current_sl} → {trail_sl}")
                await modify_position(ticket, sl_price=trail_sl)
            elif direction == "SHORT" and (current_sl == 0 or trail_sl < current_sl):
                logger.info(f"📉 Trailing SL for {ticket}: {current_sl} → {trail_sl}")
                await modify_position(ticket, sl_price=trail_sl)


# ============================================================
# POST-RECONNECT POSITION VERIFICATION
# ============================================================
async def verify_positions_after_reconnect():
    """
    After a reconnection, verify that:
    1. All positions tracked in active_trades.json still exist at the broker
    2. SL/TP levels are still in place on open positions
    3. Remove stale entries from active_trades.json for positions that closed during disconnect
    """
    active_trades = load_active_trades()
    if not active_trades:
        logger.info("Post-reconnect check: No active trades being tracked.")
        return

    open_positions = await get_open_positions(SYMBOL)
    open_tickets = {str(pos['ticket']): pos for pos in open_positions}
    risk_state = load_risk_state()
    stale_count = 0
    verified_count = 0

    for ticket, trade_info in list(active_trades.items()):
        if ticket not in open_tickets:
            # Position closed during disconnect
            logger.warning(f"⚠️ RECONNECT: Position {ticket} closed during disconnect. Cleaning up.")
            remove_active_trade(ticket)
            risk_state = remove_open_ticket(risk_state, ticket)
            stale_count += 1

            await send_telegram(
                f"⚠️ <b>Reconnect Alert</b>\n"
                f"Position {ticket} was closed during disconnect.\n"
                f"Check MT5 history for actual outcome."
            )
        else:
            # Position still open — verify SL/TP integrity
            pos = open_tickets[ticket]
            expected_sl = trade_info.get('sl_price', 0)
            expected_tp = trade_info.get('tp_price', 0)
            actual_sl = pos.get('sl', 0)
            actual_tp = pos.get('tp', 0)

            sl_ok = abs(actual_sl - expected_sl) < 0.50 if expected_sl else True
            tp_ok = abs(actual_tp - expected_tp) < 0.50 if expected_tp else True

            if not sl_ok or not tp_ok:
                logger.warning(
                    f"⚠️ RECONNECT: Position {ticket} SL/TP mismatch! "
                    f"Expected SL={expected_sl} TP={expected_tp}, "
                    f"Actual SL={actual_sl} TP={actual_tp}"
                )
                await send_telegram(
                    f"⚠️ <b>SL/TP Mismatch</b>\n"
                    f"Ticket: {ticket}\n"
                    f"Expected SL: {expected_sl} | Actual: {actual_sl}\n"
                    f"Expected TP: {expected_tp} | Actual: {actual_tp}"
                )
            else:
                logger.info(f"✅ RECONNECT: Position {ticket} verified — SL/TP intact.")
            verified_count += 1

    logger.info(f"Post-reconnect verification: {verified_count} verified, {stale_count} stale removed.")


# ============================================================
# MAIN ANALYSIS + EXECUTION
# ============================================================
async def analyze_and_execute():
    """
    Single analysis cycle. Full checklist:
    1. Weekend / market closed check
    2. Session check (London/NY only)
    3. Spread check (moved earlier to save API calls)
    4. Loss limits (2/day, 4/week)
    4b. Capital floor check
    5. No existing position open
    6. 7-point confluence scoring
    7. Position sizing with risk warnings
    8. SL 30-40 pips, TP at 1:3 RR
    9. Execute if score >= 4
    """
    # Gate 0: Weekend check
    if is_market_closed():
        logger.info("Market closed (weekend/holiday). Sleeping.")
        return None

    # Gate 1: Session check
    session = get_current_session()
    if not SESSIONS.get(session, {}).get("tradeable", False):
        logger.info(f"Session: {session} — Not tradeable. Waiting.")
        return None

    logger.info(f"=== Analysis | {session} | {datetime.now(timezone.utc).strftime('%H:%M UTC')} ===")

    # Gate 2: Spread check (moved earlier to avoid unnecessary data fetches)
    spread = await get_spread_pips(SYMBOL)
    if spread > 5:
        logger.warning(f"Spread too wide: {spread} pips. Skipping.")
        return None

    # Gate 3: Risk limits
    risk_state = load_risk_state()
    account = await get_account_info()
    if not account:
        logger.error("Cannot get account info")
        return None

    equity = account['equity']
    risk_state = reset_weekly_counters(risk_state, equity)

    allowed, reason = can_trade(
        state=risk_state,
        max_session=MAX_LOSSES_PER_SESSION,
        max_daily_losses=MAX_LOSSES_PER_DAY,
        max_weekly=MAX_LOSSES_PER_WEEK,
        max_monthly=20,  # 20% monthly hard cap
        max_trades_per_day=MAX_TRADES_PER_DAY,
        cooldown_minutes=COOLDOWN_MINUTES,
        current_equity=equity,
        max_drawdown_pct=MAX_DAILY_DRAWDOWN_PCT,
        max_monthly_drawdown_pct=MAX_MONTHLY_DRAWDOWN_PCT
    )
    if not allowed:
        logger.warning(f"Trading blocked: {reason}")
        return None

    # Gate 3b: Capital floor check
    if equity < MIN_EQUITY_TO_TRADE:
        logger.warning(f"Equity ${equity:.2f} below capital floor ${MIN_EQUITY_TO_TRADE:.2f}. Trading blocked.")
        return None

    # Gate 4: Check open positions
    open_positions = await get_open_positions(SYMBOL)
    if len(open_positions) > 0:
        logger.info(f"Position already open ({len(open_positions)}). Monitoring.")
        return None

    # Gate 5: Fetch data
    logger.info("Fetching market data...")
    daily_candles = await get_candles(SYMBOL, BIAS_TIMEFRAME, count=10)
    h1_candles = await get_candles(SYMBOL, STRUCTURE_TIMEFRAME, count=50)
    m15_candles = await get_candles(SYMBOL, ENTRY_TIMEFRAME, count=100)
    session_m15 = await get_session_candles(SYMBOL, ENTRY_TIMEFRAME, session)

    if any(df is None for df in [daily_candles, h1_candles, m15_candles]):
        logger.error("Failed to fetch candle data")
        return None

    if session_m15 is None or len(session_m15) < 4:
        logger.info("Not enough session candles. Waiting.")
        return None

    prices = await get_current_price(SYMBOL)
    if prices is None:
        return None
    bid, ask = prices
    current_price = (bid + ask) / 2

    # Load risk state for counter-trend detection
    risk_state = load_risk_state()
    risk_state = reset_session_counters(risk_state)
    
    # Gate 6: Confluence analysis (now 7-point)
    confluence = evaluate_confluence(
        daily_candles=daily_candles,
        h1_candles=h1_candles,
        m15_candles=m15_candles,
        session_candles_m15=session_m15,
        current_price=current_price,
        session_name=session,
        config={
            'fvg_min_pips': FVG_MIN_SIZE_PIPS,
            'liq_lookback': LIQ_SWEEP_LOOKBACK,
            'liq_threshold': LIQ_SWEEP_THRESHOLD_PIPS,
            'session_long_losses': risk_state.session_long_losses,
            'session_short_losses': risk_state.session_short_losses,
        }
    )

    logger.info(f"CONFLUENCE SCORE: {confluence.score}/{confluence.max_score} ({confluence.score/confluence.max_score*100:.0f}%)")
    logger.info(f"  Components:")
    logger.info(f"    • Daily Bias: {confluence.daily_bias.value}")
    logger.info(f"    • AMD Phase: {confluence.amd_phase.value}")
    logger.info(f"    • Fib Golden Zone: {'✓ YES' if confluence.fib_in_golden else '✗ NO'}")
    logger.info(f"    • FVG Present: {'✓ YES' if confluence.fvg_present else '✗ NO'}")
    logger.info(f"    • Liquidity Sweep: {'✓ YES' if confluence.liq_sweep else '✗ NO'}")
    logger.info(f"    • Structure Confirmed: {'✓ YES' if confluence.structure_confirmed else '✗ NO'}")
    logger.info(f"  Direction: {confluence.direction.value}")

    if confluence.score < MIN_CONFLUENCE_SCORE:
        logger.info(f"Score {confluence.score} < {MIN_CONFLUENCE_SCORE}. No A+ setup.")
        return None

    if confluence.direction == SetupDirection.NONE:
        logger.info("No clear direction. Passing.")
        return None

    direction_str = "LONG" if confluence.direction == SetupDirection.LONG else "SHORT"

    # Calculate entry price early (needed for zone filter)
    entry_price = ask if direction_str == "LONG" else bid

    # Gate 6b: Check if direction is blocked due to consecutive losses
    risk_state = load_risk_state()
    risk_state = reset_session_counters(risk_state)
    blocked, block_reason = is_direction_blocked(risk_state, direction_str)
    if blocked:
        logger.info(f"Direction blocked: {block_reason}")
        return None

    # Gate 6c: OPENCLAW 2.0 - STRICT CONFLUENCE (NO EXCEPTIONS)
    # Base: 5/7 | With Models: 6/9 (5 base + 1 OTE or Box)
    min_confluence = MIN_CONFLUENCE_SCORE  # 5/7 base minimum
    max_score_display = confluence.max_score
    
    # Check if in manual counter-trend mode
    is_counter_trend = confluence.details.get('counter_trend_mode', False)
    
    # Check if model-based entry is available (Model 3 or Model 4)
    has_model_entry = confluence.details.get('model_entry_price') is not None
    
    if is_counter_trend:
        # Manual override: Requires 6/7 confluence (higher bar)
        min_confluence = 6
        logger.info(f"MANUAL COUNTER-TREND: Requires {min_confluence}/{max_score_display} confluence")
    elif has_model_entry:
        # Model-based entry: Require 6/9 (includes OTE or Box point)
        min_confluence = 6
        entry_model = confluence.details.get('entry_model', 'UNKNOWN')
        logger.info(f"MODEL ENTRY ({entry_model}): Requires {min_confluence}/{max_score_display} confluence")
    else:
        # Standard entry: 5/7 minimum
        logger.info(f"STANDARD ENTRY: Requires {min_confluence}/7 confluence")
    
    if confluence.score < min_confluence:
        logger.info(f"Score {confluence.score} < {min_confluence} (required). NO TRADE.")
        return None

    # FIX 4: Higher confluence for 2nd+ session trade
    session_trades = risk_state.session_wins + risk_state.session_losses
    min_score_for_trade = 4 if session_trades == 0 else 5
    
    if confluence.score < min_score_for_trade:
        logger.info(f"❌ NO TRADE: Score {confluence.score} < {min_score_for_trade} (trade #{session_trades+1} needs {min_score_for_trade}+)")
        logger.info(f"   First trade: 4/7 minimum | Subsequent trades: 5/7 minimum")
        return None

    # Gate 6d: Check zone-based re-entry filter
    from risk_manager import is_in_reentry_zone
    in_zone, zone_reason = is_in_reentry_zone(entry_price, REENTRY_BUFFER_PIPS)
    if in_zone:
        logger.info(f"Zone filter: {zone_reason}")
        return None

    # Calculate ATR and BB metrics (needed for filters and SL)
    sl_pips = SL_PIPS_MIN  # Default minimum
    atr_pips = 0.0
    bb_width = 0.0
    
    if m15_candles is not None and len(m15_candles) >= ATR_PERIOD + 5:
        # Calculate True ATR
        highs = m15_candles['high'].tail(ATR_PERIOD + 1).values
        lows = m15_candles['low'].tail(ATR_PERIOD + 1).values
        closes = m15_candles['close'].tail(ATR_PERIOD + 1).values
        
        atr_values = []
        for i in range(1, len(highs)):
            tr1 = highs[i] - lows[i]
            tr2 = abs(highs[i] - closes[i-1])
            tr3 = abs(lows[i] - closes[i-1])
            atr_values.append(max(tr1, tr2, tr3))
        
        atr = sum(atr_values) / len(atr_values) if atr_values else 0
        atr_pips = atr / PIP_SIZE
        
        # Calculate BB width for chop filter
        if len(m15_candles) >= 20:
            sma = m15_candles['close'].tail(20).mean()
            std = m15_candles['close'].tail(20).std()
            upper = sma + (2 * std)
            lower = sma - (2 * std)
            bb_width = (upper - lower) / sma if sma > 0 else 0

    # Gate 6e: Market Regime Filter - Avoid low volatility chop
    if CHOP_FILTER_ENABLED and bb_width < CHOP_BB_WIDTH_THRESHOLD:
        logger.info(f"Market regime filter: BB width {bb_width:.4f} below chop threshold {CHOP_BB_WIDTH_THRESHOLD}")
        return None
    
    # Gate 6f: Check minimum ATR for trading
    if atr_pips < MIN_ATR_FOR_TRADING:
        logger.info(f"Low volatility filter: ATR {atr_pips:.1f} pips below minimum {MIN_ATR_FOR_TRADING}")
        return None

    # Gate 7: ATR-Based Dynamic Stop Loss
    if atr_pips > 0:
        # Calculate true ATR
        highs = m15_candles['high'].tail(ATR_PERIOD + 1).values
        lows = m15_candles['low'].tail(ATR_PERIOD + 1).values
        closes = m15_candles['close'].tail(ATR_PERIOD + 1).values
        
        atr_values = []
        for i in range(1, len(highs)):
            tr1 = highs[i] - lows[i]
            tr2 = abs(highs[i] - closes[i-1])
            tr3 = abs(lows[i] - closes[i-1])
            atr_values.append(max(tr1, tr2, tr3))
        
        atr = sum(atr_values) / len(atr_values) if atr_values else 0
        atr_pips = atr / PIP_SIZE
        
        # Dynamic SL: 1.2-1.8 ATR
        atr_multiplier = max(ATR_MULTIPLIER_MIN, min(ATR_MULTIPLIER_MAX, 1.5))  # Default 1.5x
        sl_pips = round(atr_pips * atr_multiplier)
        sl_pips = max(SL_PIPS_MIN, min(SL_PIPS_MAX, sl_pips))
        
        logger.info(f"ATR-Based SL: {atr_pips:.1f} pips ATR × {atr_multiplier} = {sl_pips} pips SL")

    size_result = calculate_position_size(equity=equity, risk_pct=RISK_PER_TRADE_PCT, sl_pips=sl_pips)
    lot_size = size_result.lot_size

    # Log risk warnings
    for warning in size_result.warnings:
        logger.warning(f"⚠️ {warning}")

    # Skip trade if actual risk exceeds max + 20% tolerance
    if size_result.actual_risk_pct > RISK_PER_TRADE_PCT * 1.2:  # 20% tolerance
        logger.warning(f"SKIP: Risk {size_result.actual_risk_pct:.1f}% exceeds max {RISK_PER_TRADE_PCT}%")
        return None

    # Use model-based SL/TP if available (Model 3 or Model 4)
    model_sl = confluence.details.get('model_stop_loss')
    if model_sl:
        sl_price = model_sl
        # Recalculate TP based on model SL for proper RR, factoring in spread physically
        risk_amount = abs(entry_price - sl_price) + (spread * PIP_SIZE)
        tp_distance = risk_amount * MIN_RR_RATIO
        if direction_str == "LONG":
            tp_price = entry_price + tp_distance
        else:
            tp_price = entry_price - tp_distance
        logger.info(f"Using MODEL-BASED SL: {sl_price} (from OTE/Box setup)")
    else:
        sl_price, tp_price = calculate_sl_tp(entry_price, direction_str, sl_pips, MIN_RR_RATIO, spread)

    logger.info(f"=== A+ SETUP ===")
    logger.info(f"  {direction_str} | Entry: {entry_price} | SL: {sl_price} | TP: {tp_price}")
    logger.info(f"  Lots: {lot_size} | Risk: ${size_result.actual_risk:.4f} "
                f"({size_result.actual_risk_pct}% actual vs {RISK_PER_TRADE_PCT}% intended) | SL: {sl_pips} pips | RR: 1:{MIN_RR_RATIO}")

    # Execute
    ticket = await place_order(SYMBOL, direction_str, lot_size, sl_price, tp_price, f"SMC_{session}_{confluence.score}")

    if ticket:
        logger.info(f"✅ ORDER PLACED — Ticket: {ticket}")
        
        # Save for zone-based re-entry filter
        from risk_manager import save_recent_trade
        save_recent_trade(entry_price, direction_str)

        # Track for outcome detection
        trade_info = {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'session': session,
            'direction': direction_str,
            'entry_price': entry_price,
            'sl_price': sl_price,
            'tp_price': tp_price,
            'lot_size': lot_size,
            'sl_pips': sl_pips,
            'confluence_score': int(confluence.score),
            'daily_bias': confluence.daily_bias.value,
            'amd_phase': confluence.amd_phase.value,
            'fib_golden': bool(confluence.fib_in_golden),
            'fvg': bool(confluence.fvg_present),
            'liq_sweep': bool(confluence.liq_sweep),
            'structure_confirmed': bool(confluence.structure_confirmed),
            'risk_amount': round(float(size_result.actual_risk), 4),
            'actual_risk_pct': float(size_result.actual_risk_pct),
            'ticket': str(ticket),
        }

        # Save for position monitoring
        save_active_trade(trade_info)

        # Update risk state with ticket tracking
        risk_state = load_risk_state()
        risk_state = add_open_ticket(risk_state, ticket)

        # Log to CSV
        log_trade({
            'timestamp': trade_info['timestamp'],
            'session': session,
            'direction': direction_str,
            'entry_price': entry_price,
            'sl_price': sl_price,
            'tp_price': tp_price,
            'lot_size': lot_size,
            'confluence_score': confluence.score,
            'daily_bias': confluence.daily_bias.value,
            'amd_phase': confluence.amd_phase.value,
            'fib_golden': confluence.fib_in_golden,
            'fvg': confluence.fvg_present,
            'liq_sweep': confluence.liq_sweep,
            'risk_amount': round(size_result.actual_risk, 4),
            'actual_risk_pct': size_result.actual_risk_pct,
            'risk_warnings': '; '.join(size_result.warnings) if size_result.warnings else '',
            'ticket': ticket,
        })

        # Telegram notification with POSITION SIZE TRANSPARENCY
        actual_risk_pct = (size_result.actual_risk / equity) * 100 if equity > 0 else 0
        risk_deviation = abs(actual_risk_pct - RISK_PER_TRADE_PCT)
        risk_warning = "⚠️ RISK DEVIATION" if risk_deviation > 0.2 else "✅ RISK ON TARGET"
        
        await send_telegram(
            f"🚀 <b>NEW TRADE</b>\n"
            f"Account Balance: ${equity:.2f}\n"
            f"Lot Size: {lot_size}\n"
            f"Stop Distance: {sl_pips} pips\n"
            f"Actual $ Risk: ${size_result.actual_risk:.2f}\n"
            f"Actual % Risk: {actual_risk_pct:.2f}% (Target: {RISK_PER_TRADE_PCT}%)\n"
            f"{risk_warning}\n"
            f"Direction: {direction_str}\n"
            f"Entry: {entry_price}\n"
            f"SL: {sl_price} | TP: {tp_price}\n"
            f"Confluence: {confluence.score}/{confluence.max_score}\n"
            f"Session: {session}\n"
            f"Ticket: {ticket}"
        )

        return ticket
    else:
        logger.error("❌ ORDER FAILED")
        await send_telegram("❌ <b>ORDER FAILED</b>\nCheck logs for details.")
        return None


# ============================================================
# MAIN LOOP
# ============================================================
async def run_bot():
    logger.info("=" * 60)
    logger.info("XAUUSD SMC BOT — Pepperstone via MetaApi")
    logger.info("Enhanced: Trailing SL | Breakeven | Trade Tracking | Telegram | Resilience")
    logger.info("=" * 60)

    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from connection_manager import AsyncConnectionManager
    from mt5_connector import check_connection_health

    async def connect_and_init():
        if not await connect_mt5():
            raise ConnectionError("Failed to connect to MT5")
        
        if hasattr(connect_and_init, 'notified'):
            logger.info("Running post-reconnect position verification...")
            await verify_positions_after_reconnect()
        
        account = await get_account_info()
        logger.info(f"Account: {account.get('login')} | Balance: ${account.get('balance', 0):.2f} | Leverage: 1:{account.get('leverage', 0)}")
        
        equity = account.get('equity', 5)
        projection = project_growth(equity, 10, 80)
        target = next((p for p in projection if p['capital'] >= 10000), None)
        if target:
            logger.info(f"$10k target: ~Week {target['week']} from ${equity:.2f}")

        risk_state = load_risk_state()
        risk_state = reset_weekly_counters(risk_state, equity)
        save_risk_state(risk_state)
        
        if not hasattr(connect_and_init, 'notified'):
            await send_telegram(
                f"🤖 <b>XAU BOT Started</b>\n"
                f"Balance: ${account.get('balance', 0):.2f}\n"
                f"Equity: ${equity:.2f}\n"
                f"Active Trades: {len(load_active_trades())}"
            )
            connect_and_init.notified = True

    loop_state = {
        'last_candle': None,
        'last_analysis_time': datetime.now(timezone.utc)
    }

    async def bot_iteration():
        minutes_since_analysis = (datetime.now(timezone.utc) - loop_state['last_analysis_time']).total_seconds() / 60
        if minutes_since_analysis > 20: 
            logger.critical(f"🚨 NO ANALYSIS FOR {minutes_since_analysis:.0f} MINUTES - Force restarting connection!")
            await send_telegram(f"🚨 <b>FORCE RESTART</b>\nNo analysis for {minutes_since_analysis:.0f}min\nBreaking reconnection loop...")
            loop_state['last_analysis_time'] = datetime.now(timezone.utc)
            raise ConnectionError("Analysis stalled") 

        if is_market_closed():
            logger.info("Market closed. Sleeping 5 minutes...")
            await asyncio.sleep(300)
            return

        await manage_open_positions()

        logger.info(f"=== Cycle Start: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} ===")
        
        m15 = await get_candles(SYMBOL, "15m", count=1)
        if m15 is not None and len(m15) > 0:
            current_candle = m15.iloc[-1]['time']
            if current_candle != loop_state['last_candle']:
                logger.info(f"New 15m candle detected: {current_candle}")
                await analyze_and_execute()
                loop_state['last_analysis_time'] = datetime.now(timezone.utc)
                loop_state['last_candle'] = current_candle
            else:
                logger.info("No new candle - waiting for next 15m close")
        else:
            logger.warning("Failed to fetch candle data")

        await asyncio.sleep(60)

    mgr = AsyncConnectionManager(
        name="xauusd_smc",
        connect_fn=connect_and_init,
        health_check_fn=check_connection_health,
        disconnect_fn=disconnect_mt5,
        log_path="logs/watchdog_xau.log",
        max_retries=20,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60
    )

    try:
        await mgr.run_with_resilience(bot_iteration)
    except KeyboardInterrupt:
        logger.info("\nStopped by user.")
        await send_telegram("⛔ <b>XAU BOT Stopped</b> (user interrupt)")
    except Exception as e:
        logger.error(f"Fatal error in run_bot: {e}")
    finally:
        await disconnect_mt5()


# ============================================================
# DRY RUN (enhanced)
# ============================================================
async def dry_run():
    logger.info("=== DRY RUN ===")
    if not await connect_mt5():
        return

    try:
        account = await get_account_info()
        logger.info(f"Account: {account}")

        # Weekend check
        if is_market_closed():
            logger.info("⚠️ Market is currently CLOSED (weekend/holiday)")

        session = get_current_session()
        prices = await get_current_price(SYMBOL)
        spread = await get_spread_pips(SYMBOL)
        if prices:
            logger.info(f"XAUUSD: Bid={prices[0]} Ask={prices[1]} | Spread: {spread} pips | Session: {session}")
            if spread > 5:
                logger.warning(f"Spread ({spread} pips) exceeds 5 pip limit — would skip in live mode")

        daily = await get_candles(SYMBOL, BIAS_TIMEFRAME, 10)
        h1 = await get_candles(SYMBOL, STRUCTURE_TIMEFRAME, 50)
        m15 = await get_candles(SYMBOL, ENTRY_TIMEFRAME, 100)
        session_m15 = await get_session_candles(SYMBOL, ENTRY_TIMEFRAME, session)

        if all(df is not None for df in [daily, h1, m15]) and session_m15 is not None:
            bid, ask = prices
            confluence = evaluate_confluence(
                daily, h1, m15, session_m15, (bid + ask) / 2, session,
                {'fvg_min_pips': FVG_MIN_SIZE_PIPS, 'liq_lookback': LIQ_SWEEP_LOOKBACK, 'liq_threshold': LIQ_SWEEP_THRESHOLD_PIPS}
            )

            logger.info(f"CONFLUENCE: {confluence.score}/{confluence.max_score}")
            for k, v in confluence.details.items():
                logger.info(f"  {k}: {v}")
            logger.info(f"  Direction: {confluence.direction.value}")
            logger.info(f"  A+ Setup: {'YES' if confluence.score >= MIN_CONFLUENCE_SCORE else 'NO'}")

            # Risk warnings
            if confluence.risk_warnings:
                for w in confluence.risk_warnings:
                    logger.warning(f"  ⚠️ {w}")

            if confluence.score >= MIN_CONFLUENCE_SCORE and confluence.direction != SetupDirection.NONE:
                equity = account.get('equity', 5)
                size_result = calculate_position_size(equity, RISK_PER_TRADE_PCT, 35)
                d = "LONG" if confluence.direction == SetupDirection.LONG else "SHORT"
                entry = ask if d == "LONG" else bid
                sl, tp = calculate_sl_tp(entry, d, 35, MIN_RR_RATIO)
                logger.info(f"WOULD TRADE: {d} {size_result.lot_size} lots @ {entry} | SL: {sl} | TP: {tp}")

                # Show risk warnings
                for w in size_result.warnings:
                    logger.warning(f"  ⚠️ {w}")
        else:
            logger.warning("Could not fetch all required candle data")

    finally:
        await disconnect_mt5()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--dry":
        asyncio.run(dry_run())
    else:
        asyncio.run(run_bot())
