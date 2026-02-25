# 🤖 Polymarket Crypto Trading Bot

Automated trading bot for [Polymarket](https://polymarket.com) crypto Up/Down markets. Scans all active BTC, ETH, SOL, and XRP Up/Down markets across 5m, 15m, and 1h intervals simultaneously.

## Features

- **Multi-Market Scanner** — Discovers and trades ALL active crypto Up/Down markets in parallel via `asyncio.gather()`
- **3 Trading Strategies:**
  - **Arbitrage** — Buy both UP + DOWN when combined ask < $0.995 for guaranteed profit
  - **Directional** — EMA(9)/EMA(21) crossover + RSI(14) signals from Binance
  - **GARCH(1,1)** — Volatility regime detection with quarter-Kelly sizing
- **Per-Asset Stats** — Daily P&L breakdown by BTC, ETH, SOL, XRP
- **Risk Management** — Max drawdown limit, per-market position tracking, balance guards
- **On-Chain Integration** — Automatic USDC approval, Polygon gas management
- **Robust Logging** — Console + daily rotating log files

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
# Edit .env with your credentials
```

**Required variables:**
| Variable | Description |
|----------|-------------|
| `PRIVATE_KEY` | Polygon wallet private key |
| `POLY_API_KEY` | Polymarket CLOB API key |
| `POLY_API_SECRET` | Polymarket CLOB API secret |
| `POLY_API_PASSPHRASE` | Polymarket CLOB API passphrase |
| `POLY_FUNDER` | Polymarket proxy wallet address |

### 3. Fund Your Wallet

Your bot wallet needs:
- **USDC** on Polygon (for trades)
- **POL** on Polygon (for gas — ~1 POL is enough for hundreds of TXs)

### 4. Run

```bash
# Dry run first (no real orders)
# Set DRY_RUN=true in .env
python bot.py

# Live trading
# Set DRY_RUN=false in .env
python bot.py
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `STRATEGY` | `arbitrage` | `arbitrage`, `directional`, or `garch` |
| `STAKE_USDC` | `10` | USDC per trade |
| `ARB_THRESHOLD` | `0.995` | Max combined ask for arb |
| `MAX_DRAWDOWN_PERCENT` | `30` | Daily drawdown limit (%) |
| `DRY_RUN` | `true` | Simulate trades without placing orders |
| `MARKET_SLUGS` | `all` | `all` or comma-separated slug whitelist |
| `MIN_TIME_REMAINING` | `30` | Skip markets closing in < X seconds |
| `MAX_CONCURRENT_MARKETS` | `10` | Max parallel market tasks |

## Architecture

```
bot.py (single-file bot)
├── Config            — .env loader + validation
├── DailyStats        — Per-asset W/L/PnL tracking
└── PolymarketBot
    ├── ensure_usdc_approval()    — On-chain USDC approvals
    ├── discover_markets()        — Gamma API multi-asset scanner
    ├── check_arbitrage()         — Orderbook spread detection
    ├── directional_signal()      — EMA/RSI from Binance
    ├── garch_signal()            — GARCH(1,1) volatility model
    ├── _handle_single_market()   — Per-market async task
    └── run()                     — Parallel market orchestrator
```

## Logs

Logs are saved to `logs/bot_YYYYMMDD.log` with daily rotation.

```bash
# View recent logs
Get-Content logs\bot_20260224.log -Tail 20

# Live follow
Get-Content logs\bot_20260224.log -Wait -Tail 20
```

## ⚠️ Disclaimer

This bot is for educational purposes. Trading involves risk. Never trade with money you can't afford to lose. The authors are not responsible for any financial losses.

## License

Private — All rights reserved.
