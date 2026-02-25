"""
XAUUSD SMC Bot - Configuration
Uses MetaApi Cloud SDK (works on Linux/Mac/Windows)
"""
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# ============================================================
# METAAPI CLOUD (replaces direct MT5 — works on Linux!)
# ============================================================
# Step 1: Sign up at https://app.metaapi.cloud/
# Step 2: Get your API token from https://app.metaapi.cloud/token
# Step 3: Add your Pepperstone MT5 account in the MetaApi dashboard
# Step 4: Copy credentials to .env file

METAAPI_TOKEN = os.getenv("METAAPI_TOKEN", "")
METAAPI_ACCOUNT_ID = os.getenv("METAAPI_ACCOUNT_ID", "")

# Telegram Notifications
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

SYMBOL = "XAUUSD"
MAGIC_NUMBER = 20250217

# ============================================================
# PEPPERSTONE XAUUSD SPECS
# ============================================================
PIP_SIZE = 0.10             # 1 pip = $0.10 price movement (XAUUSD standard)
PIP_VALUE_PER_LOT = 10.0    # $10 per pip per 1.0 standard lot

# ============================================================
# CAPITAL & GROWTH
# ============================================================
STARTING_CAPITAL = 5.0
WEEKLY_TARGET_PCT = 10.0

# ============================================================
# RISK MANAGEMENT - STRUCTURAL REALITY ALIGNMENT
# Account: ~$200 | Min lot: 0.01 | Effective risk: 2.5%
# ============================================================
RISK_PER_TRADE_PCT = 2.5  # STRUCTURAL REALITY: ~$5 on $200 account
MIN_RR_RATIO = 3.0

# Risk tolerance validation
MIN_ACCOUNT_FOR_2PCT_RISK = 250.0  # $250+ needed for true 2% with 0.01 lot
CURRENT_EFFECTIVE_RISK_PCT = 2.5    # Hard-coded structural minimum

# ATR-Based Dynamic Stop Loss (REPLACES fixed $4 SL)
ATR_PERIOD = 14
ATR_MULTIPLIER_MIN = 1.2
ATR_MULTIPLIER_MAX = 1.8
SL_PIPS_MIN = 50   # Minimum 50 pips (5.0 ATR for XAU)
SL_PIPS_MAX = 120  # Maximum 120 pips (12.0 ATR for XAU)

# Daily Loss Limit Circuit Breaker
MAX_DAILY_DRAWDOWN_PCT = 5.0  # Stop trading after 5% daily loss

# Trade Frequency Controls
MAX_TRADES_PER_DAY = 4
COOLDOWN_MINUTES = 30  # Minimum time between trades

# Partial Take-Profit Logic
PARTIAL_TP_ENABLED = True
PARTIAL_TP_AT_R = 2.0  # OPENCLAW 2.0: 50% at 1:2 RR, 50% at 1:3 RR
PARTIAL_TP_PCT = 0.50  # Close 50% of position
TRAIL_REMAINDER = True  # Trail remaining 50%

# ============================================================
# LOSS LIMITS (Session-Based) - STRUCTURAL REALITY ALIGNMENT
# Account: ~$200 | Risk per trade: 2.5% | Max 3 trades = 7.5% session risk
# ============================================================
MAX_LOSSES_PER_SESSION = 3  # 3 × 2.5% = 7.5% session cap (was 2)
MAX_LOSSES_PER_DAY = 4      # Total across all sessions
MAX_LOSSES_PER_WEEK = 4     # Total weekly limit
MAX_MONTHLY_DRAWDOWN_PCT = 25.0  # CAREFUL - Increased from 20% to 25% for more room

# ============================================================
# MINIMUM EQUITY TO TRADE
# ============================================================
MIN_EQUITY_TO_TRADE = 50.0  # Stop trading if equity falls below this

# ============================================================
# SESSION TIMES (UTC)
# ============================================================
SESSIONS = {
    # ASIA REMOVED - spreads too wide
    "LONDON":   {"start": "08:00", "end": "13:00", "tradeable": True},
    "NEW_YORK": {"start": "13:00", "end": "21:00", "tradeable": True},
    "OFF":      {"start": "21:00", "end": "00:00", "tradeable": False},
}

# ============================================================
# STRATEGY PARAMETERS
# ============================================================
FIB_GOLDEN_ZONE_LOW = 0.618
FIB_GOLDEN_ZONE_HIGH = 0.786
FVG_MIN_SIZE_PIPS = 5
LIQ_SWEEP_LOOKBACK = 20
LIQ_SWEEP_THRESHOLD_PIPS = 3
MIN_CONFLUENCE_SCORE = 5  # LOOSENED: Changed from 6 to 5/7 for more trade opportunities

# ============================================================
# EXECUTION SAFEGUARDS
# ============================================================
# Zone-Based Re-entry Filter
REENTRY_BUFFER_PIPS = 100  # Don't re-enter within 100 pips of prior trade
MAX_TRADES_PER_ZONE = 1    # Only 1 trade per liquidity zone

# Session Filter - Prioritize London/NY overlap
PRIORITIZE_OVERLAP = True
LONDON_NY_OVERLAP = {"start": "13:00", "end": "17:00"}  # 1pm-5pm UTC

# Market Regime Filter
MIN_ATR_FOR_TRADING = 18.0  # OPENCLAW 2.0: Minimum ATR for trading (raised from 15.0)
CHOP_FILTER_ENABLED = True  # Avoid trading in choppy markets
CHOP_BB_WIDTH_THRESHOLD = 0.012  # BB width below this = potential chop

# ============================================================
# SMC EXECUTION MODELS (NEW: MODEL 3 & MODEL 4)
# ============================================================

# MODEL 3: OTE + FVG Confluence Filter
OTE_ENABLED = True
OTE_FIB_UPPER = 0.62          # Upper bound of OTE zone (0.62 retracement)
OTE_FIB_LOWER = 0.79          # Lower bound of OTE zone (0.79 retracement)
OTE_FIB_SWEET_SPOT = 0.705    # Ideal entry level (midpoint of OTE zone)
OTE_USE_FVG_MIDPOINT = True   # True = enter at FVG midpoint, False = FVG top
OTE_SL_BUFFER_PIPS = 2.0      # Buffer below impulse low for SL

# MODEL 4: Box Setup (Consolidation Range Trap)
BOX_SETUP_ENABLED = True
BOX_MIN_CANDLES = 20          # Minimum candles to confirm consolidation
BOX_MAX_RANGE_PCT = 0.005     # Max range as % of price (0.5% for XAUUSD)
BOX_MIN_TOUCHES_HIGH = 2      # Minimum touches of range high
BOX_MIN_TOUCHES_LOW = 2       # Minimum touches of range low
BOX_TOUCH_TOLERANCE_PIPS = 3.0  # How close price must get to count as "touch"
BOX_MAX_CONSOLIDATION_CANDLES = 50  # Invalidate if consolidation lasts too long
BOX_HTF_POI_TOLERANCE_PIPS = 50  # How close box must be to HTF POI

# ============================================================
# TIMEFRAMES
# ============================================================
ENTRY_TIMEFRAME = "15m"     # MetaApi uses "1m", "5m", "15m", "30m", "1h", "4h", "1d"
STRUCTURE_TIMEFRAME = "1h"
BIAS_TIMEFRAME = "1d"

# ============================================================
# TRADE MANAGEMENT (Trailing Stop & Breakeven)
# ============================================================
BREAKEVEN_TRIGGER_RR = 1.0      # Move SL to breakeven after 1:1 RR reached
BREAKEVEN_OFFSET_PIPS = 2       # Lock in 2 pips profit at breakeven
TRAILING_STOP_TRIGGER_RR = 2.0  # Start trailing after 2:1 RR
TRAILING_STOP_DISTANCE_PIPS = 20  # Trail SL 20 pips behind price

# ============================================================
# TELEGRAM NOTIFICATIONS
# ============================================================
# Loaded from .env file above
TELEGRAM_ENABLED = bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)

# ============================================================
# CONNECTION RESILIENCE
# ============================================================
RECONNECT_MAX_RETRIES = 5
RECONNECT_BASE_DELAY = 5        # Seconds, doubles each retry (exponential backoff)
HEARTBEAT_INTERVAL = 300         # Check connection every 5 minutes

# ============================================================
# WEEKEND / HOLIDAY AWARENESS
# ============================================================
WEEKEND_SHUTDOWN = True          # Skip analysis on Saturday/Sunday
FRIDAY_CLOSE_HOUR = 21           # UTC hour to stop trading on Friday

# ============================================================
# LOGGING
# ============================================================
LOG_FILE = "xauusd_bot.log"
LOG_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
LOG_BACKUP_COUNT = 5
TRADE_LOG_FILE = "trades.csv"
TRADE_JOURNAL_FILE = "trade_journal.csv"  # Full journal with outcomes
