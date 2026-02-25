# KuCoin BTC-USDT Trading Bot

[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A production-ready algorithmic trading bot for BTC-USDT on KuCoin, implementing Bollinger Band mean reversion and squeeze breakout strategies.

## 🎯 Overview

This bot trades Bitcoin against USDT using:
- **Bollinger Band Mean Reversion**: Buying oversold conditions (RSI < 35, price below lower BB)
- **Squeeze Breakout Detection**: Entering when volatility expands after compression
- **Multi-Timeframe Analysis**: 15m for entries, 1h for trend confirmation
- **Dynamic Position Sizing**: Risk-adjusted based on signal strength

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│               KuCoin BTC-USDT Trading Bot                │
├─────────────────────────────────────────────────────────┤
│  KuCoin API → Live Market Data → Signal Generation      │
├─────────────────────────────────────────────────────────┤
│  Strategy: Bollinger Mean Reversion + Squeeze Breakout  │
├─────────────────────────────────────────────────────────┤
│  Risk Layer: Daily Loss Limits + Drawdown Protection    │
├─────────────────────────────────────────────────────────┤
│  Execution: Market Orders with Trailing Stops           │
├─────────────────────────────────────────────────────────┤
│  Monitoring: Telegram Alerts + Trade Journal            │
└─────────────────────────────────────────────────────────┘
```

## ⚡ Key Features

### Trading Strategies

**1. Range Mode (BB Width 0.015 - 0.08)**
- Entry: Price below lower Bollinger Band + RSI < 35
- Exit: Middle BB (50%) + Upper BB (remaining 50%)
- Stop Loss: 1% below entry
- Trailing Stop: 0.3-0.4% from peak

**2. Squeeze Breakout Mode**
- Trigger: BB width < 0.015 for 2+ hours
- Entry: When BB expands above 0.015 with price above upper band
- Filters: RSI < 70 to avoid overbought entries

**3. Trend Mode (BB Width > 0.08)**
- EMA crossover strategy (9/21/200)
- Only enters when EMA9 > EMA21 for 5+ candles

### Risk Management
```python
Risk Per Trade: 2% of balance (strong signal: 80%, normal: 50%)
Max Daily Trades: 3
Drawdown Protection: Stop trading if balance < $40
Consecutive Loss Circuit Breaker: 3 losses = 6hr pause
Daily Loss Limit: 3% of account
Max Position Size: $50 per trade
```

## 📊 Performance

| Metric | Value |
|--------|-------|
| **Win Rate** | ~50% (early data) |
| **Avg Win** | +$0.10 - $0.50 |
| **Avg Loss** | -$0.40 - $0.50 |
| **Hold Time** | 1-4 hours typical |
| **Trade Frequency** | 0-2 per day |

*Note: Conservative mean reversion strategy prioritizing capital preservation*

## 🔧 Installation

### Prerequisites
```bash
Python 3.12+
KuCoin account with API access
Telegram Bot (optional, for alerts)
```

### Setup
```bash
# Clone repository
git clone https://github.com/ano94-prog/kucoin-trader.git
cd kucoin-trader

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your KuCoin API credentials:
# - KUCOIN_API_KEY
# - KUCOIN_API_SECRET  
# - KUCOIN_API_PASSPHRASE
# - TELEGRAM_BOT_TOKEN (optional)
# - TELEGRAM_CHAT_ID (optional)

# Run bot
python3 cron_bot.py
```

### Cron Setup (Recommended)
```bash
# Run every minute
* * * * * cd /path/to/kucoin-trader && /usr/bin/python3 cron_bot.py >> logs/cron.log 2>&1
```

## ⚙️ Configuration

### KuCoin API Setup
1. Log into KuCoin → API Management
2. Create API key with "Trade" permissions
3. Add IP whitelist (your server IP)
4. Copy credentials to `.env`

### Telegram Alerts (Optional)
```python
TELEGRAM_BOT_TOKEN = "your_bot_token"
TELEGRAM_CHAT_ID = "your_chat_id"
```

### Strategy Parameters
```python
# config section in cron_bot.py
BB_WIDTH_SQUEEZE = 0.015      # Squeeze threshold
BB_WIDTH_RANGE_MIN = 0.015    # Range mode lower
BB_WIDTH_RANGE_MAX = 0.08     # Range mode upper
RSI_ENTRY_LONG = 35           # Oversold threshold
RSI_EXIT_LONG = 65            # Overbought exit
STOP_LOSS_PCT = 0.01          # 1% stop loss
TRAILING_STOP_PCT = 0.004     # 0.4% trailing
```

## 📈 Entry/Exit Logic

### Long Entry (Range Mode)
| Condition | Threshold |
|-----------|-----------|
| BB Width | 0.015 - 0.08 |
| Price | Below lower BB |
| RSI 15m | < 35 |
| RSI 1h | < 40 |
| Volume | > 20-period avg |
| Spread | < 0.05% |

### Exit Logic
1. **Partial Exit (50%)**: At middle Bollinger Band
2. **Full Exit**: At upper Bollinger Band OR trailing stop
3. **Stop Loss**: Hard 1% below entry
4. **RSI Exit**: If RSI > 65 (overbought)

## 🛡️ Safety Features

### Automatic Protections
- **Drawdown Guard**: Stops trading if balance drops below $40
- **Circuit Breaker**: Pauses 6 hours after 3 consecutive losses
- **Daily Limit**: Max 3 trades per day
- **Position Limits**: Max $50 per trade, max 1 open position
- **Cooldown**: 15-minute minimum between trades

### Logging
```
logs/cron.log              # Main bot activity
logs/trade_history.md      # Trade journal
logs/squeeze_stats.log     # Squeeze analysis
logs/simulated_trades.log  # Missed opportunity log
state/bot_state.json       # Current position/state
state/daily_stats.json     # Daily performance
```

## 📱 Monitoring

### Telegram Alerts
- Trade entry/exit notifications
- Squeeze breakout alerts
- Drawdown warnings
- Daily summary reports

### Squeeze Monitoring
The bot tracks Bollinger Band squeezes:
- Alerts when squeeze reaches 2+ hours
- Logs post-squeeze outcomes for analysis
- Tracks simulated trades (opportunities missed due to filters)

## 🧪 Testing

### Dry Run
```bash
# Test without executing trades
python3 cron_bot.py --dry-run
```

### Backtest Analysis
Check `logs/squeeze_stats.log` and `logs/simulated_trades.log` for historical performance data.

## ⚠️ Risk Disclaimer

**Trading cryptocurrency carries substantial risk. This software is provided as-is without warranty. Past performance does not guarantee future results. Use at your own risk.**

### Key Risks
- Cryptocurrency volatility can exceed forex markets
- API failures may occur during high volatility
- No strategy guarantees profitability
- Minimum lot sizes may increase actual risk above intended levels

## 📄 License

MIT License - See LICENSE file

## 🔗 Related Projects

- [XAUUSD SMC Bot](https://github.com/ano94-prog/XAU-BOT) - Gold trading with Smart Money Concepts

---

**Trade smart. Manage risk. Compound gains.**

*System version: 2026.2.18*
