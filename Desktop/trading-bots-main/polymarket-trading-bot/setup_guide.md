# Polymarket BTC Trading Bot — Setup Guide

Complete guide to get the bot running from zero.

---

## 1. Prerequisites

- **Python 3.11+** — [download](https://python.org/downloads)
- **A funded Polygon wallet** with USDC and a small amount of MATIC for gas
- **A Polymarket account** connected to the same wallet

### Verify Python

```bash
python --version   # Should be 3.11+
```

---

## 2. Install Dependencies

```bash
# Clone/download the bot files into a directory, then:
cd /path/to/polymarket-bot

# Create a virtual environment (recommended)
python -m venv venv
source venv/bin/activate       # Linux/Mac
# venv\Scripts\activate        # Windows

# Install dependencies
pip install -r requirements.txt
```

### Verify installs

```bash
python -c "from py_clob_client.client import ClobClient; import httpx, web3, ccxt; print('All imports OK')"
```

---

## 3. Fund Your Wallet

1. **Get a Polygon wallet** — export your private key from MetaMask or generate one with:
   ```python
   from eth_account import Account
   acct = Account.create()
   print("Address:", acct.address)
   print("Private Key:", acct.key.hex())
   ```

2. **Bridge USDC to Polygon** — use [Polygon Bridge](https://wallet.polygon.technology) or buy USDC directly on Polygon via an exchange.

3. **Get MATIC for gas** — you need ~0.1 MATIC on Polygon for transaction fees. Most exchanges support direct Polygon withdrawals.

4. **Deposit USDC on Polymarket** — go to [polymarket.com](https://polymarket.com), connect your wallet, and deposit USDC. Note your **proxy wallet address** (shown in your Polymarket account settings) — this is your `POLY_FUNDER`.

---

## 4. Generate Polymarket API Keys

Polymarket API keys are derived from your private key. Use the py-clob-client SDK:

```python
from py_clob_client.client import ClobClient

# Replace with your private key (without 0x prefix)
client = ClobClient(
    "https://clob.polymarket.com",
    key="YOUR_PRIVATE_KEY_HERE",
    chain_id=137,
)

# This will derive or create API credentials
creds = client.derive_api_key()
print("API Key:       ", creds.api_key)
print("API Secret:    ", creds.api_secret)
print("API Passphrase:", creds.api_passphrase)
```

> **⚠️ Important:** Save these credentials securely. They are tied to your private key.

If `derive_api_key()` doesn't work, try `create_api_key()` instead.

---

## 5. Configure .env

```bash
cp .env.example .env
```

Edit `.env` and fill in all required values:

| Variable | Description | Required |
|----------|-------------|----------|
| `PRIVATE_KEY` | Your wallet private key (no 0x prefix) | ✅ |
| `POLY_API_KEY` | From step 4 | ✅ |
| `POLY_API_SECRET` | From step 4 | ✅ |
| `POLY_API_PASSPHRASE` | From step 4 | ✅ |
| `POLY_FUNDER` | Your Polymarket proxy wallet address | Optional |
| `POLYGON_RPC` | Alchemy/QuickNode RPC URL | Recommended |
| `STAKE_USDC` | USDC per trade (default: 10) | Optional |
| `MAX_DRAWDOWN_PERCENT` | Daily loss limit % (default: 30) | Optional |
| `DRY_RUN` | Start with `true`! | ✅ |
| `STRATEGY` | `arbitrage` or `directional` | Optional |
| `UNDERDOG_MODE` | `true`/`false` (default: false) | Optional |
| `PROXY` | HTTP proxy URL if geo-blocked | Optional |
| `ARB_THRESHOLD` | Max combined ask (default: 0.995) | Optional |

### Get a good RPC endpoint

Free public RPCs are unreliable. Get a free-tier endpoint from:
- [Alchemy](https://alchemy.com) — recommended
- [QuickNode](https://quicknode.com)
- [Infura](https://infura.io)

---

## 6. Dry Run Test

```bash
python bot.py
```

With `DRY_RUN=true`, the bot will:
- ✅ Load config and validate
- ✅ Skip USDC approval (simulated)
- ✅ Discover real BTC Up/Down markets from Gamma API
- ✅ Fetch real orderbook prices
- ✅ Calculate arbitrage / directional signals
- ✅ Print what it WOULD do, without placing any orders
- ✅ Respond to Ctrl+C cleanly

You should see output like:

```
12:00:00 │ INFO    │ 🔧 Loading configuration...
12:00:00 │ INFO    │ ✅ CLOB SDK client initialized
12:00:00 │ INFO    │ 🔸 DRY_RUN — skipping USDC approval check
12:00:00 │ INFO    │ 💰 USDC Balance: $1000.00
12:00:01 │ INFO    │ 🔍 Discovering BTC Up/Down markets...
12:00:01 │ INFO    │ 🎯 Found market: btc-updown-15m-... | Closes in 842s
12:00:01 │ INFO    │ 😴 Sleeping 827 seconds until T-15s
...
```

---

## 7. Go Live

Once you're confident the dry run works correctly:

1. Edit `.env` and set `DRY_RUN=false`
2. Start with a small `STAKE_USDC` (e.g., `5`)
3. Monitor the logs closely for the first few cycles:
   ```bash
   tail -f logs/bot_*.log
   ```

---

## 8. Deploy on a Linux VPS

### 8a. Server Setup

```bash
# SSH into your VPS
ssh user@your-server-ip

# Install Python 3.11+
sudo apt update && sudo apt install -y python3.11 python3.11-venv python3-pip

# Create a bot user (optional, for security)
sudo useradd -m -s /bin/bash polybot
sudo su - polybot

# Upload or clone the bot files
mkdir ~/polymarket-bot && cd ~/polymarket-bot
# Upload bot.py, requirements.txt, .env via scp or git
```

### 8b. Install Dependencies

```bash
cd ~/polymarket-bot
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 8c. Configure .env

```bash
cp .env.example .env
nano .env  # Fill in your values, set DRY_RUN=false when ready
```

### 8d. Create systemd Service

```bash
sudo tee /etc/systemd/system/polymarket-bot.service << 'EOF'
[Unit]
Description=Polymarket BTC Trading Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=polybot
WorkingDirectory=/home/polybot/polymarket-bot
Environment="PATH=/home/polybot/polymarket-bot/venv/bin:/usr/bin"
ExecStart=/home/polybot/polymarket-bot/venv/bin/python bot.py
Restart=on-failure
RestartSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
```

### 8e. Enable and Start

```bash
sudo systemctl daemon-reload
sudo systemctl enable polymarket-bot
sudo systemctl start polymarket-bot

# Check status
sudo systemctl status polymarket-bot

# View live logs
sudo journalctl -u polymarket-bot -f
```

### 8f. Monitor

```bash
# Bot logs (with timestamps)
tail -f /home/polybot/polymarket-bot/logs/bot_*.log

# Restart after config changes
sudo systemctl restart polymarket-bot

# Stop the bot
sudo systemctl stop polymarket-bot
```

---

## 9. Troubleshooting

| Issue | Solution |
|-------|----------|
| `Missing required .env variable` | Fill in all required fields in `.env` |
| `Web3 not connected` | Check `POLYGON_RPC` URL, try a different RPC provider |
| `USDC approval FAILED` | Ensure wallet has MATIC for gas (~0.01 MATIC needed) |
| `No active BTC Up/Down markets found` | Markets may not be running now; check Polymarket.com |
| `Order 401 error` | Regenerate API keys (step 4) — they may have expired |
| `httpx proxy error` | Verify `PROXY` URL format: `http://user:pass@host:port` |
| `ccxt Binance error` | Binance may be geo-blocked; only needed for `STRATEGY=directional` |

---

## 10. Honest Expectations

| Strategy | Expected Edge | Notes |
|----------|--------------|-------|
| **Arbitrage** | Near-deterministic when spread exists | Spreads are rare and small; competition is fierce |
| **Directional** | ~52-55% win rate | Slightly better than a coin flip; EMA/RSI is a weak signal on 15-min windows |

**Arbitrage is the real edge.** It only works when the combined price of UP + DOWN is meaningfully below $1.00 after fees. This doesn't happen often, and when it does, the window is short.

**Do not expect consistent daily profits.** This bot is a tool, not a money printer. Start small, monitor closely, and never risk more than you can afford to lose.
