# XAUUSD SMC Bot — Setup Instructions (Linux VPS via MetaApi)

## What Changed (v2.0 — Enhanced)
The bot now includes **all** of the following enhancements:

### 🔴 Critical Fixes
- **Trade Outcome Tracking**: The bot now monitors open positions and detects when they close (TP, SL, or manual). Results are recorded to `risk_state.json` so daily/weekly loss limits actually work.
- **Position Sizing Warnings**: When equity is low and minimum lot (0.01) makes actual risk exceed intended risk, the bot logs clear warnings.
- **Active Trade Management**: Breakeven SL at 1:1 RR, trailing stop at 2:1 RR.

### 🟡 Important Enhancements
- **Auto-Reconnection**: Exponential backoff reconnection if MetaApi drops.
- **Connection Heartbeat**: Checks connection health every 5 minutes.
- **FVG Fill Tracking**: Fair Value Gaps are marked as filled when price revisits them.
- **Fibonacci Trend Fix**: Uses swing point timing (not just bias) for accurate zone calculation.
- **H1 Structure Analysis**: Added Break of Structure (BOS) and Change of Character (CHoCH) detection as a 7th confluence factor.
- **Weekend Awareness**: Skips analysis on Saturday/Sunday, stops Friday after 21:00 UTC.
- **Optimized Spread Check**: Spread checked before data fetching to save API calls.

### 🟢 New Features
- **Telegram Notifications**: Real-time alerts for entries, exits, errors, and bot status.
- **Full Trade Journal**: `trade_journal.csv` with entry, exit, PnL, duration, and exit reason.
- **AMD Direction Fallback**: Works with fewer candles early in session.

## Project Structure
```
xauusd_smc_bot/
├── config.py            → Settings (credentials, risk, strategy, Telegram, trailing stop)
├── bot.py               → Main entry point (async, run this)
├── mt5_connector.py     → MetaApi cloud connector (+ reconnection, heartbeat, position modify)
├── smc_engine.py        → SMC analysis engine (+ FVG fill, Fib fix, H1 structure, 7-point)
├── risk_manager.py      → Risk management (+ sizing warnings, trailing/BE calc, journal)
├── requirements.txt     → Python dependencies
├── active_trades.json   → [auto-created] Tracks open positions for outcome detection
├── risk_state.json      → [auto-created] Daily/weekly loss counters
├── trades.csv           → [auto-created] Entry log
├── trade_journal.csv    → [auto-created] Full trade journal with outcomes
└── xauusd_bot.log       → [auto-created] Bot logs
```

## Setup Steps

### Step 1: Create MetaApi Account
1. Go to https://app.metaapi.cloud/ and sign up (free tier available)
2. Get your API token from https://app.metaapi.cloud/token
3. In the MetaApi dashboard, click "New Account" and enter:
   - **Platform**: MetaTrader 5
   - **Broker**: Pepperstone
   - **Login**: Your Pepperstone MT5 account number
   - **Password**: Your Pepperstone MT5 password (investor OR master)
   - **Server**: Pepperstone-Live (or Pepperstone-Demo)
   - **Name**: Give it any name like "XAUUSD Bot"
4. After creating, copy the **Account ID** from the dashboard

### Step 2: Create project on VPS
```bash
mkdir -p ~/projects/xauusd_smc_bot
cd ~/projects/xauusd_smc_bot
```
Copy all files into this folder.

### Step 3: Install dependencies
```bash
cd ~/projects/xauusd_smc_bot
pip install -r requirements.txt --break-system-packages
# OR use a venv:
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Step 4: Fill in credentials in config.py
```python
METAAPI_TOKEN = "your-metaapi-token-here"
METAAPI_ACCOUNT_ID = "your-account-id-here"
```

### Step 5 (Optional): Set up Telegram notifications
1. Create a bot via @BotFather on Telegram → get the bot token
2. Send `/start` to your bot, then use @userinfobot to get your chat ID
3. Fill in `config.py`:
```python
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = "123456:ABC-DEF..."
TELEGRAM_CHAT_ID = "123456789"
```

### Step 6: Test with dry run
```bash
python bot.py --dry
```

Expected output:
```
=== DRY RUN ===
Deploying MetaApi account...
Waiting for API server to connect to MT5...
MT5 connected via MetaApi. Account: 12345678, Balance: $5.00
Account: {'login': 12345678, 'balance': 5.0, ...}
XAUUSD: Bid=2920.50 Ask=2920.80 | Spread: 3.0 pips | Session: LONDON
CONFLUENCE: 4/7
  daily_bias: BULLISH
  amd_phase: MANIPULATION
  structure_confirmed: True
  ...
  A+ Setup: YES
WOULD TRADE: LONG 0.01 lots @ 2920.80 | SL: 2920.45 | TP: 2921.85
  ⚠️ MINIMUM LOT VIOLATION: Intended risk 0.5% ($0.0250) but minimum 0.01 lot = actual risk 7.0% ($0.35)
MetaApi disconnected
```

### Step 7: Run live
```bash
# Option A: screen (recommended)
screen -S xaubot
python bot.py
# Press Ctrl+A then D to detach

# Option B: nohup
nohup python bot.py > output.log 2>&1 &

# Option C: systemd service (most robust)
# See below
```

### Step 8 (Optional): Create systemd service for auto-restart
```bash
sudo tee /etc/systemd/system/xaubot.service << 'EOF'
[Unit]
Description=XAUUSD SMC Trading Bot
After=network.target

[Service]
Type=simple
User=YOUR_USERNAME
WorkingDirectory=/home/YOUR_USERNAME/projects/xauusd_smc_bot
ExecStart=/usr/bin/python3 /home/YOUR_USERNAME/projects/xauusd_smc_bot/bot.py
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable xaubot
sudo systemctl start xaubot

# Check status:
sudo systemctl status xaubot

# View logs:
journalctl -u xaubot -f
```

### Step 9: Monitor
```bash
tail -f xauusd_bot.log        # Live bot logs
cat trades.csv                 # Trade entries
cat trade_journal.csv          # Full trade journal (entries + outcomes + PnL)
cat risk_state.json            # Current risk state (loss counters)
cat active_trades.json         # Currently tracked open positions
```

## Configuration Reference

### Trade Management (config.py)
| Setting | Default | Description |
|---------|---------|-------------|
| `BREAKEVEN_TRIGGER_RR` | 1.0 | Move SL to breakeven at 1:1 RR |
| `BREAKEVEN_OFFSET_PIPS` | 2 | Lock in 2 pips profit at breakeven |
| `TRAILING_STOP_TRIGGER_RR` | 2.0 | Start trailing at 2:1 RR |
| `TRAILING_STOP_DISTANCE_PIPS` | 20 | Trail SL 20 pips behind price |

### Connection Resilience (config.py)
| Setting | Default | Description |
|---------|---------|-------------|
| `RECONNECT_MAX_RETRIES` | 5 | Max reconnection attempts |
| `RECONNECT_BASE_DELAY` | 5 | Base delay in seconds (doubles each attempt) |
| `HEARTBEAT_INTERVAL` | 300 | Health check interval (seconds) |

### Weekend Awareness (config.py)
| Setting | Default | Description |
|---------|---------|-------------|
| `WEEKEND_SHUTDOWN` | True | Skip analysis on weekends |
| `FRIDAY_CLOSE_HOUR` | 21 | UTC hour to stop trading Friday |

## Confluence Checklist (7 Points — was 6)
| # | Factor | Source |
|---|--------|--------|
| 1 | Daily Bias | D1 candles |
| 2 | AMD Phase | M15 session candles |
| 3 | Fib Golden Zone | H1 swing points |
| 4 | Fair Value Gap | M15 candles (with fill tracking) |
| 5 | Liquidity Sweep | M15 candles |
| 6 | Session Quality | London / New York |
| 7 | **H1 Structure** | **BOS / CHoCH on H1 (NEW)** |

Score >= 4 = A+ setup → trade

## Notes
- First connection may take 1-2 minutes (MetaApi deploys a cloud MT5 terminal)
- Subsequent connections are faster (terminal stays deployed)
- MetaApi free tier: check https://metaapi.cloud/#pricing for limits
- The bot now sleeps 5 minutes during weekends instead of polling every 60 seconds
- Trade outcomes are approximate (based on current price at detection time)
- For exact PnL, cross-reference with `trade_journal.csv` and your MT5 account history
