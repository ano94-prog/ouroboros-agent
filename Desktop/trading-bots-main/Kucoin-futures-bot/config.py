"""
KuCoin Futures BTC Bot - Configuration
Bollinger Band Mean Reversion + RSI (LONG & SHORT)
Leverage: 2x | Capital: $50 USDT
"""
import os
from dotenv import load_dotenv

load_dotenv()

# API
API_KEY = os.getenv("KUCOIN_FUTURES_API_KEY", "")
API_SECRET = os.getenv("KUCOIN_FUTURES_API_SECRET", "")
API_PASSPHRASE = os.getenv("KUCOIN_FUTURES_PASSPHRASE", "")

# Trading
SYMBOL = "XBTUSDTM"
MULTIPLIER = 0.001
LEVERAGE = 2
TICK_SIZE = 0.1

# Capital
STARTING_CAPITAL = 50.0
MAX_POSITION_PCT = 1.00  # 100% for small accounts to meet min contract size
NORMAL_POSITION_PCT = 0.90  # 90% for small accounts to meet min contract size
MAX_POSITION_USD = 50.0
MIN_TRADE_SIZE = 1

# Bollinger Bands
BB_PERIOD = 20
BB_STD = 2.0
BB_WIDTH_SQUEEZE = 0.008  # CHANGED: Was 0.015
BB_WIDTH_RANGE = 0.08
SQUEEZE_FALLBACK_HOURS = 6  # Enable scalping after 6h in squeeze

# Micro Scalping Mode (during squeeze)
SCALP_ENABLED = True
SCALP_POSITION_PCT = 1.00  # 100% for small accounts to meet min contract size
SCALP_TP_PCT = 0.0015  # 0.15% take profit
SCALP_SL_PCT = 0.002  # 0.2% stop loss
SCALP_RSI_LONG = 30  # RSI < 30 for long
SCALP_RSI_SHORT = 70  # RSI > 70 for short

# RSI
RSI_PERIOD = 14
RSI_LONG_STRONG = 25
RSI_LONG_NORMAL = 35
RSI_LONG_1H_MAX = 40
RSI_SHORT_STRONG = 75
RSI_SHORT_NORMAL = 70
RSI_SHORT_1H_MIN = 60
RSI_EXIT_LONG = 65
RSI_EXIT_SHORT = 35

# Exits
HARD_SL_PCT = 0.01
TRAILING_STOP_PCT = 0.005
TRAILING_STOP_SQUEEZE = 0.010
PARTIAL_EXIT_PCT = 0.50

# Risk
DAILY_TRADE_LIMIT = 6
DRAWDOWN_GUARD = 20.0  # Lowered for small accounts
CIRCUIT_BREAKER_LOSSES = 3
CIRCUIT_BREAKER_HOURS = 6
COOLDOWN_MINUTES = 15

# EMA
EMA_FAST = 9
EMA_SLOW = 21
EMA_TREND = 200
EMA_TREND_CANDLES = 5

# Timeframes
ENTRY_TIMEFRAME = "15min"
TREND_TIMEFRAME = "1hour"

# Telegram
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# Logging
LOG_DIR = "logs"
LOG_FILE = "futures_bot.log"
TRADES_LOG = "futures_trades.log"
STATE_FILE = "state/futures_state.json"
POSITIONS_FILE = "state/futures_positions.json"

# Schedule
CYCLE_INTERVAL_SECONDS = 60
