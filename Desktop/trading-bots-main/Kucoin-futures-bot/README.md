# KuCoin Futures BTC Trading Bot

[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/Status-Production-brightgreen.svg)]()

A production-ready algorithmic trading bot for **BTC/USDT perpetual futures** on KuCoin, implementing Bollinger Band mean reversion with LONG and SHORT capability.

## 🎯 Overview

This bot trades Bitcoin perpetual futures using:
- **Bollinger Band Mean Reversion**: Buying oversold (price below lower BB) and selling overbought (price above upper BB)
- **Squeeze Breakout Detection**: Entering when volatility expands after Bollinger Band compression
- **Multi-Timeframe Analysis**: 15m candles for entries, 1h candles for trend confirmation
- **Dynamic Position Sizing**: Risk-adjusted based on signal strength (30-50% of balance)
- **2x Leverage**: Conservative leverage for controlled risk

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│           KuCoin Futures BTC Trading Bot                 │
├─────────────────────────────────────────────────────────┤
│  KuCoin Futures API → Live Market Data → Signal Gen     │
├─────────────────────────────────────────────────────────┤
│  Strategy: BB Mean Reversion + RSI (LONG & SHORT)       │
├─────────────────────────────────────────────────────────┤
│  Risk Layer: Position sizing + Drawdown protection      │
├─────────────────────────────────────────────────────────┤
│  Execution: Market orders with trailing stops           │
├─────────────────────────────────────────────────────────┤
│  Monitoring: Telegram alerts + Trade journal            │
└─────────────────────────────────────────────────────────┘
```

## ⚡ Key Features

### Trading Strategies

**1. Range Mode (BB Width 0.015 - 0.08)**

**LONG Entry:**
- Price below lower Bollinger Band
- RSI 15m < 35 (normal) or < 25 (strong)
- RSI 1h < 40
- Volume > 20-period average
- Position: 30-50% of balance

**SHORT Entry:**
- Price above upper Bollinger Band
- RSI 15m > 70 (normal) or > 75 (strong)
- RSI 1h > 60
- Volume > 20-period average
- Position: 30-50% of balance

**Exits:**
- Hard SL: 1% from entry
- RSI exit: RSI > 65 (close long), RSI < 35 (close short)
- Partial exit: 50% at middle BB (SMA)
- Full exit: Upper BB (longs) / Lower BB (shorts)
- Trailing stop: 0.4% from peak

**2. Squeeze Breakout Mode**
- Trigger: BB width < 0.015 for 2+ hours
- Entry: When BB expands > 0.015 with price breaking out
- Filter: Avoid overbought entries (RSI < 70)

**3. Trend Mode (BB Width > 0.08)**
- EMA crossover strategy (9/21/200)
- Only enters when EMA9 > EMA21 for 5+ candles

### Risk Management
```python
Starting Capital: $50 USDT
Leverage: 2x
Risk Per Trade: 30-50% of balance
Max Position: $50 USDT hard cap
Daily Trade Limit: 6 trades (3 long + 3 short)
Drawdown Guard: Stop if balance < $40
Circuit Breaker: Pause 6hr after 3 consecutive losses
Cooldown: 15 minutes between trades
```

## 📊 Performance Target

| Metric | Target |
|--------|--------|
| **Win Rate** | 50-60% |
| **Avg Win** | +$1-3 |
| **Avg Loss** | -$0.5-1 |
| **Hold Time** | 30 min - 4 hours |
| **Trade Frequency** | 2-6 per day |

## 🔧 Installation

### Prerequisites
```bash
Python 3.12+
KuCoin Futures account with API access
Telegram Bot (optional, for alerts)
```

### Setup
```bash
# Clone repository
git clone https://github.com/ano94-prog/Kucoin-futures-bot.git
cd Kucoin-futures-bot

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your KuCoin Futures API credentials:
# - KUCOIN_FUTURES_API_KEY
# - KUCOIN_FUTURES_API_SECRET
# - KUCOIN_FUTURES_PASSPHRASE
# - TELEGRAM_BOT_TOKEN (optional)
# - TELEGRAM_CHAT_ID (optional)

# Run bot
python3 cron_futures.py
```

### Cron Setup (Recommended)
```bash
# Run every minute
* * * * * cd /path/to/Kucoin-futures-bot && /usr/bin/python3 cron_futures.py >> logs/futures_bot.log 2>&1
```

## ⚙️ Configuration

### KuCoin Futures API Setup
1. Log into https://futures.kucoin.com
2. Go to API Management
3. Create API key with "Trade" permissions
4. Add IP whitelist (your server IP)
5. Copy credentials to `.env` file

### Telegram Alerts (Optional)
```python
TELEGRAM_BOT_TOKEN = "your_bot_token"
TELEGRAM_CHAT_ID = "your_chat_id"
```

### Strategy Parameters (config.py)
```python
# Trading Pair
SYMBOL = "XBTUSDTM"          # BTC/USDT perpetual
LEVERAGE = 2                   # 2x leverage
MULTIPLIER = 0.001             # 1 contract = 0.001 BTC

# Bollinger Bands
BB_PERIOD = 20                 # 20 SMA
BB_STD = 2.0                   # 2 standard deviations
BB_WIDTH_SQUEEZE = 0.015       # Squeeze threshold
BB_WIDTH_RANGE = 0.08          # Range mode upper

# RSI Settings
RSI_LONG_STRONG = 25           # Strong long signal
RSI_LONG_NORMAL = 35           # Normal long signal
RSI_SHORT_STRONG = 75          # Strong short signal
RSI_SHORT_NORMAL = 70          # Normal short signal

# Position Sizing
MAX_POSITION_PCT = 0.50        # Max 50% per trade
NORMAL_POSITION_PCT = 0.30     # Normal 30% per trade
MAX_POSITION_USD = 50.0        # Hard cap $50

# Risk Management
HARD_SL_PCT = 0.01             # 1% stop loss
TRAILING_STOP_PCT = 0.004      # 0.4% trailing
DAILY_TRADE_LIMIT = 6          # 6 trades per day
```

## 📈 Entry/Exit Logic

### LONG Entry Example
```
Price: $50,000 (below lower BB at $50,100)
RSI 15m: 32 (oversold)
RSI 1h: 38 (below 40 threshold)
Volume: 1.2x average
BB Width: 0.045 (range mode)
Signal: NORMAL_LONG
Position: 30% of balance = $15
Contracts: 0.6 contracts (0.0006 BTC)
Leverage: 2x effective exposure
```

### Exit Logic
1. **Stop Loss**: Close if price moves 1% against position
2. **RSI Exit**: Close long if RSI > 65 (overbought)
3. **Partial Exit**: Close 50% at middle BB
4. **Full Exit**: Close remaining at upper BB
5. **Trailing Stop**: Lock profits with 0.4% trail

## 🛡️ Safety Features

### Automatic Protections
- **Leverage Limit**: Hard coded at 2x (no override)
- **Position Cap**: Max $50 per trade
- **Drawdown Guard**: Stop trading if balance < $40
- **Circuit Breaker**: 6hr pause after 3 consecutive losses
- **Daily Limit**: Max 6 trades per day
- **Cooldown**: 15 minutes between trades
- **IP Whitelist**: API keys restricted to server IP

### Logging
```
logs/futures_bot.log      # Main bot activity
logs/futures_trades.log   # Trade journal
state/futures_state.json  # Daily stats & counters
state/futures_positions.json  # Open position tracking
```

## 📱 Monitoring

### Telegram Alerts
- Trade entry/exit notifications
- Position updates (PnL, duration)
- Risk alerts (drawdown, circuit breaker)
- Daily summary reports

### Example Alert
```
🚀 FUTURES TRADE OPENED
Direction: LONG XBTUSDTM
Entry: $50,234.50
Contracts: 0.6
Margin: $15.00
Leverage: 2x
SL: $49,732.15 (1.0%)
Strategy: BB Mean Reversion
```

## ⚠️ Risk Disclaimer

**Trading cryptocurrency futures carries substantial risk. Leverage amplifies both gains and losses. This software is provided as-is without warranty. Past performance does not guarantee future results. Use at your own risk.**

### Key Risks
- **Liquidation Risk**: Leverage increases liquidation risk
- **Volatility**: Crypto markets can move rapidly
- **Funding Fees**: Perpetual swaps charge funding fees
- **API Failures**: Exchange API issues may occur

## 📄 License

MIT License - See LICENSE file

## 🔗 Related Projects

- [XAUUSD SMC Bot](https://github.com/ano94-prog/XAU-BOT) - Gold trading with Smart Money Concepts
- [KuCoin Spot Bot](https://github.com/ano94-prog/kucoin-trader) - BTC spot trading

---

**Trade smart. Manage risk. Compound gains.**

*System version: 2026.2.18*
