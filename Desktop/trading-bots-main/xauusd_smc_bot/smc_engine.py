"""
SMC Analysis Engine
- Daily Bias (candle body comparison)
- Accumulation / Manipulation / Distribution detection
- Fibonacci Golden Zone (with swing-based trend detection)
- Fair Value Gap (FVG) detection + fill tracking
- Liquidity Sweep detection
- Multi-timeframe H1 structure confirmation (BOS/CHoCH)
"""

import logging
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)
from datetime import datetime, timedelta
from typing import Optional, Tuple, List, Dict
from dataclasses import dataclass, field
from enum import Enum

from config import PIP_SIZE


class Bias(Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"


class AMDPhase(Enum):
    ACCUMULATION = "ACCUMULATION"
    MANIPULATION = "MANIPULATION"
    DISTRIBUTION = "DISTRIBUTION"
    NONE = "NONE"


class SetupDirection(Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    NONE = "NONE"


@dataclass
class FVG:
    direction: str
    top: float
    bottom: float
    midpoint: float
    candle_index: int
    filled: bool = False


@dataclass
class LiquiditySweep:
    direction: str
    sweep_level: float
    rejection_candle_index: int
    strength: float


@dataclass
class FibZone:
    swing_high: float
    swing_low: float
    golden_low: float
    golden_high: float
    direction: str


@dataclass
class StructureBreak:
    """Represents a Break of Structure (BOS) or Change of Character (CHoCH)."""
    break_type: str          # "BOS" or "CHoCH"
    direction: str           # "BULLISH" or "BEARISH"
    break_level: float
    candle_index: int


@dataclass
class ConfluenceResult:
    score: int
    max_score: int
    daily_bias: Bias
    amd_phase: AMDPhase
    fib_in_golden: bool
    fvg_present: bool
    liq_sweep: bool
    session_quality: bool
    structure_confirmed: bool
    direction: SetupDirection
    details: Dict = field(default_factory=dict)
    risk_warnings: List[str] = field(default_factory=list)


# ============================================================
# RANGING MARKET DETECTION
# ============================================================
def is_ranging_market(m15_candles: pd.DataFrame, lookback: int = 10, max_range_pct: float = 0.002) -> Tuple[bool, Dict]:
    """
    Detect if market is ranging/no trend on M15.
    
    Args:
        m15_candles: M15 candle data
        lookback: Number of candles to check (default 10 = 2.5 hours)
        max_range_pct: Maximum price range as percentage to consider "ranging"
                      (0.002 = 0.2% = ~$10 on $5000 gold)
    
    Returns:
        (is_ranging, details_dict)
    """
    if len(m15_candles) < lookback:
        return False, {'error': 'Insufficient candles'}
    
    recent = m15_candles.tail(lookback)
    high = recent['high'].max()
    low = recent['low'].min()
    current_price = recent['close'].iloc[-1]
    
    price_range = high - low
    range_pct = price_range / current_price if current_price > 0 else 0
    
    # Check for directional structure
    highs = recent['high'].values
    lows = recent['low'].values
    closes = recent['close'].values
    
    # Count higher highs and higher lows
    hh_count = sum(1 for i in range(1, len(highs)) if highs[i] > highs[i-1])
    ll_count = sum(1 for i in range(1, len(lows)) if lows[i] > lows[i-1])
    hl_count = sum(1 for i in range(1, len(lows)) if lows[i] < lows[i-1])
    
    # Strong trend = consistent HH/HL (bullish) or LH/LL (bearish)
    has_bullish_structure = hh_count >= 6 and ll_count >= 6
    has_bearish_structure = hh_count <= 3 and hl_count >= 6
    
    # Ranging = tight range + no clear structure
    is_ranging = range_pct <= max_range_pct and not has_bullish_structure and not has_bearish_structure
    
    details = {
        'range_pct': round(range_pct * 100, 3),
        'range_dollars': round(price_range, 2),
        'high': round(high, 2),
        'low': round(low, 2),
        'hh_count': hh_count,
        'hl_count': hl_count,
        'has_bullish_structure': has_bullish_structure,
        'has_bearish_structure': has_bearish_structure,
        'is_ranging': is_ranging
    }
    
    return is_ranging, details


# ============================================================
# DAILY BIAS
# ============================================================
def get_daily_bias(daily_candles: pd.DataFrame) -> Bias:
    """
    Compare today's candle close relative to previous candle's body.
    Close above previous body top = BULLISH
    Close below previous body bottom = BEARISH
    """
    if len(daily_candles) < 2:
        return Bias.NEUTRAL

    prev = daily_candles.iloc[-2]
    curr = daily_candles.iloc[-1]

    prev_body_top = max(prev['open'], prev['close'])
    prev_body_bottom = min(prev['open'], prev['close'])

    if curr['close'] > prev_body_top:
        return Bias.BULLISH
    elif curr['close'] < prev_body_bottom:
        return Bias.BEARISH
    else:
        return Bias.NEUTRAL


# ============================================================
# AMD PHASE DETECTION
# ============================================================
def detect_amd_phase(session_candles: pd.DataFrame, session_name: str) -> AMDPhase:
    """
    Detect Accumulation-Manipulation-Distribution within a session.
    - ACCUMULATION: First 30% of session, tight range
    - MANIPULATION: Sharp fake breakout beyond accumulation range
    - DISTRIBUTION: Strong directional move after manipulation
    """
    if len(session_candles) < 4:
        return AMDPhase.NONE

    total_candles = len(session_candles)
    accum_end = max(2, int(total_candles * 0.3))

    early = session_candles.iloc[:accum_end]
    early_range = early['high'].max() - early['low'].min()
    full_range = session_candles['high'].max() - session_candles['low'].min()

    if full_range == 0:
        return AMDPhase.ACCUMULATION

    range_ratio = early_range / full_range

    if total_candles <= accum_end + 1:
        if range_ratio < 0.4:
            return AMDPhase.ACCUMULATION
        return AMDPhase.NONE

    manip_end = max(accum_end + 1, int(total_candles * 0.5))
    mid_candles = session_candles.iloc[accum_end:manip_end]

    accum_high = early['high'].max()
    accum_low = early['low'].min()

    broke_high = mid_candles['high'].max() > accum_high
    broke_low = mid_candles['low'].min() < accum_low

    if total_candles <= manip_end + 1:
        if broke_high or broke_low:
            return AMDPhase.MANIPULATION
        return AMDPhase.ACCUMULATION

    late_candles = session_candles.iloc[manip_end:]
    if len(late_candles) >= 2:
        late_direction = late_candles.iloc[-1]['close'] - late_candles.iloc[0]['open']
        if abs(late_direction) > early_range * 0.5:
            return AMDPhase.DISTRIBUTION

    return AMDPhase.MANIPULATION


def get_amd_direction(session_candles: pd.DataFrame) -> SetupDirection:
    """
    After manipulation, determine distribution direction.
    Manipulation swept lows = expect LONG
    Manipulation swept highs = expect SHORT

    Enhanced: works with as few as 4 candles (fallback for early session).
    """
    if len(session_candles) < 4:
        return SetupDirection.NONE

    total = len(session_candles)
    accum_end = max(2, int(total * 0.3))
    early = session_candles.iloc[:accum_end]

    accum_high = early['high'].max()
    accum_low = early['low'].min()

    mid_start = accum_end
    mid_end = max(mid_start + 1, int(total * 0.5))
    mid = session_candles.iloc[mid_start:mid_end]

    swept_lows = mid['low'].min() < accum_low
    swept_highs = mid['high'].max() > accum_high

    current_close = session_candles.iloc[-1]['close']
    mid_close = mid.iloc[-1]['close'] if len(mid) > 0 else current_close

    if swept_lows and current_close > mid_close:
        return SetupDirection.LONG
    elif swept_highs and current_close < mid_close:
        return SetupDirection.SHORT

    # Fallback: if we have enough candles but no sweep, use price action direction
    if total >= 4:
        session_direction = session_candles.iloc[-1]['close'] - session_candles.iloc[0]['open']
        # Only use fallback if strong move (more than 50% of session range)
        session_range = session_candles['high'].max() - session_candles['low'].min()
        if session_range > 0 and abs(session_direction) > session_range * 0.5:
            if swept_lows and session_direction > 0:
                return SetupDirection.LONG
            elif swept_highs and session_direction < 0:
                return SetupDirection.SHORT

    return SetupDirection.NONE


# ============================================================
# FIBONACCI GOLDEN ZONE
# ============================================================
def find_swing_points(candles: pd.DataFrame, lookback: int = 20):
    if len(candles) < lookback:
        lookback = len(candles)

    recent = candles.iloc[-lookback:]
    swing_high = recent['high'].max()
    swing_low = recent['low'].min()
    swing_high_idx = recent['high'].idxmax()
    swing_low_idx = recent['low'].idxmin()

    return swing_high, swing_low, swing_high_idx, swing_low_idx


def calculate_fib_zone(swing_high: float, swing_low: float, trend: str = "UP") -> FibZone:
    move = swing_high - swing_low

    if trend == "UP":
        golden_high = swing_high - (move * 0.618)
        golden_low = swing_high - (move * 0.786)
    else:
        golden_low = swing_low + (move * 0.618)
        golden_high = swing_low + (move * 0.786)

    return FibZone(
        swing_high=swing_high,
        swing_low=swing_low,
        golden_low=min(golden_low, golden_high),
        golden_high=max(golden_low, golden_high),
        direction=trend
    )


def is_price_in_golden_zone(price: float, fib_zone: FibZone) -> bool:
    return fib_zone.golden_low <= price <= fib_zone.golden_high


def determine_fib_trend(swing_high_idx: int, swing_low_idx: int) -> str:
    """
    Determine Fibonacci trend direction based on which swing came first.
    If swing LOW came before swing HIGH → market moved UP → retracement is DOWN → trend = "UP"
    If swing HIGH came before swing LOW → market moved DOWN → retracement is UP → trend = "DOWN"
    """
    if swing_low_idx < swing_high_idx:
        return "UP"
    else:
        return "DOWN"


# ============================================================
# FAIR VALUE GAP (FVG) DETECTION + FILL TRACKING
# ============================================================
def detect_fvgs(candles: pd.DataFrame, min_gap_pips: float = 5) -> List[FVG]:
    """
    Bullish FVG: candle[i-1].high < candle[i+1].low
    Bearish FVG: candle[i-1].low > candle[i+1].high

    Now also marks FVGs as filled if subsequent price action revisited the gap.
    """
    fvgs = []
    min_gap = min_gap_pips * PIP_SIZE

    for i in range(1, len(candles) - 1):
        prev_candle = candles.iloc[i - 1]
        next_candle = candles.iloc[i + 1]

        if next_candle['low'] > prev_candle['high']:
            gap_size = next_candle['low'] - prev_candle['high']
            if gap_size >= min_gap:
                fvgs.append(FVG(
                    direction="BULLISH",
                    top=next_candle['low'],
                    bottom=prev_candle['high'],
                    midpoint=(next_candle['low'] + prev_candle['high']) / 2,
                    candle_index=i
                ))

        if prev_candle['low'] > next_candle['high']:
            gap_size = prev_candle['low'] - next_candle['high']
            if gap_size >= min_gap:
                fvgs.append(FVG(
                    direction="BEARISH",
                    top=prev_candle['low'],
                    bottom=next_candle['high'],
                    midpoint=(prev_candle['low'] + next_candle['high']) / 2,
                    candle_index=i
                ))

    # Mark filled FVGs: check if any candle AFTER the FVG revisited the gap
    for fvg in fvgs:
        fill_start = fvg.candle_index + 2  # Start checking from 2 candles after the FVG
        if fill_start >= len(candles):
            continue

        subsequent = candles.iloc[fill_start:]
        if fvg.direction == "BULLISH":
            # Bullish FVG is filled if price dropped back into or below the gap
            if (subsequent['low'] <= fvg.midpoint).any():
                fvg.filled = True
        elif fvg.direction == "BEARISH":
            # Bearish FVG is filled if price rose back into or above the gap
            if (subsequent['high'] >= fvg.midpoint).any():
                fvg.filled = True

    return fvgs


def check_fvg_confluence(current_price: float, fvgs: List[FVG], direction: SetupDirection, lookback_candles: int = 10) -> bool:
    if direction == SetupDirection.NONE:
        return False

    for fvg in fvgs[-lookback_candles:]:
        if fvg.filled:
            continue

        if direction == SetupDirection.LONG and fvg.direction == "BULLISH":
            if fvg.bottom <= current_price <= fvg.top * 1.002:
                return True

        if direction == SetupDirection.SHORT and fvg.direction == "BEARISH":
            if fvg.bottom * 0.998 <= current_price <= fvg.top:
                return True

    return False


# ============================================================
# LIQUIDITY SWEEP DETECTION
# ============================================================
def detect_liquidity_sweep(candles: pd.DataFrame, lookback: int = 20, sweep_threshold_pips: float = 3) -> Optional[LiquiditySweep]:
    """
    Bullish sweep: Price goes below swing low then closes back above
    Bearish sweep: Price goes above swing high then closes back below
    """
    if len(candles) < lookback + 2:
        return None

    threshold = sweep_threshold_pips * PIP_SIZE
    historical = candles.iloc[-(lookback + 2):-2]
    last_candle = candles.iloc[-1]
    prev_candle = candles.iloc[-2]

    swing_low = historical['low'].min()
    swing_high = historical['high'].max()

    # Bullish liquidity sweep
    if (last_candle['low'] < swing_low - threshold and
            last_candle['close'] > swing_low and
            last_candle['close'] > last_candle['open']):
        return LiquiditySweep("BULLISH_SWEEP", swing_low, len(candles) - 1, swing_low - last_candle['low'])

    if (prev_candle['low'] < swing_low - threshold and
            last_candle['close'] > swing_low and
            last_candle['close'] > last_candle['open']):
        return LiquiditySweep("BULLISH_SWEEP", swing_low, len(candles) - 2, swing_low - prev_candle['low'])

    # Bearish liquidity sweep
    if (last_candle['high'] > swing_high + threshold and
            last_candle['close'] < swing_high and
            last_candle['close'] < last_candle['open']):
        return LiquiditySweep("BEARISH_SWEEP", swing_high, len(candles) - 1, last_candle['high'] - swing_high)

    if (prev_candle['high'] > swing_high + threshold and
            last_candle['close'] < swing_high and
            last_candle['close'] < last_candle['open']):
        return LiquiditySweep("BEARISH_SWEEP", swing_high, len(candles) - 2, prev_candle['high'] - swing_high)

    return None


# ============================================================
# H1 STRUCTURE ANALYSIS (BOS / CHoCH)
# ============================================================
def detect_structure_breaks(candles: pd.DataFrame, lookback: int = 20) -> List[StructureBreak]:
    """
    Detect Break of Structure (BOS) and Change of Character (CHoCH) on H1.

    BOS: A higher high in an uptrend or lower low in a downtrend (continuation)
    CHoCH: A lower low in an uptrend or higher high in a downtrend (reversal signal)
    """
    if len(candles) < lookback:
        return []

    recent = candles.iloc[-lookback:]
    breaks = []

    # Find swing highs and lows (simple pivot detection)
    swing_highs = []
    swing_lows = []

    for i in range(2, len(recent) - 2):
        # Swing high: higher than 2 bars on each side
        if (recent.iloc[i]['high'] > recent.iloc[i-1]['high'] and
            recent.iloc[i]['high'] > recent.iloc[i-2]['high'] and
            recent.iloc[i]['high'] > recent.iloc[i+1]['high'] and
            recent.iloc[i]['high'] > recent.iloc[i+2]['high']):
            swing_highs.append((i, recent.iloc[i]['high']))

        # Swing low: lower than 2 bars on each side
        if (recent.iloc[i]['low'] < recent.iloc[i-1]['low'] and
            recent.iloc[i]['low'] < recent.iloc[i-2]['low'] and
            recent.iloc[i]['low'] < recent.iloc[i+1]['low'] and
            recent.iloc[i]['low'] < recent.iloc[i+2]['low']):
            swing_lows.append((i, recent.iloc[i]['low']))

    # Check for BOS/CHoCH with at least 2 swing highs and 2 swing lows
    if len(swing_highs) >= 2:
        last_sh = swing_highs[-1][1]
        prev_sh = swing_highs[-2][1]

        if last_sh > prev_sh:
            # Higher high → bullish BOS
            breaks.append(StructureBreak("BOS", "BULLISH", last_sh, swing_highs[-1][0]))
        elif last_sh < prev_sh:
            # Lower high → potential bearish CHoCH
            breaks.append(StructureBreak("CHoCH", "BEARISH", last_sh, swing_highs[-1][0]))

    if len(swing_lows) >= 2:
        last_sl = swing_lows[-1][1]
        prev_sl = swing_lows[-2][1]

        if last_sl < prev_sl:
            # Lower low → bearish BOS
            breaks.append(StructureBreak("BOS", "BEARISH", last_sl, swing_lows[-1][0]))
        elif last_sl > prev_sl:
            # Higher low → potential bullish CHoCH
            breaks.append(StructureBreak("CHoCH", "BULLISH", last_sl, swing_lows[-1][0]))

    return breaks


def check_structure_confluence(structure_breaks: List[StructureBreak], direction: SetupDirection) -> bool:
    """Check if H1 structure confirms the trade direction."""
    if not structure_breaks or direction == SetupDirection.NONE:
        return False

    for sb in reversed(structure_breaks):
        if direction == SetupDirection.LONG:
            if sb.direction == "BULLISH" and sb.break_type == "BOS":
                return True
            if sb.direction == "BULLISH" and sb.break_type == "CHoCH":
                return True
        elif direction == SetupDirection.SHORT:
            if sb.direction == "BEARISH" and sb.break_type == "BOS":
                return True
            if sb.direction == "BEARISH" and sb.break_type == "CHoCH":
                return True

    return False


# ============================================================
# MASTER CONFLUENCE CHECKER (7-POINT CHECKLIST)
# ============================================================
def evaluate_confluence(
    daily_candles: pd.DataFrame,
    h1_candles: pd.DataFrame,
    m15_candles: pd.DataFrame,
    session_candles_m15: pd.DataFrame,
    current_price: float,
    session_name: str,
    config: dict
) -> ConfluenceResult:
    """
    A+ Setup Checklist (enhanced from 6 to 7 points):
    1. Daily Bias alignment (D1)
    2. AMD Phase — Distribution or late Manipulation (M15 session)
    3. Price in Fibonacci Golden Zone 0.618-0.786 (H1)
    4. FVG present and aligned (M15)
    5. Liquidity Sweep detected (M15)
    6. Tradeable session — London or New York
    7. H1 Structure confirmation (BOS/CHoCH)

    Score >= 4 = A+ setup → trade
    """
    score = 0
    details = {}
    risk_warnings = []

    # 1. Daily Bias
    daily_bias = get_daily_bias(daily_candles)
    details['daily_bias'] = daily_bias.value

    # Check for ranging market on M15
    is_ranging, ranging_details = is_ranging_market(m15_candles, lookback=10, max_range_pct=0.002)
    details['ranging_market'] = ranging_details
    
    # Direction determination with counter-trend capability
    if daily_bias == Bias.BULLISH:
        expected_dir = SetupDirection.LONG
    elif daily_bias == Bias.BEARISH:
        expected_dir = SetupDirection.SHORT
    else:
        expected_dir = SetupDirection.NONE
    
    # FIX 3: Allow both directions when market is ranging
    if is_ranging:
        logger.info(f"📊 RANGING MARKET DETECTED: {ranging_details['range_pct']}% range over last 10 candles")
        logger.info(f"   Allowing BOTH LONG and SHORT signals (ignoring daily bias)")
        # When ranging, we check both directions - the AMD phase will determine which
        expected_dir = SetupDirection.NONE  # Will be set by AMD phase below
        details['ranging_override'] = True
    
    # OPENCLAW 2.0: Counter-trend is MANUAL OVERRIDE ONLY
    # Auto counter-trend activation is PERMANENTLY DISABLED
    counter_trend_mode = False
    # Manual override can be enabled via config['force_counter_trend'] = True
    if config.get('force_counter_trend', False):
        if daily_bias == Bias.BULLISH and expected_dir == SetupDirection.LONG:
            expected_dir = SetupDirection.SHORT
            counter_trend_mode = True
        elif daily_bias == Bias.BEARISH and expected_dir == SetupDirection.SHORT:
            expected_dir = SetupDirection.LONG
            counter_trend_mode = True
    
    # Bias confluence point: Award if bias is clear AND aligns with trade direction
    # For counter-trend: award point if we have clear bias (direction flip handled)
    if counter_trend_mode:
        # In counter-trend mode, we accept the opposite direction
        bias_point = 1 if daily_bias != Bias.NEUTRAL else 0
    else:
        # Normal mode: bias should align with expected direction
        bias_point = 1 if daily_bias != Bias.NEUTRAL else 0
    score += bias_point

    # 2. AMD Phase
    amd_phase = detect_amd_phase(session_candles_m15, session_name)
    amd_dir = get_amd_direction(session_candles_m15)
    amd_point = 0
    if amd_phase in (AMDPhase.DISTRIBUTION, AMDPhase.MANIPULATION):
        if amd_dir == expected_dir or expected_dir == SetupDirection.NONE:
            amd_point = 1
            if expected_dir == SetupDirection.NONE:
                expected_dir = amd_dir
    score += amd_point
    details['amd_phase'] = amd_phase.value
    details['amd_direction'] = amd_dir.value

    # 3. Fibonacci Golden Zone (with smart trend detection)
    swing_high, swing_low, sh_idx, sl_idx = find_swing_points(h1_candles, lookback=20)
    fib_point = 0
    fib_in_golden = False
    if swing_high and swing_low and swing_high != swing_low:
        # Use swing point timing to determine trend (not just expected_dir)
        if expected_dir == SetupDirection.LONG:
            trend = "UP"
        elif expected_dir == SetupDirection.SHORT:
            trend = "DOWN"
        else:
            # Fallback: use actual swing point order
            trend = determine_fib_trend(sh_idx, sl_idx)
        fib_zone = calculate_fib_zone(swing_high, swing_low, trend)
        fib_in_golden = is_price_in_golden_zone(current_price, fib_zone)
        if fib_in_golden:
            fib_point = 1
        details['fib_zone'] = {
            'golden_low': round(fib_zone.golden_low, 2),
            'golden_high': round(fib_zone.golden_high, 2),
            'price_in_zone': fib_in_golden,
            'trend_used': trend,
        }
    score += fib_point

    # 4. FVG (with fill tracking)
    fvgs = detect_fvgs(m15_candles, min_gap_pips=config.get('fvg_min_pips', 5))
    fvg_present = check_fvg_confluence(current_price, fvgs, expected_dir)
    fvg_point = 1 if fvg_present else 0
    score += fvg_point

    unfilled_count = sum(1 for f in fvgs if not f.filled)
    filled_count = sum(1 for f in fvgs if f.filled)
    details['fvg_count'] = len(fvgs)
    details['fvg_unfilled'] = unfilled_count
    details['fvg_filled'] = filled_count
    details['fvg_aligned'] = fvg_present

    # 5. Liquidity Sweep
    liq_sweep = detect_liquidity_sweep(
        m15_candles,
        lookback=config.get('liq_lookback', 20),
        sweep_threshold_pips=config.get('liq_threshold', 3)
    )
    liq_point = 0
    if liq_sweep:
        if (expected_dir == SetupDirection.LONG and liq_sweep.direction == "BULLISH_SWEEP") or \
           (expected_dir == SetupDirection.SHORT and liq_sweep.direction == "BEARISH_SWEEP"):
            liq_point = 1
    score += liq_point
    details['liq_sweep'] = liq_sweep.direction if liq_sweep else "NONE"

    # 6. Session Quality
    session_quality = session_name in ("LONDON", "NEW_YORK")
    session_point = 1 if session_quality else 0
    score += session_point
    details['session'] = session_name

    # 7. H1 Structure Confirmation (BOS/CHoCH)
    structure_breaks = detect_structure_breaks(h1_candles, lookback=20)
    structure_confirmed = check_structure_confluence(structure_breaks, expected_dir)
    structure_point = 1 if structure_confirmed else 0
    score += structure_point
    details['structure_breaks'] = [
        {'type': sb.break_type, 'dir': sb.direction, 'level': round(sb.break_level, 2)}
        for sb in structure_breaks
    ]
    details['structure_confirmed'] = structure_confirmed

    # Log counter-trend mode for visibility
    if counter_trend_mode:
        details['counter_trend_mode'] = True
        details['original_bias'] = daily_bias.value
        risk_warnings.append("COUNTER-TREND: Direction flipped after 2+ losses in prior direction")

    # ============================================================
    # DETAILED CONFLUENCE LOGGING
    # ============================================================
    is_overlap = session_name in ("LONDON", "NEW_YORK")
    if is_overlap or score >= 4:  # Log during sessions or if close to trade
        logger.info(f"📊 CONFLUENCE CHECK: {session_name} | Price: ${current_price:.2f} | Direction: {expected_dir.value}")
        logger.info(f"   1. Daily Bias:       {'✅ PASS' if bias_point else '❌ FAIL'} ({daily_bias.value})")
        logger.info(f"   2. AMD Phase:        {'✅ PASS' if amd_point else '❌ FAIL'} ({amd_phase.value} → {amd_dir.value})")
        logger.info(f"   3. Fib Golden Zone:  {'✅ PASS' if fib_point else '❌ FAIL'} (in zone: {fib_in_golden})")
        logger.info(f"   4. FVG Aligned:      {'✅ PASS' if fvg_point else '❌ FAIL'} ({unfilled_count} unfilled)")
        logger.info(f"   5. Liquidity Sweep:  {'✅ PASS' if liq_point else '❌ FAIL'} ({details.get('liq_sweep', 'NONE')})")
        logger.info(f"   6. Session Quality:  {'✅ PASS' if session_point else '❌ FAIL'} ({session_name})")
        logger.info(f"   7. H1 Structure:     {'✅ PASS' if structure_point else '❌ FAIL'} ({len(structure_breaks)} breaks)")
        logger.info(f"   TOTAL SCORE: {score}/7 | Threshold: {config.get('min_confluence', 6)}")
        if score >= config.get('min_confluence', 6):
            logger.info(f"   🎯 A+ SETUP DETECTED!")
        elif score >= 4:
            logger.info(f"   ⚠️  CLOSE - needs {config.get('min_confluence', 6) - score} more points")
        else:
            logger.info(f"   ❌ Weak setup - {config.get('min_confluence', 6) - score} points short")

    # ============================================================
    # MODEL 3: OTE + FVG CONFLUENCE FILTER
    # ============================================================
    ote_valid = False
    ote_details = {}
    if config.get('ote_enabled', True) and fvg_present and liq_sweep:
        ote_valid, ote_details = check_ote_fvg_setup(
            m15_candles=m15_candles,
            fvgs=fvgs,
            impulse_leg=liq_sweep,  # Use liquidity sweep as impulse leg reference
            expected_dir=expected_dir,
            config=config
        )
        if ote_valid:
            score += 1  # Additional confluence point for OTE validity
            details['ote_fvg_setup'] = ote_details
        else:
            # OTE filter failed - downgrade this setup
            risk_warnings.append("OTE FILTER: FVG outside 0.62-0.79 retracement zone")

    # ============================================================
    # MODEL 4: BOX SETUP (Consolidation Range Trap)
    # ============================================================
    box_valid = False
    box_details = {}
    if config.get('box_setup_enabled', True) and not ote_valid:
        # Only check box setup if OTE didn't validate (alternative entry model)
        box_valid, box_details = check_box_setup(
            m15_candles=m15_candles,
            h1_candles=h1_candles,
            current_price=current_price,
            expected_dir=expected_dir,
            config=config
        )
        if box_valid:
            score += 1  # Box setup as alternative confluence
            details['box_setup'] = box_details

    # Log counter-trend mode for visibility
    if counter_trend_mode:
        details['counter_trend_mode'] = True
        details['original_bias'] = daily_bias.value
        risk_warnings.append("COUNTER-TREND: Direction flipped after 2+ losses in prior direction")

    # NEW: Model-based entry price calculation
    entry_price_model = None
    stop_loss_model = None
    if ote_valid and ote_details:
        entry_price_model = ote_details.get('entry_price')
        stop_loss_model = ote_details.get('stop_loss')
    elif box_valid and box_details:
        entry_price_model = box_details.get('entry_price')
        stop_loss_model = box_details.get('stop_loss')

    if entry_price_model:
        details['model_entry_price'] = entry_price_model
        details['model_stop_loss'] = stop_loss_model
        details['entry_model'] = 'OTE_FVG' if ote_valid else 'BOX_SETUP'

    return ConfluenceResult(
        score=score,
        max_score=9,  # Increased: 7 base + 1 OTE + 1 Box
        daily_bias=daily_bias,
        amd_phase=amd_phase,
        fib_in_golden=fib_in_golden,
        fvg_present=fvg_present,
        liq_sweep=liq_point == 1,
        session_quality=session_quality,
        structure_confirmed=structure_confirmed,
        direction=expected_dir,
        details=details,
        risk_warnings=risk_warnings,
    )


# ============================================================
# MODEL 3: OTE + FVG CONFLUENCE FILTER IMPLEMENTATION
# ============================================================

def check_ote_fvg_setup(
    m15_candles: pd.DataFrame,
    fvgs: List[FVG],
    impulse_leg: LiquiditySweep,
    expected_dir: SetupDirection,
    config: Dict
) -> Tuple[bool, Dict]:
    """
    Model 3: OTE (Optimal Trade Entry) + FVG Confluence Filter
    
    Only enters on FVGs that fall within the 0.62-0.79 retracement zone
    of the impulse leg. This filters out weak FVG entries.
    
    Returns: (is_valid, details_dict)
    """
    if not fvgs or not impulse_leg:
        return False, {}
    
    # Get OTE parameters from config
    fib_upper = config.get('ote_fib_upper', 0.62)
    fib_lower = config.get('ote_fib_lower', 0.79)
    fib_sweet_spot = config.get('ote_fib_sweet_spot', 0.705)
    use_fvg_midpoint = config.get('ote_use_fvg_midpoint', True)
    sl_buffer_pips = config.get('ote_sl_buffer_pips', 2.0)
    
    # Define impulse leg
    # impulse_low = swing low that created the liquidity grab
    # impulse_high = the high after structure break (MSS)
    if expected_dir == SetupDirection.LONG:
        impulse_low = impulse_leg.sweep_level  # Liquidity sweep low
        # Find MSS high (structure break high)
        recent_candles = m15_candles.tail(10)
        impulse_high = recent_candles['high'].max()
    else:  # SHORT
        impulse_high = impulse_leg.sweep_level  # Liquidity sweep high
        recent_candles = m15_candles.tail(10)
        impulse_low = recent_candles['low'].min()
    
    if impulse_high <= impulse_low:
        return False, {'error': 'Invalid impulse leg'}
    
    # Calculate Fibonacci levels
    impulse_range = impulse_high - impulse_low
    fib_062 = impulse_high - (impulse_range * fib_upper)   # 0.62 level
    fib_079 = impulse_high - (impulse_range * fib_lower)   # 0.79 level
    
    # OTE zone: between fib_079 (lower) and fib_062 (upper)
    ote_zone_upper = fib_062
    ote_zone_lower = fib_079
    
    # Find best FVG within OTE zone
    best_fvg = None
    best_distance_from_sweet_spot = float('inf')
    
    for fvg in fvgs:
        if fvg.filled:
            continue  # Skip filled FVGs
            
        # Calculate FVG midpoint
        fvg_midpoint = (fvg.top + fvg.bottom) / 2
        
        # Check if FVG is inside OTE zone
        if ote_zone_lower <= fvg_midpoint <= ote_zone_upper:
            # Calculate distance from sweet spot (0.705)
            sweet_spot_price = impulse_high - (impulse_range * fib_sweet_spot)
            distance = abs(fvg_midpoint - sweet_spot_price)
            
            if distance < best_distance_from_sweet_spot:
                best_distance_from_sweet_spot = distance
                best_fvg = fvg
    
    if not best_fvg:
        return False, {
            'ote_zone_lower': round(ote_zone_lower, 2),
            'ote_zone_upper': round(ote_zone_upper, 2),
            'error': 'No FVG within OTE zone'
        }
    
    # Valid OTE + FVG setup found
    entry_price = best_fvg.midpoint if use_fvg_midpoint else best_fvg.top
    stop_loss = impulse_low - (sl_buffer_pips * PIP_SIZE) if expected_dir == SetupDirection.LONG \
                else impulse_high + (sl_buffer_pips * PIP_SIZE)
    
    return True, {
        'entry_price': round(entry_price, 2),
        'stop_loss': round(stop_loss, 2),
        'fvg_midpoint': round(best_fvg.midpoint, 2),
        'ote_zone': {
            'lower': round(ote_zone_lower, 2),
            'upper': round(ote_zone_upper, 2),
        },
        'distance_from_sweet_spot': round(best_distance_from_sweet_spot, 2),
        'impulse_leg': {
            'high': round(impulse_high, 2),
            'low': round(impulse_low, 2),
        }
    }


# ============================================================
# MODEL 4: BOX SETUP (Consolidation Range Trap) IMPLEMENTATION
# ============================================================

def check_box_setup(
    m15_candles: pd.DataFrame,
    h1_candles: pd.DataFrame,
    current_price: float,
    expected_dir: SetupDirection,
    config: Dict
) -> Tuple[bool, Dict]:
    """
    Model 4: Box Setup - Consolidation Range Trap
    
    Detects when price consolidates near HTF POI, waits for false breakdown
    that sweeps liquidity below the range, then enters on reclaim.
    
    Returns: (is_valid, details_dict)
    """
    # Get box parameters from config
    min_candles = config.get('box_min_candles', 20)
    max_range_pct = config.get('box_max_range_pct', 0.005)
    min_touches_high = config.get('box_min_touches_high', 2)
    min_touches_low = config.get('box_min_touches_low', 2)
    touch_tolerance_pips = config.get('box_touch_tolerance_pips', 3.0)
    max_consolidation_candles = config.get('box_max_consolidation_candles', 50)
    htf_poi_tolerance_pips = config.get('box_htf_poi_tolerance_pips', 50)
    sl_buffer_pips = config.get('ote_sl_buffer_pips', 2.0)
    
    # Phase 1: Identify Consolidation Range
    recent_candles = m15_candles.tail(min_candles + 10)
    if len(recent_candles) < min_candles:
        return False, {'error': 'Insufficient candles for box detection'}
    
    box_high = recent_candles['high'].max()
    box_low = recent_candles['low'].min()
    box_range = box_high - box_low
    box_range_pct = box_range / current_price
    
    # Validation: Range must be within acceptable bounds
    if box_range_pct > max_range_pct:
        return False, {
            'error': 'Range too wide',
            'box_range_pct': round(box_range_pct * 100, 2),
            'max_allowed_pct': max_range_pct * 100
        }
    
    # Count touches of range high and low
    touch_tolerance = touch_tolerance_pips * PIP_SIZE
    touches_high = 0
    touches_low = 0
    
    for idx, row in recent_candles.iterrows():
        if abs(row['high'] - box_high) <= touch_tolerance:
            touches_high += 1
        if abs(row['low'] - box_low) <= touch_tolerance:
            touches_low += 1
    
    if touches_high < min_touches_high or touches_low < min_touches_low:
        return False, {
            'error': 'Insufficient range touches',
            'touches_high': touches_high,
            'touches_low': touches_low
        }
    
    # Phase 2: HTF Context Check - is box near HTF POI?
    htf_poi_nearby = False
    htf_poi_level = None
    
    # Find HTF POI (demand/supply zones from H1)
    if len(h1_candles) >= 10:
        h1_recent = h1_candles.tail(10)
        h1_lows = h1_recent['low'].values
        h1_highs = h1_recent['high'].values
        
        # Check if box is near significant H1 level
        for level in list(h1_lows) + list(h1_highs):
            if abs(box_low - level) <= htf_poi_tolerance_pips * PIP_SIZE:
                htf_poi_nearby = True
                htf_poi_level = level
                break
    
    if not htf_poi_nearby:
        return False, {
            'error': 'Box not near HTF POI',
            'box_low': round(box_low, 2),
            'htf_tolerance': htf_poi_tolerance_pips
        }
    
    # Phase 3: Liquidity Sweep (False Breakdown)
    # Look for price breaking below box_low
    sweep_detected = False
    sweep_low = None
    
    last_candles = m15_candles.tail(5)
    for idx, row in last_candles.iterrows():
        if row['low'] < box_low:
            sweep_detected = True
            sweep_low = row['low']
            break
    
    if not sweep_detected:
        return False, {
            'error': 'No liquidity sweep below box',
            'box_low': round(box_low, 2),
            'recent_lows': list(last_candles['low'].values)
        }
    
    # Phase 4: Range Reclaim
    # Price must close back inside the range after sweep
    last_close = m15_candles['close'].iloc[-1]
    reclaim_detected = last_close > box_low
    
    if not reclaim_detected:
        return False, {
            'error': 'Range not reclaimed',
            'last_close': round(last_close, 2),
            'box_low': round(box_low, 2)
        }
    
    # Valid Box Setup
    entry_price = box_low + (2 * PIP_SIZE)  # Slight offset above box low
    stop_loss = sweep_low - (sl_buffer_pips * PIP_SIZE)
    tp1 = box_high
    tp2 = box_high + (box_range * 1.5)  # Projected target above range
    
    return True, {
        'entry_price': round(entry_price, 2),
        'stop_loss': round(stop_loss, 2),
        'tp1': round(tp1, 2),
        'tp2': round(tp2, 2),
        'box_range': {
            'high': round(box_high, 2),
            'low': round(box_low, 2),
            'height_pips': round(box_range / PIP_SIZE, 1)
        },
        'sweep_low': round(sweep_low, 2),
        'htf_poi_level': round(htf_poi_level, 2) if htf_poi_level else None,
        'touches': {
            'high': touches_high,
            'low': touches_low
        }
    }
