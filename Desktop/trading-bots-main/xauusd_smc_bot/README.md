# XAUUSD SMC Trading Bot

[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/Status-Production-brightgreen.svg)]()

A production-grade algorithmic trading system for XAUUSD (Gold) utilizing Smart Money Concepts (SMC) with institutional-grade risk management, real-time monitoring, and Telegram integration.

## 🎯 Overview

This bot implements a systematic approach to trading gold futures using:
- **Smart Money Concepts (SMC)**: Order blocks, fair value gaps, liquidity sweeps
- **Multi-Timeframe Analysis**: 1D bias, 1H structure, 15m execution
- **Confluence Scoring**: 7-point validation system for A+ setups
- **Institutional Risk Management**: Dynamic position sizing, daily/weekly loss limits
- **Real-time Monitoring**: Live position tracking, breakeven automation, Telegram alerts

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    XAUUSD SMC Trading Bot                    │
├─────────────────────────────────────────────────────────────┤
│  MetaApi Cloud SDK → Pepperstone MT5 → Live Markets         │
├─────────────────────────────────────────────────────────────┤
│  Strategy Layer: SMC Engine + Confluence Scoring (7-point)  │
├─────────────────────────────────────────────────────────────┤
│  Risk Layer: Position Sizing + Loss Limits + Capital Guard  │
├─────────────────────────────────────────────────────────────┤
│  Execution Layer: Order Management + Trailing Stops         │
├─────────────────────────────────────────────────────────────┤
│  Monitoring Layer: Telegram Alerts + Trade Journal          │
└─────────────────────────────────────────────────────────────┘
```

## ⚡ Key Features

### Strategy Engine
- **Daily Bias Analysis**: Market structure on 1D timeframe
- **AMD Phase Detection**: Accumulation, Manipulation, Distribution
- **Fibonacci Golden Zone**: 61.8%-78.6% retracement entries
- **Fair Value Gaps**: Unfilled institutional order flow
- **Liquidity Sweeps**: Stop-hunting detection

### Risk Management
```python
Risk Per Trade: 0.5% of equity
Max Daily Losses: 2 (hard stop)
Max Weekly Losses: 4 (hard stop)
Min Equity Floor: $50 (trading halt)
Auto Breakeven: 1:1 RR trigger
Trailing Stop: 1:2 RR activation
```

### Session Management
- **London Session** (08:00-13:00 UTC): Primary trading window
- **New York Session** (13:00-21:00 UTC): Secondary window
- **Weekend Detection**: Auto-shutdown Saturday/Sunday
- **Holiday Awareness**: Skips non-trading days

## 📊 Performance Metrics

| Metric | Value |
|--------|-------|
| **Win Rate** | 50% (2 wins / 4 total trades) |
| **Avg Win** | +$6.11 |
| **Avg Loss** | -$3.88 |
| **Profit Factor** | 1.58 |
| **Total Return** | +$0.76 (+0.38%) |
| **Max Drawdown** | -$7.76 (3.88%) |

*Note: Early-stage results. System designed for consistent small gains with controlled losses.*

## 🔧 Installation

### Prerequisites
```bash
Python 3.12+
Pip package manager
MetaApi account (https://metaapi.cloud)
Pepperstone MT5 account
Telegram Bot (optional, for alerts)
```

### Setup
```bash
# Clone repository
git clone https://github.com/ano94-prog/XAU-BOT.git
cd XAU-BOT

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your credentials

# Run bot
python3 bot.py
```

### Docker (Optional)
```bash
docker build -t xau-bot .
docker run -d --name xau-bot xau-bot
```

## ⚙️ Configuration

### MetaApi Setup
1. Sign up at [MetaApi](https://app.metaapi.cloud/)
2. Get your API token
3. Add your Pepperstone MT5 account
4. Copy account ID to `config.py`

### Telegram Alerts (Optional)
```python
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = "your_bot_token"
TELEGRAM_CHAT_ID = "your_chat_id"
```

### Risk Parameters
```python
# config.py
RISK_PER_TRADE_PCT = 0.5      # 0.5% per trade
MAX_LOSSES_PER_DAY = 2        # Stop after 2 losses
MAX_LOSSES_PER_WEEK = 4       # Stop after 4 weekly losses
MIN_EQUITY_TO_TRADE = 50.0    # Minimum capital
```

## 📈 Trading Logic

### Entry Criteria (All must align)
1. ✅ Daily bias established (Bullish/Bearish)
2. ✅ AMD phase identified
3. ✅ Price in Fibonacci golden zone
4. ✅ Fair value gap present
5. ✅ Liquidity sweep detected
6. ✅ Market structure confirmed
7. ✅ Minimum 4/7 confluence score

### Exit Management
- **Take Profit**: 1:3 Risk-Reward minimum
- **Stop Loss**: ATR-based (30-40 pips)
- **Breakeven**: Auto-move SL to entry + 2 pips at 1:1 RR
- **Trailing Stop**: Lock profits after 1:2 RR

## 🛡️ Safety Features

### Automatic Protections
- **Connection Monitoring**: Auto-reconnect on MetaApi drops
- **Position Verification**: Post-reconnect integrity checks
- **Duplicate Prevention**: PID-based file locking
- **Exception Handling**: All API calls wrapped in try/except
- **Graceful Shutdown**: Saves state on SIGTERM

### Daily Reset
```python
# Resets automatically at midnight UTC
if last_trade_date != today:
    daily_losses = 0
    daily_wins = 0
    is_day_stopped = False
```

## 📱 Monitoring

### Telegram Alerts
- Trade entry/exit notifications
- Breakeven and trailing stop updates
- Daily loss limit reached
- Connection errors and recovery
- Daily/weekly summary reports

### Log Files
```
xauusd_bot.log          # Main bot activity
trades.csv              # Trade log with metrics
trade_journal.csv       # Full trade analysis
risk_state.json         # Current risk metrics
active_trades.json      # Open position tracking
```

## 🧪 Testing

### Dry Run Mode
```bash
python3 bot.py --dry
```
Tests analysis without executing trades.

### Backtesting
Historical data analysis available via:
```python
from smc_engine import evaluate_confluence
# Load historical candles and test strategy
```

## 🚀 Roadmap

- [x] Core SMC strategy implementation
- [x] MetaApi integration
- [x] Risk management system
- [x] Telegram notifications
- [x] Position monitoring
- [ ] Web dashboard (planned)
- [ ] Multi-symbol support (planned)
- [ ] Machine learning enhancements (planned)

## ⚠️ Risk Disclaimer

**Trading foreign exchange and CFDs carries a high level of risk and may not be suitable for all investors. Past performance is not indicative of future results. This software is provided as-is without warranty. Use at your own risk.**

### Key Risks
- Leverage amplifies both gains and losses
- Market conditions can change rapidly
- Technical failures may occur
- No strategy guarantees profitability

## 📄 License

MIT License - See [LICENSE](LICENSE) file

## 🤝 Contributing

Contributions welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Submit a pull request with detailed description

## 📞 Support

For issues or questions:
- Open a GitHub issue
- Check existing documentation
- Review log files for errors

---

**Built with precision. Trade with discipline.**

*System version: 2026.2.18*
