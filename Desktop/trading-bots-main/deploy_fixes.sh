#!/bin/bash
# ═══════════════════════════════════════════════════════════════════
# deploy_fixes.sh — Deploy all fixes to production
# ═══════════════════════════════════════════════════════════════════
#
# Run as root: bash deploy_fixes.sh
#
# What this does:
#   1. Creates systemd services for spot/futures bots (replacing cron)
#   2. Deploys the new watchdog v2
#   3. Syncs system clock (fixes HMAC signature failures)
#   4. Disables old cron entries for spot/futures
#
# IMPORTANT: Review paths and edit them to match your setup before running!

set -euo pipefail

echo "═══════════════════════════════════════════════════════"
echo "  DEPLOYING TRADING BOT FIXES"
echo "═══════════════════════════════════════════════════════"

# ─── 1. Fix system clock (prevents KuCoin HMAC failures) ───────
echo ""
echo "[1/5] Syncing system clock..."
if command -v ntpdate &> /dev/null; then
    ntpdate pool.ntp.org 2>/dev/null || true
fi
# Enable ongoing NTP sync
timedatectl set-ntp true 2>/dev/null || true
echo "  ✅ Clock synced"


# ─── 2. Create systemd service for KuCoin Spot bot ─────────────
echo ""
echo "[2/5] Creating kucoin-spot.service..."

# >>> EDIT THESE PATHS TO MATCH YOUR SETUP <<<
SPOT_BOT_DIR="/root/bots/spot"
SPOT_BOT_SCRIPT="spot_bot.py"
SPOT_VENV=""  # e.g., "/root/bots/spot/venv/bin/python3" or leave empty for system python

SPOT_PYTHON="${SPOT_VENV:-/usr/bin/python3}"

cat > /etc/systemd/system/kucoin-spot.service << EOF
[Unit]
Description=KuCoin Spot Trading Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${SPOT_BOT_DIR}
ExecStart=${SPOT_PYTHON} ${SPOT_BOT_SCRIPT}
Restart=no
# IMPORTANT: Restart=no — the watchdog handles restarts, not systemd
# This prevents double-restart conflicts

# Environment
Environment=PYTHONUNBUFFERED=1
EnvironmentFile=-/root/bots/.env

# Resource limits
MemoryMax=512M
CPUQuota=50%

# Logging
StandardOutput=journal
StandardError=journal
SyslogIdentifier=kucoin-spot

[Install]
WantedBy=multi-user.target
EOF

echo "  ✅ kucoin-spot.service created"


# ─── 3. Create systemd service for KuCoin Futures bot ──────────
echo ""
echo "[3/5] Creating kucoin-futures.service..."

# >>> EDIT THESE PATHS TO MATCH YOUR SETUP <<<
FUTURES_BOT_DIR="/root/bots/futures"
FUTURES_BOT_SCRIPT="futures_bot.py"
FUTURES_VENV=""

FUTURES_PYTHON="${FUTURES_VENV:-/usr/bin/python3}"

cat > /etc/systemd/system/kucoin-futures.service << EOF
[Unit]
Description=KuCoin Futures Trading Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${FUTURES_BOT_DIR}
ExecStart=${FUTURES_PYTHON} ${FUTURES_BOT_SCRIPT}
Restart=no

Environment=PYTHONUNBUFFERED=1
EnvironmentFile=-/root/bots/.env

MemoryMax=512M
CPUQuota=50%

StandardOutput=journal
StandardError=journal
SyslogIdentifier=kucoin-futures

[Install]
WantedBy=multi-user.target
EOF

echo "  ✅ kucoin-futures.service created"


# ─── 4. Deploy watchdog v2 ─────────────────────────────────────
echo ""
echo "[4/5] Deploying watchdog v2..."

# Backup old watchdog
cp /root/watchdog/watchdog.py /root/watchdog/watchdog_v1_backup.py 2>/dev/null || true

# Copy new files (adjust source paths as needed)
# cp /path/to/connection_manager.py /root/bots/lib/connection_manager.py
# cp /path/to/watchdog_v2.py /root/watchdog/watchdog_v2.py

# Update watchdog service to use v2
cat > /etc/systemd/system/bot-watchdog.service << EOF
[Unit]
Description=Trading Bot Watchdog v2
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /root/watchdog/watchdog_v2.py
Restart=always
RestartSec=10

Environment=PYTHONUNBUFFERED=1
EnvironmentFile=-/root/bots/.env

StandardOutput=journal
StandardError=journal
SyslogIdentifier=bot-watchdog

[Install]
WantedBy=multi-user.target
EOF

echo "  ✅ Watchdog v2 service created"


# ─── 5. Disable old cron entries ──────────────────────────────
echo ""
echo "[5/5] Disabling old cron entries for spot/futures..."

# Comment out old cron entries (backup first)
if crontab -l 2>/dev/null | grep -q "spot\|futures"; then
    crontab -l > /tmp/crontab_backup_$(date +%Y%m%d).txt
    crontab -l | sed 's/^\(.*spot.*\)$/# DISABLED_BY_FIX: \1/' \
               | sed 's/^\(.*futures.*\)$/# DISABLED_BY_FIX: \1/' \
               | crontab -
    echo "  ✅ Old cron entries disabled (backup in /tmp/)"
else
    echo "  ℹ️  No spot/futures cron entries found"
fi


# ─── Reload and start ─────────────────────────────────────────
echo ""
echo "Reloading systemd..."
systemctl daemon-reload

echo ""
echo "═══════════════════════════════════════════════════════"
echo "  DEPLOYMENT COMPLETE"
echo "═══════════════════════════════════════════════════════"
echo ""
echo "Next steps:"
echo "  1. Edit paths in /etc/systemd/system/kucoin-spot.service"
echo "  2. Edit paths in /etc/systemd/system/kucoin-futures.service"
echo "  3. Copy connection_manager.py to your bots' lib directory"
echo "  4. Integrate ConnectionManager into each bot (see bot_integrations.py)"
echo "  5. Copy watchdog_v2.py to /root/watchdog/"
echo "  6. Test each bot individually:"
echo "       systemctl start kucoin-spot && journalctl -u kucoin-spot -f"
echo "  7. Start the new watchdog:"
echo "       systemctl restart bot-watchdog"
echo "  8. Monitor:"
echo "       tail -f /var/log/bot_watchdog.log"
echo ""
echo "CRITICAL: Set Restart=no in bot services — let the watchdog handle restarts!"
echo ""
