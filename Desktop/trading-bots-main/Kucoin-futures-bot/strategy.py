"""
KuCoin Futures Strategy Engine
Bollinger Band Mean Reversion + RSI (LONG & SHORT)
"""
import numpy as np
import pandas as pd
import logging
from config import (
    BB_PERIOD, BB_STD, BB_WIDTH_SQUEEZE, BB_WIDTH_RANGE,
    RSI_PERIOD, RSI_LONG_STRONG, RSI_LONG_NORMAL, RSI_LONG_1H_MAX,
    RSI_SHORT_STRONG, RSI_SHORT_NORMAL, RSI_SHORT_1H_MIN,
    RSI_EXIT_LONG, RSI_EXIT_SHORT,
    EMA_FAST, EMA_SLOW, EMA_TREND, EMA_TREND_CANDLES,
    SCALP_ENABLED, SCALP_POSITION_PCT, SCALP_TP_PCT, SCALP_SL_PCT,
    SCALP_RSI_LONG, SCALP_RSI_SHORT, SQUEEZE_FALLBACK_HOURS,
)

logger = logging.getLogger("futures_bot")


# ============================================================
# TECHNICAL INDICATORS
# ============================================================
def calculate_rsi(prices: list, period: int = RSI_PERIOD) -> float:
    """Calculate RSI from price list."""
    if len(prices) < period + 1:
        return 50.0
    deltas = np.diff(prices)
    gains = np.where(deltas > 0, deltas, 0)
    losses = np.where(deltas < 0, -deltas, 0)

    avg_gain = np.mean(gains[-period:])
    avg_loss = np.mean(losses[-period:])

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def calculate_bollinger_bands(prices: list, period: int = BB_PERIOD, std: float = BB_STD) -> dict:
    """Calculate Bollinger Bands."""
    if len(prices) < period:
        return {"upper": 0, "middle": 0, "lower": 0, "width": 0}

    series = pd.Series(prices[-period:])
    middle = series.mean()
    std_dev = series.std()
    upper = middle + (std * std_dev)
    lower = middle - (std * std_dev)
    width = (upper - lower) / middle if middle > 0 else 0

    return {
        "upper": round(upper, 2),
        "middle": round(middle, 2),
        "lower": round(lower, 2),
        "width": round(width, 6),
    }


def calculate_ema(prices: list, period: int) -> float:
    """Calculate EMA."""
    if len(prices) < period:
        return 0.0
    series = pd.Series(prices)
    return round(series.ewm(span=period, adjust=False).mean().iloc[-1], 2)


def calculate_volume_avg(volumes: list, period: int = 20) -> float:
    """Calculate average volume."""
    if len(volumes) < period:
        return 0.0
    return np.mean(volumes[-period:])


# ============================================================
# MARKET REGIME
# ============================================================
def detect_regime(bb_width: float) -> str:
    """
    Detect market regime from BB width.
    Returns: SQUEEZE, RANGE, or TREND
    """
    if bb_width < BB_WIDTH_SQUEEZE:
        return "SQUEEZE"
    elif bb_width < BB_WIDTH_RANGE:
        return "RANGE"
    else:
        return "TREND"


# ============================================================
# SIGNAL GENERATION
# ============================================================
def generate_signal(
    close_prices_15m: list,
    close_prices_1h: list,
    volumes_15m: list,
    current_price: float,
    squeeze_duration_hours: float = 0,
) -> dict:
    """
    Generate trading signal based on BB + RSI + volume.
    Returns: {direction, strength, regime, reason, indicators, is_scalp}
    """
    result = {
        "direction": "NONE",
        "strength": "NONE",
        "regime": "UNKNOWN",
        "reason": "",
        "position_pct": 0,
        "indicators": {},
        "is_scalp": False,
    }

    if len(close_prices_15m) < BB_PERIOD + 5:
        result["reason"] = "Not enough 15m data"
        return result

    # Calculate indicators
    bb = calculate_bollinger_bands(close_prices_15m)
    rsi_15m = calculate_rsi(close_prices_15m)
    rsi_1h = calculate_rsi(close_prices_1h) if len(close_prices_1h) >= RSI_PERIOD + 1 else 50.0
    vol_avg = calculate_volume_avg(volumes_15m)
    current_vol = volumes_15m[-1] if volumes_15m else 0
    vol_ratio = current_vol / vol_avg if vol_avg > 0 else 0

    # EMAs for trend mode
    ema9 = calculate_ema(close_prices_15m, EMA_FAST)
    ema21 = calculate_ema(close_prices_15m, EMA_SLOW)
    ema200 = calculate_ema(close_prices_15m, EMA_TREND) if len(close_prices_15m) >= EMA_TREND else 0

    regime = detect_regime(bb["width"])

    result["regime"] = regime
    result["indicators"] = {
        "bb_upper": bb["upper"],
        "bb_middle": bb["middle"],
        "bb_lower": bb["lower"],
        "bb_width": bb["width"],
        "rsi_15m": round(rsi_15m, 1),
        "rsi_1h": round(rsi_1h, 1),
        "vol_ratio": round(vol_ratio, 2),
        "ema9": ema9,
        "ema21": ema21,
        "ema200": ema200,
        "price": current_price,
    }

    # ──── SQUEEZE MODE: Scalping after 6+ hours ────
    if regime == "SQUEEZE":
        # Check if we should enable scalping mode
        if SCALP_ENABLED and squeeze_duration_hours >= SQUEEZE_FALLBACK_HOURS:
            # MICRO SCALP MODE
            result["regime"] = "SCALP"
            result["is_scalp"] = True
            
            # Scalp LONG: RSI < 30
            if rsi_15m <= SCALP_RSI_LONG:
                result["direction"] = "LONG"
                result["strength"] = "SCALP"
                result["position_pct"] = SCALP_POSITION_PCT
                result["reason"] = f"SCALP LONG: RSI {rsi_15m:.1f} <= {SCALP_RSI_LONG} (Squeeze {squeeze_duration_hours:.1f}h)"
                return result
            
            # Scalp SHORT: RSI > 70
            elif rsi_15m >= SCALP_RSI_SHORT:
                result["direction"] = "SHORT"
                result["strength"] = "SCALP"
                result["position_pct"] = SCALP_POSITION_PCT
                result["reason"] = f"SCALP SHORT: RSI {rsi_15m:.1f} >= {SCALP_RSI_SHORT} (Squeeze {squeeze_duration_hours:.1f}h)"
                return result
            else:
                result["reason"] = f"SCALP MODE: RSI {rsi_15m:.1f} (need <{SCALP_RSI_LONG} or >{SCALP_RSI_SHORT}) | Squeeze {squeeze_duration_hours:.1f}h"
                return result
        else:
            result["reason"] = f"SQUEEZE ({squeeze_duration_hours:.1f}h) - Waiting for {SQUEEZE_FALLBACK_HOURS}h to enable scalping"
            return result

    # ──── RANGE MODE: Mean reversion ────
    if regime == "RANGE":
        # LONG signals
        if current_price <= bb["lower"]:
            if rsi_15m <= RSI_LONG_STRONG and vol_ratio >= 2.0:
                result["direction"] = "LONG"
                result["strength"] = "STRONG"
                result["position_pct"] = 1.00  # 100% for small accounts
                result["reason"] = f"STRONG LONG: RSI {rsi_15m:.1f} <= {RSI_LONG_STRONG}, Vol {vol_ratio:.1f}x, Price at lower BB"
            elif rsi_15m <= RSI_LONG_NORMAL and rsi_1h <= RSI_LONG_1H_MAX and vol_ratio >= 1.0:
                result["direction"] = "LONG"
                result["strength"] = "NORMAL"
                # Use higher position for extreme RSI (< 20) on small accounts
                if rsi_15m <= 20:
                    result["position_pct"] = 1.00  # 100% for extreme oversold (need min 1 contract)
                else:
                    result["position_pct"] = 1.00  # 100% for small accounts to meet min contract size
                result["reason"] = f"LONG: RSI {rsi_15m:.1f} <= {RSI_LONG_NORMAL}, 1H RSI {rsi_1h:.1f}, Vol {vol_ratio:.1f}x"

        # SHORT signals
        elif current_price >= bb["upper"]:
            if rsi_15m >= RSI_SHORT_STRONG and vol_ratio >= 2.0:
                result["direction"] = "SHORT"
                result["strength"] = "STRONG"
                result["position_pct"] = 1.00  # 100% for small accounts
                result["reason"] = f"STRONG SHORT: RSI {rsi_15m:.1f} >= {RSI_SHORT_STRONG}, Vol {vol_ratio:.1f}x, Price at upper BB"
            elif rsi_15m >= RSI_SHORT_NORMAL and rsi_1h >= RSI_SHORT_1H_MIN and vol_ratio >= 1.0:
                result["direction"] = "SHORT"
                result["strength"] = "NORMAL"
                result["position_pct"] = 1.00  # 100% for small accounts
                result["reason"] = f"SHORT: RSI {rsi_15m:.1f} >= {RSI_SHORT_NORMAL}, 1H RSI {rsi_1h:.1f}, Vol {vol_ratio:.1f}x"

        if result["direction"] == "NONE":
            result["reason"] = f"RANGE: No signal (RSI {rsi_15m:.1f}, Price vs BB: {_price_bb_position(current_price, bb)})"

    # ──── TREND MODE: Follow trend ────
    elif regime == "TREND":
        # Check EMA alignment for trend direction
        if ema9 > ema21 and current_price > ema200 and ema200 > 0:
            # Check sustained trend (EMA9 > EMA21 for N candles)
            result["direction"] = "LONG"
            result["strength"] = "NORMAL"
            result["position_pct"] = 1.00  # 100% for small accounts
            result["reason"] = f"TREND LONG: EMA9 {ema9} > EMA21 {ema21}, Price > EMA200 {ema200}"
        elif ema9 < ema21 and current_price < ema200 and ema200 > 0:
            result["direction"] = "SHORT"
            result["strength"] = "NORMAL"
            result["position_pct"] = 1.00  # 100% for small accounts
            result["reason"] = f"TREND SHORT: EMA9 {ema9} < EMA21 {ema21}, Price < EMA200 {ema200}"
        else:
            result["reason"] = f"TREND: No clear direction (EMA9 {ema9}, EMA21 {ema21}, EMA200 {ema200})"

    return result


# ============================================================
# EXIT SIGNAL
# ============================================================
def check_exit_signal(
    direction: str,
    entry_price: float,
    current_price: float,
    peak_price: float,
    close_prices_15m: list,
    is_scalp: bool = False,
) -> dict:
    """
    Check if position should be exited.
    Returns: {exit: bool, reason: str, exit_type: str}
    """
    result = {"exit": False, "reason": "", "exit_type": "NONE"}

    bb = calculate_bollinger_bands(close_prices_15m)
    rsi_15m = calculate_rsi(close_prices_15m)

    # SCALPING MODE EXITS (tight SL/TP)
    if is_scalp:
        if direction == "LONG":
            # Scalp TP: 0.15%
            tp_price = entry_price * (1 + SCALP_TP_PCT)
            if current_price >= tp_price:
                return {"exit": True, "reason": f"SCALP TP: {current_price:.2f} >= {tp_price:.2f} (+{SCALP_TP_PCT*100:.2f}%)", "exit_type": "SCALP_TP"}
            
            # Scalp SL: 0.2%
            sl_price = entry_price * (1 - SCALP_SL_PCT)
            if current_price <= sl_price:
                return {"exit": True, "reason": f"SCALP SL: {current_price:.2f} <= {sl_price:.2f} (-{SCALP_SL_PCT*100:.2f}%)", "exit_type": "SCALP_SL"}
            
            # RSI reversal exit
            if rsi_15m >= 60:
                return {"exit": True, "reason": f"SCALP RSI EXIT: {rsi_15m:.1f} >= 60", "exit_type": "SCALP_RSI"}
        
        elif direction == "SHORT":
            # Scalp TP: 0.15%
            tp_price = entry_price * (1 - SCALP_TP_PCT)
            if current_price <= tp_price:
                return {"exit": True, "reason": f"SCALP TP: {current_price:.2f} <= {tp_price:.2f} (+{SCALP_TP_PCT*100:.2f}%)", "exit_type": "SCALP_TP"}
            
            # Scalp SL: 0.2%
            sl_price = entry_price * (1 + SCALP_SL_PCT)
            if current_price >= sl_price:
                return {"exit": True, "reason": f"SCALP SL: {current_price:.2f} >= {sl_price:.2f} (-{SCALP_SL_PCT*100:.2f}%)", "exit_type": "SCALP_SL"}
            
            # RSI reversal exit
            if rsi_15m <= 40:
                return {"exit": True, "reason": f"SCALP RSI EXIT: {rsi_15m:.1f} <= 40", "exit_type": "SCALP_RSI"}
        
        return result  # Continue holding scalp position

    if direction == "LONG":
        # Hard stop loss
        sl_price = entry_price * (1 - 0.01)  # 1% SL
        if current_price <= sl_price:
            return {"exit": True, "reason": f"HARD SL: {current_price:.2f} <= {sl_price:.2f}", "exit_type": "STOP_LOSS"}

        # RSI overbought exit
        if rsi_15m >= RSI_EXIT_LONG:
            return {"exit": True, "reason": f"RSI EXIT: {rsi_15m:.1f} >= {RSI_EXIT_LONG}", "exit_type": "RSI_EXIT"}

        # Trailing stop from peak
        if peak_price > 0:
            trail_pct = 0.004  # 0.4%
            trail_price = peak_price * (1 - trail_pct)
            if current_price <= trail_price:
                return {"exit": True, "reason": f"TRAILING STOP: {current_price:.2f} <= {trail_price:.2f} (peak {peak_price:.2f})", "exit_type": "TRAILING_STOP"}

        # Partial exit at middle BB
        if current_price >= bb["middle"] and entry_price < bb["middle"]:
            return {"exit": True, "reason": f"PARTIAL: Price at middle BB {bb['middle']:.2f}", "exit_type": "PARTIAL_TP"}

        # Full TP at upper BB
        if current_price >= bb["upper"]:
            return {"exit": True, "reason": f"FULL TP: Price at upper BB {bb['upper']:.2f}", "exit_type": "FULL_TP"}

    elif direction == "SHORT":
        # Hard stop loss
        sl_price = entry_price * (1 + 0.01)  # 1% SL
        if current_price >= sl_price:
            return {"exit": True, "reason": f"HARD SL: {current_price:.2f} >= {sl_price:.2f}", "exit_type": "STOP_LOSS"}

        # RSI oversold exit
        if rsi_15m <= RSI_EXIT_SHORT:
            return {"exit": True, "reason": f"RSI EXIT: {rsi_15m:.1f} <= {RSI_EXIT_SHORT}", "exit_type": "RSI_EXIT"}

        # Trailing stop from trough
        if peak_price > 0:
            trail_pct = 0.004  # 0.4%
            trail_price = peak_price * (1 + trail_pct)
            if current_price >= trail_price:
                return {"exit": True, "reason": f"TRAILING STOP: {current_price:.2f} >= {trail_price:.2f} (trough {peak_price:.2f})", "exit_type": "TRAILING_STOP"}

        # Partial exit at middle BB
        if current_price <= bb["middle"] and entry_price > bb["middle"]:
            return {"exit": True, "reason": f"PARTIAL: Price at middle BB {bb['middle']:.2f}", "exit_type": "PARTIAL_TP"}

        # Full TP at lower BB
        if current_price <= bb["lower"]:
            return {"exit": True, "reason": f"FULL TP: Price at lower BB {bb['lower']:.2f}", "exit_type": "FULL_TP"}

    return result


def _price_bb_position(price: float, bb: dict) -> str:
    """Helper to describe price position vs BB."""
    if price >= bb["upper"]:
        return "ABOVE upper"
    elif price <= bb["lower"]:
        return "BELOW lower"
    elif price >= bb["middle"]:
        return "above middle"
    else:
        return "below middle"
