#!/usr/bin/env python3
"""
KuCoin Trading Bot - Bollinger Band Mean Reversion + Dual Mode
Cron-based execution (runs once per minute, exits after check)

Strategy from memory file - Feb 15, 2026
"""

import os
import sys
import json
import time
import logging
import requests
import pandas as pd
import numpy as np
import hmac
import hashlib
import base64
import fcntl
import psutil
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

# JSON Sanitizer - converts numpy types to native Python types
def sanitize_for_json(obj):
    """Convert numpy/pandas types to native Python types for JSON serialization"""
    if isinstance(obj, dict):
        return {k: sanitize_for_json(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [sanitize_for_json(v) for v in obj]
    elif isinstance(obj, (np.bool_)):
        return bool(obj)
    elif isinstance(obj, (np.integer, np.int64, np.int32)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float64, np.float32)):
        return float(obj)
    elif isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    return obj

# Setup logging
os.makedirs('logs', exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(message)s',
    handlers=[
        logging.FileHandler('logs/cron.log'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# Load environment
load_dotenv()

# State files
STATE_FILE = 'state/bot_state.json'
POSITION_FILE = 'state/position.json'
DAILY_FILE = 'state/daily_stats.json'
SQUEEZE_LOG_FILE = 'logs/squeeze_stats.log'
DRAWDOWN_LOG_FILE = 'logs/drawdown_guard.log'
SQUEEZE_OUTCOMES_FILE = 'logs/squeeze_outcomes.log'

class KuCoinAPI:
    def __init__(self):
        self.api_key = os.getenv('KUCOIN_API_KEY')
        self.api_secret = os.getenv('KUCOIN_API_SECRET')
        self.api_passphrase = os.getenv('KUCOIN_API_PASSPHRASE')
        self.base_url = "https://api.kucoin.com"
    
    def _sign(self, timestamp, method, endpoint, body=''):
        str_for_sign = timestamp + method.upper() + endpoint + body
        signature = base64.b64encode(
            hmac.new(self.api_secret.encode(), str_for_sign.encode(), hashlib.sha256).digest()
        ).decode()
        passphrase = base64.b64encode(
            hmac.new(self.api_secret.encode(), self.api_passphrase.encode(), hashlib.sha256).digest()
        ).decode()
        return signature, passphrase
    
    def get_klines(self, symbol, interval='15min', limit=50):
        """Get candlestick data"""
        url = f"{self.base_url}/api/v1/market/candles?symbol={symbol}&type={interval}&limit={limit}"
        r = requests.get(url, timeout=10)
        data = r.json()['data']
        # KuCoin returns: [timestamp, open, close, high, low, volume, turnover]
        df = pd.DataFrame(data, columns=['timestamp', 'open', 'close', 'high', 'low', 'volume', 'turnover'])
        df = df.astype({'open': float, 'close': float, 'high': float, 'low': float, 'volume': float})
        df = df.iloc[::-1]  # Reverse to chronological order
        return df
    
    def get_price(self, symbol):
        url = f"{self.base_url}/api/v1/market/orderbook/level1?symbol={symbol}"
        r = requests.get(url, timeout=10)
        data = r.json()['data']
        return float(data['price']), float(data.get('bestBid', 0)), float(data.get('bestAsk', 0))
    
    def get_balance(self, currency='USDT'):
        now = str(int(time.time() * 1000))
        endpoint = "/api/v1/accounts"
        sig, passphrase = self._sign(now, "GET", endpoint)
        headers = {
            "KC-API-KEY": self.api_key,
            "KC-API-SIGN": sig,
            "KC-API-TIMESTAMP": now,
            "KC-API-PASSPHRASE": passphrase,
            "KC-API-KEY-VERSION": "2"
        }
        r = requests.get(f"{self.base_url}{endpoint}", headers=headers, timeout=10)
        for acc in r.json().get('data', []):
            if acc.get('currency') == currency and acc.get('type') == 'trade':
                return float(acc.get('available', 0))
        return 0.0
    
    def place_order(self, symbol, side, size):
        now = str(int(time.time() * 1000))
        endpoint = "/api/v1/orders"
        body = json.dumps({
            "clientOid": str(int(time.time() * 1000)),
            "side": side,
            "symbol": symbol,
            "type": "market",
            "size": str(round(size, 6))
        })
        sig, passphrase = self._sign(now, "POST", endpoint, body)
        headers = {
            "KC-API-KEY": self.api_key,
            "KC-API-SIGN": sig,
            "KC-API-TIMESTAMP": now,
            "KC-API-PASSPHRASE": passphrase,
            "KC-API-KEY-VERSION": "2",
            "Content-Type": "application/json"
        }
        r = requests.post(f"{self.base_url}{endpoint}", headers=headers, data=body, timeout=10)
        return r.json()

class TradingBot:
    def __init__(self):
        self.symbol = 'BTC-USDT'
        self.api = KuCoinAPI()
        
        # Telegram
        self.telegram_token = os.getenv('TELEGRAM_BOT_TOKEN')
        self.telegram_chat = os.getenv('TELEGRAM_CHAT_ID')
        
        # Load state
        self.state = self.load_state()
        self.position = self.load_position()
        self.daily = self.load_daily()
    
    def load_state(self):
        defaults = {
            'consecutive_losses': 0,
            'circuit_breaker_until': None,
            'high_24h': None,
            'low_24h': None,
            'last_trade_time': None,
            'squeeze_start_time': None,
            'squeeze_breakout_triggered': False,
            'in_squeeze': False,
            'last_bb_width': None,
            'squeeze_start_price': None,  # Price when squeeze started
            'squeeze_end_alert_sent': False,  # Track if squeeze end alert was already sent
            'daily_trades': 0,  # Track daily trade count
            'last_trade_date': None  # For daily reset
        }
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, 'r') as f:
                state = json.load(f)
                # Merge with defaults to handle missing keys
                for key, value in defaults.items():
                    if key not in state:
                        state[key] = value
                return state
        return defaults
    
    def save_state(self):
        with open(STATE_FILE, 'w') as f:
            json.dump(sanitize_for_json(self.state), f, indent=2)
    
    def load_position(self):
        if os.path.exists(POSITION_FILE):
            with open(POSITION_FILE, 'r') as f:
                return json.load(f)
        return None
    
    def save_position(self):
        if self.position:
            with open(POSITION_FILE, 'w') as f:
                json.dump(sanitize_for_json(self.position), f, indent=2)
        elif os.path.exists(POSITION_FILE):
            os.remove(POSITION_FILE)
    
    def load_daily(self):
        if os.path.exists(DAILY_FILE):
            with open(DAILY_FILE, 'r') as f:
                data = json.load(f)
                # Reset if new day
                if data.get('date') != datetime.now(timezone.utc).strftime('%Y-%m-%d'):
                    return self.new_daily()
                return data
        return self.new_daily()
    
    def new_daily(self):
        return {
            'date': datetime.now(timezone.utc).strftime('%Y-%m-%d'),
            'trades': 0,
            'wins': 0,
            'losses': 0,
            'pnl': 0.0,
            'hold_times': []
        }
    
    def save_daily(self):
        with open(DAILY_FILE, 'w') as f:
            json.dump(sanitize_for_json(self.daily), f, indent=2)
    
    def log_drawdown_guard(self, reason, daily_pnl):
        """Log drawdown guard trigger to file"""
        timestamp = datetime.now(timezone.utc).isoformat()
        log_entry = {
            'timestamp': timestamp,
            'reason': reason,
            'daily_pnl': round(daily_pnl, 2),
            'consecutive_losses': self.state.get('consecutive_losses', 0),
            'balance_at_trigger': self.api.get_balance('USDT')
        }
        with open(DRAWDOWN_LOG_FILE, 'a') as f:
            f.write(json.dumps(log_entry) + '\n')
        logger.info(f"DRAWDOWN_GUARD TRIGGERED: {reason} | Daily PnL: ${daily_pnl:+.2f}")
    
    def check_drawdown_guard(self):
        """
        Check if drawdown guard should trigger
        Returns: (bool, str) - (should_stop, reason)
        """
        now = datetime.now(timezone.utc)
        
        # Check if we need to reset at midnight UTC
        if 'drawdown_guard_until' in self.state and self.state['drawdown_guard_until']:
            reset_time = datetime.fromisoformat(self.state['drawdown_guard_until'])
            if now >= reset_time:
                # Reset for new day
                self.state['drawdown_guard_until'] = None
                self.state['consecutive_losses'] = 0
                self.save_state()
                logger.info("DRAWDOWN_GUARD: Reset for new day (00:00 UTC)")
                return False, None
            else:
                # Still in guard period
                return True, "Daily drawdown limit reached - waiting for 00:00 UTC"
        
        # Check 3 consecutive losses
        consecutive_losses = self.state.get('consecutive_losses', 0)
        if consecutive_losses >= 3:
            # Calculate reset time (next 00:00 UTC)
            tomorrow = now + timedelta(days=1)
            reset_time = tomorrow.replace(hour=0, minute=0, second=0, microsecond=0)
            self.state['drawdown_guard_until'] = reset_time.isoformat()
            self.save_state()
            
            reason = "3 consecutive losing trades"
            self.log_drawdown_guard(reason, self.daily.get('pnl', 0))
            
            # Send Telegram alert
            self.send_telegram(
                f"⚠️ <b>DRAWDOWN GUARD</b>\n"
                f"Trading paused until 00:00 UTC\n"
                f"Reason: {reason}\n"
                f"Losses today: {self.daily.get('losses', 0)}\n"
                f"Daily PnL: ${self.daily.get('pnl', 0):+.2f}"
            )
            return True, reason
        
        # NEW: Check 2.5% daily loss (was 3%)
        balance = self.api.get_balance('USDT')
        daily_pnl = self.daily.get('pnl', 0)
        
        # Calculate 2.5% of current balance (or $55 starting balance, whichever is higher)
        threshold_balance = max(balance, 55)  # $55 is approximate starting balance
        max_loss_threshold = threshold_balance * 0.025  # 2.5%
        
        if daily_pnl <= -max_loss_threshold:
            # Calculate reset time (next 00:00 UTC)
            tomorrow = now + timedelta(days=1)
            reset_time = tomorrow.replace(hour=0, minute=0, second=0, microsecond=0)
            self.state['drawdown_guard_until'] = reset_time.isoformat()
            self.save_state()
            
            reason = f"2.5% daily loss limit (${max_loss_threshold:.2f})"
            self.log_drawdown_guard(reason, daily_pnl)
            
            # Send Telegram alert
            self.send_telegram(
                f"⚠️ <b>DRAWDOWN GUARD</b>\n"
                f"Trading paused until 00:00 UTC\n"
                f"Reason: {reason}\n"
                f"Daily PnL: ${daily_pnl:+.2f}\n"
                f"Threshold: -${max_loss_threshold:.2f}"
            )
            return True, reason
        
        return False, None
    
    def send_telegram(self, message):
        try:
            url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
            requests.post(url, json={
                "chat_id": self.telegram_chat,
                "text": message,
                "parse_mode": "HTML"
            }, timeout=10)
        except Exception as e:
            logger.error(f"Telegram error: {e}")
    
    def log_squeeze_stats(self, duration_hours, breakout_direction, price_at_breakout, trade_entered, entry_price=None, squeeze_start_price=None):
        """Log post-squeeze statistics for analysis"""
        timestamp = datetime.now(timezone.utc).isoformat()
        
        # Calculate price change if we have start price
        price_change_pct = None
        if squeeze_start_price and price_at_breakout:
            price_change_pct = round(((price_at_breakout - squeeze_start_price) / squeeze_start_price) * 100, 2)
        
        stats = {
            'timestamp': timestamp,
            'duration_hours': round(duration_hours, 2),
            'breakout_direction': breakout_direction,
            'squeeze_start_price': squeeze_start_price,
            'price_at_breakout': price_at_breakout,
            'price_change_pct': price_change_pct,
            'trade_entered': trade_entered,
            'entry_price': entry_price
        }
        
        # Log to file
        with open(SQUEEZE_LOG_FILE, 'a') as f:
            f.write(json.dumps(stats) + '\n')
        
        # Log to main logger
        trade_info = f" | Entry: ${entry_price:,.2f}" if trade_entered and entry_price else " | No trade"
        change_info = f" | Change: {price_change_pct:+.2f}%" if price_change_pct is not None else ""
        logger.info(f"SQUEEZE_STATS: Duration={duration_hours:.2f}h | Direction={breakout_direction}{change_info} | Price=${price_at_breakout:,.2f}{trade_info}")
        
        # Telegram alert for squeeze resolution
        direction_emoji = "🟢 UP" if breakout_direction == "UP" else "🔴 DOWN" if breakout_direction == "DOWN" else "⚪ FLAT"
        trade_status = "✅ TRADE ENTERED" if trade_entered else "❌ NO TRADE"
        change_str = f"({price_change_pct:+.2f}%)" if price_change_pct is not None else ""
        
        self.send_telegram(
            f"📊 <b>SQUEEZE RESOLVED</b>\n"
            f"Duration: {duration_hours:.1f} hours\n"
            f"Direction: {direction_emoji} {change_str}\n"
            f"Price: ${price_at_breakout:,.2f}\n"
            f"Status: {trade_status}"
            + (f"\nEntry: ${entry_price:,.2f}" if trade_entered and entry_price else "")
        )
    
    def log_simulated_trade(self, entry_price, exit_price, duration_hours, reason="6h_not_met"):
        """Log what would have happened if we traded without the 6h minimum"""
        pnl_pct = ((exit_price - entry_price) / entry_price) * 100
        pnl_usd = 50 * (pnl_pct / 100)  # Assume $50 position
        
        sim_trade = {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'type': 'simulated',
            'entry_price': entry_price,
            'exit_price': exit_price,
            'duration_hours': duration_hours,
            'pnl_pct': round(pnl_pct, 2),
            'pnl_usd': round(pnl_usd, 2),
            'reason_skipped': reason
        }
        
        # Log to separate file
        sim_log_file = 'logs/simulated_trades.log'
        with open(sim_log_file, 'a') as f:
            f.write(json.dumps(sim_trade) + '\n')
        
        logger.info(f"SIMULATED_TRADE: Entry=${entry_price:,.2f} Exit=${exit_price:,.2f} PnL={pnl_pct:+.2f}% (${pnl_usd:+.2f}) Duration={duration_hours:.1f}h")
    
    def log_squeeze_outcome(self, duration_hours, direction, price_change_pct, price_at_resolution, 
                            upper_bb, lower_bb, rsi_15m, trade_taken, reason_skipped):
        """Log detailed squeeze outcome for evaluating entry condition strictness"""
        timestamp = datetime.now(timezone.utc).isoformat()
        
        outcome = {
            'timestamp': timestamp,
            'duration_hours': round(duration_hours, 2),
            'direction': direction,
            'price_change_pct': round(price_change_pct, 2),
            'price_at_resolution': round(price_at_resolution, 2),
            'upper_bb': round(upper_bb, 2),
            'price_broke_upper_bb': price_at_resolution > upper_bb,
            'lower_bb': round(lower_bb, 2),
            'price_broke_lower_bb': price_at_resolution < lower_bb,
            'rsi_15m': round(rsi_15m, 1) if rsi_15m else None,
            'trade_taken': trade_taken,
            'reason_skipped': reason_skipped
        }
        
        with open(SQUEEZE_OUTCOMES_FILE, 'a') as f:
            f.write(json.dumps(outcome) + '\n')
        
        # Log summary
        broke_upper = "✓" if outcome['price_broke_upper_bb'] else "✗"
        broke_lower = "✓" if outcome['price_broke_lower_bb'] else "✗"
        logger.info(f"SQUEEZE_OUTCOME: {duration_hours:.2f}h {direction} | Price=${price_at_resolution:,.2f} | UpperBB={broke_upper} LowerBB={broke_lower} | Trade={'YES' if trade_taken else 'NO'} ({reason_skipped})")
    
    def calculate_bb(self, df, period=20, std_dev=2):
        """Calculate Bollinger Bands"""
        df['sma'] = df['close'].rolling(window=period).mean()
        df['std'] = df['close'].rolling(window=period).std()
        df['upper'] = df['sma'] + (df['std'] * std_dev)
        df['lower'] = df['sma'] - (df['std'] * std_dev)
        df['bb_width'] = (df['upper'] - df['lower']) / df['sma']
        return df
    
    def calculate_rsi(self, df, period=14):
        """Calculate RSI"""
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        df['rsi'] = 100 - (100 / (1 + rs))
        return df
    
    def calculate_ema(self, df, period):
        df[f'ema_{period}'] = df['close'].ewm(span=period, adjust=False).mean()
        return df
    
    def calculate_atr(self, df, period=14):
        """NEW: Calculate ATR"""
        high_low = df['high'] - df['low']
        high_close = np.abs(df['high'] - df['close'].shift())
        low_close = np.abs(df['low'] - df['close'].shift())
        ranges = pd.concat([high_low, high_close, low_close], axis=1)
        true_range = np.max(ranges, axis=1)
        df['atr'] = true_range.rolling(period).mean()
        return df
    
    def log_trade_journal(self, trade_data):
        """NEW: Log trade to journal"""
        try:
            journal_file = 'trade_log.json'
            entry = {
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'balance': self.api.get_balance('USDT'),
                **trade_data
            }
            with open(journal_file, 'a') as f:
                f.write(json.dumps(entry) + '\n')
        except Exception as e:
            logger.debug(f"Journal log error: {e}")
    
    def get_signal_strength(self, df_15m, current):
        """Determine position size based on signal strength"""
        latest = df_15m.iloc[-1]
        rsi = latest['rsi']
        volume_ratio = latest['volume'] / df_15m['volume'].rolling(20).mean().iloc[-1]
        
        # LONG signals - oversold conditions
        # Strong LONG: RSI < 25 + volume > 2x + clean lower BB touch
        if rsi < 25 and volume_ratio > 2.0 and current['price'] <= latest['lower'] * 1.001:
            return 'strong_long', 0.25  # 25% of balance (adjusted for 1.2% SL)
        # Normal LONG: RSI < 35 + volume > 1x
        elif rsi < 35 and volume_ratio > 1.0:
            return 'normal_long', 0.18  # 18% of balance (adjusted for 1.2% SL)
        
        # SHORT signals - overbought conditions
        # Strong SHORT: RSI > 75 + volume > 2x + clean upper BB touch
        elif rsi > 75 and volume_ratio > 2.0 and current['price'] >= latest['upper'] * 0.999:
            return 'strong_short', 0.35  # 35% of balance (adjusted for 1.2% SL)
        # Normal SHORT: RSI > 70 + volume > 1x
        elif rsi > 70 and volume_ratio > 1.0:
            return 'normal_short', 0.20  # 20% of balance (adjusted for 1.2% SL)
        
        else:
            return 'weak', 0
    
    def check_breakout(self, current_price):
        """Check if price broke 24h range"""
        if self.state['high_24h'] is None or self.state['low_24h'] is None:
            return False
        
        upper = self.state['high_24h'] * 1.005
        lower = self.state['low_24h'] * 0.995
        
        if current_price > upper or current_price < lower:
            return True
        return False
    
    def check_cooldown(self):
        """Check if we're in cooldown period"""
        if self.state['last_trade_time']:
            last = datetime.fromisoformat(self.state['last_trade_time'])
            # NEW: 20min cooldown (was 10)
            if datetime.now(timezone.utc) - last < timedelta(minutes=20):
                return True
        return False
    
    def execute_buy(self, price, signal_strength, size_pct):
        """Execute buy order with signal score"""
        balance = self.api.get_balance('USDT')
        
        if balance < 25:
            logger.warning(f"Drawdown protection: Balance ${balance:.2f} below $25")
            self.send_telegram(f"🛑 <b>DRAWDOWN ALERT</b>\nBalance: ${balance:.2f}\nTrading halted.")
            return False
        
        # Max $35 per trade
        trade_size_usd = min(balance * size_pct, 35)
        btc_size = trade_size_usd / price
        
        logger.info(f"BUY signal: {signal_strength} | Size: ${trade_size_usd:.2f} | BTC: {btc_size:.6f}")
        
        result = self.api.place_order(self.symbol, 'buy', btc_size)
        
        if result.get('data'):
            self.position = {
                'entry_price': price,
                'size': btc_size,
                'entry_time': datetime.now(timezone.utc).isoformat(),
                'signal_type': signal_strength,
                'highest_price': price,
                'partial_sold': False
            }
            self.save_position()
            
            self.state['last_trade_time'] = datetime.now(timezone.utc).isoformat()
            self.save_state()
            
            # WIDENED: 1.2% stop loss (was 0.8%)
            sl_price = price * 0.988
            
            self.send_telegram(
                f"🚀 <b>BUY EXECUTED</b>\n"
                f"Type: {signal_strength.upper()}\n"
                f"Price: ${price:,.2f}\n"
                f"Size: {btc_size:.6f} BTC (${trade_size_usd:.2f})\n"
                f"SL: ${sl_price:,.2f} (1.2%)\n"
                f"Strategy: Bollinger Mean Reversion"
            )
            logger.info(f"✅ BUY executed at ${price:,.2f}")
            
            # Log to trade journal
            self.log_trade_journal({
                'action': 'BUY',
                'price': price,
                'size': btc_size,
                'usd': trade_size_usd,
                'signal_type': signal_strength
            })
            return True
        else:
            logger.error(f"❌ Buy failed: {result}")
            return False
    
    def execute_short_sell(self, price, signal_strength, size_pct):
        """Execute short sell order for mean reversion (overbought conditions)"""
        balance = self.api.get_balance('USDT')
        
        if balance < 25:
            logger.warning(f"Drawdown protection: Balance ${balance:.2f} below $25")
            self.send_telegram(f"🛑 <b>DRAWDOWN ALERT</b>\nBalance: ${balance:.2f}\nTrading halted.")
            return False
        
        # For short selling, we need margin/futures - spot doesn't support true shorts
        logger.warning("SHORT signal detected but spot trading doesn't support short selling")
        logger.info(f"SHORT signal: {signal_strength} | Price: ${price:,.2f} | RSI > 70")
        
        self.send_telegram(
            f"📉 <b>SHORT SIGNAL</b> (Not executed - Spot only)\n"
            f"Type: {signal_strength.upper()}\n"
            f"Price: ${price:,.2f}\n"
            f"Signal: Overbought (RSI > 70)\n"
            f"Note: Switch to KuCoin Futures for short execution"
        )
        
        return False  # Not executed on spot
    
    def execute_sell(self, price, reason):
        """Execute sell order"""
        if not self.position:
            return False
        
        btc_balance = self.api.get_balance('BTC')
        if btc_balance <= 0:
            logger.warning("No BTC to sell, clearing position")
            self.position = None
            self.save_position()
            return False
        
        size = min(self.position['size'], btc_balance)
        
        logger.info(f"SELL: {reason} | Price: ${price:,.2f} | Size: {size:.6f} BTC")
        
        result = self.api.place_order(self.symbol, 'sell', size)
        
        if result.get('data'):
            entry = self.position['entry_price']
            pnl_pct = (price - entry) / entry * 100
            pnl_usd = size * price - size * entry
            
            entry_time = datetime.fromisoformat(self.position['entry_time'])
            hold_time = datetime.now(timezone.utc) - entry_time
            
            # Update daily stats
            self.daily['trades'] += 1
            self.daily['pnl'] += pnl_usd
            self.daily['hold_times'].append(hold_time.total_seconds() / 60)
            if pnl_usd > 0:
                self.daily['wins'] += 1
                self.state['consecutive_losses'] = 0
            else:
                self.daily['losses'] += 1
                self.state['consecutive_losses'] += 1
            
            self.save_daily()
            self.save_state()
            
            emoji = "🟢" if pnl_usd > 0 else "🔴"
            
            self.send_telegram(
                f"{emoji} <b>SELL EXECUTED</b>\n"
                f"Price: ${price:,.2f}\n"
                f"PnL: {pnl_pct:+.2f}% (${pnl_usd:+.2f})\n"
                f"Hold: {hold_time}\n"
                f"Reason: {reason}"
            )
            
            # First trade report
            if self.daily['trades'] == 1:
                self.send_telegram(
                    f"📊 <b>FIRST TRADE REPORT</b>\n"
                    f"Entry: ${entry:,.2f}\n"
                    f"Exit: ${price:,.2f}\n"
                    f"PnL: {pnl_pct:+.2f}% (${pnl_usd:+.2f})\n"
                    f"Hold: {hold_time}\n"
                    f"Signal: {self.position.get('signal_type', 'unknown')}"
                )
            
            logger.info(f"✅ SELL executed | PnL: {pnl_pct:+.2f}%")
            
            self.position = None
            self.save_position()
            
            # Circuit breaker check
            if self.state['consecutive_losses'] >= 3:
                self.state['circuit_breaker_until'] = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat()
                self.send_telegram(f"⚠️ <b>CIRCUIT BREAKER</b>\n3 consecutive losses. Trading paused for 6 hours.")
                self.save_state()
            
            return True
        else:
            logger.error(f"❌ Sell failed: {result}")
            return False
    
    def run(self):
        try:
            # Check drawdown guard first (before any trading logic)
            guard_active, guard_reason = self.check_drawdown_guard()
            if guard_active:
                logger.info(f"DRAWDOWN GUARD ACTIVE: {guard_reason}")
                return  # Exit early - no trading allowed
            
            # Get market data
            df_15m = self.api.get_klines(self.symbol, '15min', 50)
            df_1h = self.api.get_klines(self.symbol, '1hour', 30)
            
            # NEW: Fetch 5m data for multi-timeframe RSI
            df_5m = self.api.get_klines(self.symbol, '5min', 50)
            df_5m = self.calculate_rsi(df_5m, 14)
            
            # Calculate indicators
            df_15m = self.calculate_bb(df_15m)
            df_15m = self.calculate_rsi(df_15m, 14)
            df_15m = self.calculate_ema(df_15m, 9)
            df_15m = self.calculate_ema(df_15m, 21)
            df_15m = self.calculate_ema(df_15m, 200)
            # ATR calculation
            df_15m = self.calculate_atr(df_15m, 14)
            
            df_1h = self.calculate_rsi(df_1h, 14)
            
            # Daily reset check - reset daily_trades if new day
            current_date = datetime.now(timezone.utc).strftime('%Y-%m-%d')
            if self.state.get('last_trade_date') != current_date:
                self.state['daily_trades'] = 0
                self.state['last_trade_date'] = current_date
                self.save_state()
                logger.info(f"Daily trade count reset for {current_date}")
            
            # Get current price
            price, bid, ask = self.api.get_price(self.symbol)
            spread = (ask - bid) / price if bid > 0 else 0
            
            latest = df_15m.iloc[-1]
            rsi_15m = latest['rsi']
            rsi_1h = df_1h['rsi'].iloc[-1]
            bb_width = latest['bb_width']
            
            # Update 24h range
            if self.state['high_24h'] is None or price > self.state['high_24h']:
                self.state['high_24h'] = price
            if self.state['low_24h'] is None or price < self.state['low_24h']:
                self.state['low_24h'] = price
            self.save_state()
            
            # Track squeeze duration (threshold: 0.008 - loosened for more trades)
            was_in_squeeze = self.state.get('in_squeeze', False)
            last_bb_width = self.state.get('last_bb_width')
            squeeze_threshold = 0.008  # CHANGED: Was 0.015
            squeeze_fallback_hours = 6  # RSI-only mode after 6 hours
            
            # Calculate squeeze duration if in squeeze
            squeeze_duration_hours = 0
            if self.state.get('squeeze_start_time'):
                squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                squeeze_duration = datetime.now(timezone.utc) - squeeze_start
                squeeze_duration_hours = squeeze_duration.total_seconds() / 3600
            
            # Determine mode: NORMAL, SQUEEZE, or RSI_FALLBACK
            if bb_width < squeeze_threshold:
                if squeeze_duration_hours >= squeeze_fallback_hours:
                    current_mode = "RSI_FALLBACK"
                else:
                    current_mode = "SQUEEZE"
            else:
                current_mode = "RANGE"
            
            if bb_width < squeeze_threshold:
                # Entering or continuing squeeze
                if not was_in_squeeze:
                    # Just entered squeeze - NEW SQUEEZE CYCLE
                    self.state['squeeze_start_time'] = datetime.now(timezone.utc).isoformat()
                    self.state['squeeze_start_price'] = price  # Capture price at squeeze start
                    self.state['in_squeeze'] = True
                    self.state['squeeze_breakout_triggered'] = False  # Ensure reset for new cycle
                    self.state['squeeze_end_alert_sent'] = False  # Reset alert flag for new squeeze
                    # Send alert only once per squeeze (persist flag in state)
                    if not self.state.get('squeeze_alerted', False):
                        self.send_telegram(f"📊 <b>SQUEEZE STARTED</b>\nBB Width: {bb_width:.4f}\nThreshold: {squeeze_threshold}\nWaiting for {squeeze_fallback_hours}h before RSI fallback...")
                        self.state['squeeze_alerted'] = True
                        self.save_state()
                    squeeze_hours = 0
                    logger.info(f"SQUEEZE STARTED - BB width: {bb_width:.4f} | Price: ${price:,.2f}")
                else:
                    # Continuing squeeze - check if we've hit 2 hours (changed from 6)
                    if self.state['squeeze_start_time'] and not self.state['squeeze_breakout_triggered']:
                        squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                        squeeze_duration = datetime.now(timezone.utc) - squeeze_start
                        squeeze_hours = squeeze_duration.total_seconds() / 3600
                        if squeeze_duration >= timedelta(hours=2):
                            self.state['squeeze_breakout_triggered'] = True
                            logger.info(f"🚨 SQUEEZE BREAKOUT ELIGIBLE - Duration: {squeeze_duration} - Ready to act when BB expands!")
                            self.send_telegram(f"🚨 <b>SQUEEZE BREAKOUT ALERT</b>\nBB width has been < 0.015 for {squeeze_hours:.1f} hours.\nReady to enter trade when volatility returns!")
            else:
                # BB width >= 0.015 - squeeze ending or no squeeze
                # Reset squeeze alerted flag when not in squeeze
                if self.state.get('squeeze_alerted', False):
                    self.state['squeeze_alerted'] = False
                    self.save_state()
                if was_in_squeeze and self.state['squeeze_start_time']:
                    # Squeeze is ending - calculate stats
                    squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                    squeeze_duration = datetime.now(timezone.utc) - squeeze_start
                    squeeze_hours = squeeze_duration.total_seconds() / 3600
                    
                    # Determine breakout direction: compare price at squeeze START vs END
                    squeeze_start_price = self.state.get('squeeze_start_price', price)
                    price_change = price - squeeze_start_price
                    price_change_pct = (price_change / squeeze_start_price) * 100 if squeeze_start_price else 0
                    
                    if price_change_pct > 0.5:  # Price moved up > 0.5%
                        breakout_direction = "UP"
                    elif price_change_pct < -0.5:  # Price moved down > 0.5%
                        breakout_direction = "DOWN"
                    else:
                        breakout_direction = "FLAT"
                    
                    logger.info(f"SQUEEZE ENDED - Duration: {squeeze_hours:.2f}h | Start: ${squeeze_start_price:,.2f} | End: ${price:,.2f} | Change: {price_change_pct:+.2f}% | Direction: {breakout_direction}")
                    
                    # Only log squeezes lasting >= 1 hour (filter out micro-squeezes)
                    if squeeze_hours >= 1.0 and not self.state.get('squeeze_end_alert_sent', False):
                        # Check if this would have been a simulated trade (1-2h squeeze with UP breakout)
                        if squeeze_hours < 2.0 and breakout_direction == "UP":
                            # Log simulated trade - what we missed by requiring 2h
                            self.log_simulated_trade(
                                entry_price=squeeze_start_price,
                                exit_price=price,
                                duration_hours=squeeze_hours,
                                reason="2h_minimum_not_met"
                            )
                        
                        # Determine why trade was skipped
                        reason_skipped = "unknown"
                        trade_taken = False
                        if not self.state.get('squeeze_breakout_triggered'):
                            reason_skipped = "duration_under_2h"
                        elif price <= latest['upper']:
                            reason_skipped = "price_below_upper_bb"
                        elif rsi_15m > 70:
                            reason_skipped = "rsi_overbought"
                        elif rsi_1h > 65:
                            reason_skipped = "rsi_1h_overbought"
                        else:
                            trade_taken = True
                            reason_skipped = "trade_executed"
                        
                        self.log_squeeze_stats(
                            duration_hours=squeeze_hours,
                            breakout_direction=breakout_direction,
                            price_at_breakout=price,
                            trade_entered=trade_taken,
                            entry_price=None,
                            squeeze_start_price=squeeze_start_price
                        )
                        
                        # Mark alert as sent to prevent duplicate notifications
                        self.state['squeeze_end_alert_sent'] = True
                        self.save_state()
                        
                        # Log detailed outcome for entry condition analysis
                        self.log_squeeze_outcome(
                            duration_hours=squeeze_hours,
                            direction=breakout_direction,
                            price_change_pct=price_change_pct,
                            price_at_resolution=price,
                            upper_bb=latest['upper'],
                            lower_bb=latest['lower'],
                            rsi_15m=rsi_15m,
                            trade_taken=trade_taken,
                            reason_skipped=reason_skipped
                        )
                    else:
                        logger.info(f"Micro-squeeze ({squeeze_hours:.2f}h) - not logged")
                
                # Reset squeeze tracking for next cycle
                self.state['in_squeeze'] = False
                self.state['squeeze_start_time'] = None
                self.state['squeeze_start_price'] = None
                self.state['squeeze_breakout_triggered'] = False  # CRITICAL: Reset for next squeeze
                self.state['squeeze_end_alert_sent'] = False  # CRITICAL: Reset alert flag for next squeeze
            
            # Store current BB width for next cycle
            self.state['last_bb_width'] = bb_width
            self.save_state()
            
            # Log status with enhanced mode display
            pos = f"| POS: ${self.position['entry_price']:,.0f}" if self.position else ""
            
            # Show current mode with RSI_FALLBACK indicator
            if current_mode == "RSI_FALLBACK":
                mode_str = "RSI_FALLBACK"
            elif current_mode == "SQUEEZE":
                mode_str = f"SQUEEZE ({squeeze_duration_hours:.1f}h)"
            else:
                mode_str = "RANGE"
            
            logger.info(f"BB Width: {bb_width:.4f} | RSI(15m): {rsi_15m:.1f} | RSI(1h): {rsi_1h:.1f} | Mode: {mode_str} | Spread: {spread:.4f} {pos}")
            
            # Telegram alert for RSI_FALLBACK mode change only
            last_mode = self.state.get('last_trading_mode', '')
            if last_mode != current_mode:
                if current_mode == 'RSI_FALLBACK':
                    self.send_telegram(f"🔄 <b>MODE CHANGE: RSI FALLBACK</b>\nSqueeze for {squeeze_duration_hours:.1f}h\nNow trading RSI-only signals\nBB Width: {bb_width:.4f}")
                self.state['last_trading_mode'] = current_mode
                self.save_state()
            
            # Check circuit breaker
            if self.state['circuit_breaker_until']:
                until = datetime.fromisoformat(self.state['circuit_breaker_until'])
                if datetime.now(timezone.utc) < until:
                    logger.info(f"Circuit breaker active until {until}")
                    return
                else:
                    self.state['circuit_breaker_until'] = None
                    self.save_state()
            
            # Check daily trade limit
            if self.daily['trades'] >= 3:
                logger.info("Daily trade limit (3) reached")
                return
            
            # Check cooldown
            if self.check_cooldown():
                logger.info("In cooldown period (20 min)")
                return
            
            # Check breakout
            if self.check_breakout(price):
                if self.position:
                    self.execute_sell(price, "BREAKOUT - 24h range broken")
                self.send_telegram(f"⚠️ <b>BREAKOUT ALERT</b>\nPrice ${price:,.2f} broke 24h range")
                return
            
            # Manage existing position
            if self.position:
                entry = self.position['entry_price']
                pos_type = self.position.get('type', 'NORMAL')
                
                # Update highest/lowest price for trailing stop
                if pos_type.startswith('RSI_FALLBACK_SHORT'):
                    if price < self.position.get('lowest_price', entry):
                        self.position['lowest_price'] = price
                        self.save_position()
                else:
                    if price > self.position.get('highest_price', entry):
                        self.position['highest_price'] = price
                        self.save_position()
                
                pnl_pct = (price - entry) / entry * 100
                
                # RSI FALLBACK POSITION MANAGEMENT
                if pos_type == 'RSI_FALLBACK_LONG':
                    # Exit on RSI > 65 (profit) or stop loss
                    if rsi_15m > 65:
                        self.execute_sell(price, f"RSI_FALLBACK TP (RSI {rsi_15m:.1f} > 65)")
                        return
                    if price <= entry * 0.985:  # 1.5% SL
                        self.execute_sell(price, "RSI_FALLBACK SL 1.5%")
                        return
                    # Continue holding
                    logger.info(f"RSI_FALLBACK LONG: Holding | PnL: {pnl_pct:+.2f}% | RSI: {rsi_15m:.1f}")
                    return
                
                elif pos_type == 'RSI_FALLBACK_SHORT':
                    # Exit on RSI < 28 (profit) or stop loss
                    if rsi_15m < 28:
                        self.execute_buy(price, f"RSI_FALLBACK TP (RSI {rsi_15m:.1f} < 28)")
                        return
                    if price >= entry * 1.015:  # 1.5% SL
                        self.execute_buy(price, "RSI_FALLBACK SL 1.5%")
                        return
                    # Continue holding
                    logger.info(f"RSI_FALLBACK SHORT: Holding | PnL: {-pnl_pct:+.2f}% | RSI: {rsi_15m:.1f}")
                    return
                
                # NORMAL POSITION MANAGEMENT
                # NEW: 0.8% stop loss (was 1.0% / 0.99)
                if price <= entry * 0.992:
                    self.execute_sell(price, "STOP LOSS 0.8%")
                    return
                
                # NEW: RSI > 62 trigger (was 65)
                if rsi_15m > 62:
                    self.execute_sell(price, "RSI > 62")
                    return
                
                # NEW: Breakeven trigger at 0.4% profit
                if pnl_pct >= 0.4 and not self.position.get('breakeven_triggered'):
                    self.position['breakeven_triggered'] = True
                    self.position['stop_loss'] = entry  # Move to entry price
                    self.save_position()
                    logger.info(f"BREAKEVEN: SL moved to entry ${entry:,.2f}")
                    self.send_telegram(f"🔒 <b>BREAKEVEN</b>\nSL moved to entry ${entry:,.2f}")
                
                # Partial profit at middle BB (if not already done)
                if not self.position.get('partial_sold') and price >= latest['sma']:
                    # Sell 50%
                    btc_balance = self.api.get_balance('BTC')
                    half_size = self.position['size'] * 0.5
                    if btc_balance >= half_size:
                        result = self.api.place_order(self.symbol, 'sell', half_size)
                        if result.get('data'):
                            self.position['partial_sold'] = True
                            self.position['size'] *= 0.5  # Remaining size
                            self.save_position()
                            self.send_telegram(f"💰 <b>PARTIAL PROFIT</b>\n50% sold at middle BB ${price:,.2f}")
                            logger.info("Partial profit taken at middle BB")
                
                # NEW: ATR-based trailing stop (was fixed 0.4%)
                if self.position.get('partial_sold') or self.position.get('signal_type') == 'squeeze_breakout':
                    peak = self.position['highest_price']
                    current_atr = latest.get('atr', price * 0.004)  # Default to ~0.4%
                    # Trailing distance = ATR * 1.5
                    trail_distance = current_atr * 1.5
                    trail_pct = trail_distance / price
                    
                    if price <= peak - trail_distance:
                        self.execute_sell(price, f"ATR TRAILING STOP (ATR×1.5 = ${trail_distance:.2f})")
                        return
                
                # Full position take profit at upper BB
                if price >= latest['upper']:
                    self.execute_sell(price, "UPPER BB TARGET")
                    return
                
                return
            
            # RSI FALLBACK MODE - Trade when squeeze persists 6+ hours
            if current_mode == "RSI_FALLBACK" and not self.position:
                logger.info(f"RSI FALLBACK MODE ACTIVE - Squeeze {squeeze_duration_hours:.1f}h | Checking RSI-only signals...")
                
                # RSI-ONLY LONG: RSI < 28 (no BB requirement)
                if rsi_15m < 28 and rsi_1h < 40:
                    if self.check_cooldown():
                        logger.info("RSI_FALLBACK LONG: In cooldown")
                    else:
                        size = self.calculate_position_size(balance, price, 25)  # 25% position
                        result = self.api.place_order(self.symbol, 'buy', size)
                        if result.get('data'):
                            self.position = {
                                'entry_price': price,
                                'size': size,
                                'entry_time': datetime.now(timezone.utc).isoformat(),
                                'highest_price': price,
                                'type': 'RSI_FALLBACK_LONG',
                                'stop_loss': price * 0.985  # 1.5% SL for RSI mode
                            }
                            self.save_position()
                            self.state['last_trade_time'] = datetime.now(timezone.utc).isoformat()
                            self.state['trades_today'] = self.state.get('trades_today', 0) + 1
                            self.save_state()
                            
                            logger.info(f"✅ RSI_FALLBACK LONG ENTRY | Price: ${price:,.2f} | RSI: {rsi_15m:.1f} | Size: {size}")
                            self.send_telegram(f"🟢 <b>RSI FALLBACK LONG</b>\nPrice: ${price:,.2f}\nRSI(15m): {rsi_15m:.1f}\nMode: Squeeze {squeeze_duration_hours:.1f}h\nSL: 1.5% | TP: RSI > 65")
                            return
                
                # RSI-ONLY SHORT: RSI > 65 (no BB requirement)
                elif rsi_15m > 65 and rsi_1h > 55:
                    if self.check_cooldown():
                        logger.info("RSI_FALLBACK SHORT: In cooldown")
                    else:
                        size = self.calculate_position_size(balance, price, 25)
                        result = self.api.place_order(self.symbol, 'sell', size)
                        if result.get('data'):
                            self.position = {
                                'entry_price': price,
                                'size': -size,  # Negative for short
                                'entry_time': datetime.now(timezone.utc).isoformat(),
                                'lowest_price': price,
                                'type': 'RSI_FALLBACK_SHORT',
                                'stop_loss': price * 1.015  # 1.5% SL for RSI mode
                            }
                            self.save_position()
                            self.state['last_trade_time'] = datetime.now(timezone.utc).isoformat()
                            self.state['trades_today'] = self.state.get('trades_today', 0) + 1
                            self.save_state()
                            
                            logger.info(f"✅ RSI_FALLBACK SHORT ENTRY | Price: ${price:,.2f} | RSI: {rsi_15m:.1f} | Size: {size}")
                            self.send_telegram(f"🔴 <b>RSI FALLBACK SHORT</b>\nPrice: ${price:,.2f}\nRSI(15m): {rsi_15m:.1f}\nMode: Squeeze {squeeze_duration_hours:.1f}h\nSL: 1.5% | TP: RSI < 28")
                            return
                else:
                    logger.info(f"RSI_FALLBACK: No signal | RSI(15m)={rsi_15m:.1f} (need <28 or >65)")
                return  # Skip normal logic in RSI fallback mode
            
            # ENHANCED ENTRY LOGIC - Range Mode with Trend Confirmation
            if 0.008 <= bb_width <= 0.08:  # CHANGED: Lower bound 0.015 -> 0.008
                # Calculate EMA trend direction
                ema9 = latest['ema_9']
                ema21 = latest['ema_21']
                ema_trend_bullish = ema9 > ema21
                ema_trend_bearish = ema9 < ema21
                
                # Volume confirmation
                avg_volume = df_15m['volume'].rolling(20).mean().iloc[-1]
                volume_surge = latest['volume'] > (avg_volume * 1.5)  # 1.5x for normal
                volume_surge_2x = latest['volume'] > (avg_volume * 2.0)  # 2x for strong
                
                # LONG Entry
                price_below_lower = price <= latest['lower']
                price_above_upper = price >= latest['upper']
                
                # NOTE: Session filter removed - BTC trades 24/7
                
                # MASTER SPEC: BB + RSI Entry Logic (NO scoring system)
                
                # Strong LONG: RSI 15m < 25 + volume > 2x + price below lower BB → 50% size
                if price_below_lower and rsi_15m < 25 and volume_surge_2x:
                    if self.check_cooldown():
                        logger.info("Strong LONG: In cooldown")
                    else:
                        size_pct = 0.50  # 50% for strong signals
                        self.execute_buy(price, 'strong_long', size_pct)
                        return
                
                # Normal LONG: RSI 15m < 35 + RSI 1h < 40 + volume > 1.5x + price below lower BB → 30% size
                elif price_below_lower and rsi_15m < 35 and rsi_1h < 40 and volume_surge:
                    if self.check_cooldown():
                        logger.info("Normal LONG: In cooldown")
                    else:
                        size_pct = 0.30  # 30% for normal signals
                        self.execute_buy(price, 'normal_long', size_pct)
                        return
                
                # SHORT signal: RSI > 70 + price above upper BB → Alert only
                elif price_above_upper and rsi_15m > 70:
                    logger.info(f"SHORT signal detected at ${price:,.2f} — Alert only (spot can't short)")
                    # self.send_telegram(f"🔴 SHORT Signal (Alert Only)\nPrice: ${price:,.2f}\nRSI: {rsi_15m:.1f}")
                
                logger.info("No signal: Conditions not met for entry")
                
                # SHORT Entry - Alert only (spot can't short)
                price_above_upper = price >= latest['upper']
                rsi_short_condition = rsi_15m > 70
                rsi_1h_short_condition = rsi_1h > 60
                trend_aligned_short = ema_trend_bearish
                
                if price_above_upper and rsi_short_condition and rsi_1h_short_condition:
                    if self.state['last_trade_time']:
                        last = datetime.fromisoformat(self.state['last_trade_time'])
                        if datetime.now(timezone.utc) - last < timedelta(minutes=15):
                            return
                    
                    if volume_surge and trend_aligned_short:
                        signal_type = 'strong_short_trend'
                        size_pct = 0.40
                    elif volume_surge:
                        signal_type = 'strong_short_volume'
                        size_pct = 0.35
                    elif trend_aligned_short:
                        signal_type = 'normal_short_trend'
                        size_pct = 0.30
                    else:
                        signal_type = 'normal_short'
                        size_pct = 0.25
                    
                    self.execute_short_sell(price, signal_type, size_pct)
            
            # Trend Mode (EMA Crossover) - Enhanced
            elif bb_width > 0.08:
                ema9 = latest['ema_9']
                ema21 = latest['ema_21']
                ema200 = latest['ema_200']
                
                # Check EMA9 above EMA21 for 3+ candles (more responsive)
                ema9_above = (df_15m['ema_9'] > df_15m['ema_21']).tail(3).all()
                volume_above_avg = latest['volume'] > avg_volume
                
                # Daily trade limit check
                daily_trades = self.state.get('daily_trades', 0)
                if daily_trades >= 4:
                    logger.info("Daily trade limit (4) reached - skipping trend entry")
                    return
                
                if ema9_above and price > ema200 and ema9 > ema21 and volume_above_avg:
                    # CAREFUL trend buy with volume confirmation
                    balance = self.api.get_balance('USDT')
                    if balance >= 25:
                        size_pct = 0.30  # 30% in trend mode
                        trade_size = min(balance * size_pct, 40)
                        btc_size = trade_size / price
                        
                        result = self.api.place_order(self.symbol, 'buy', btc_size)
                        if result.get('data'):
                            self.position = {
                                'entry_price': price,
                                'size': btc_size,
                                'entry_time': datetime.now(timezone.utc).isoformat(),
                                'signal_type': 'trend_volume',
                                'highest_price': price,
                                'partial_sold': False
                            }
                            self.save_position()
                            self.state['last_trade_time'] = datetime.now(timezone.utc).isoformat()
                            self.state['daily_trades'] = daily_trades + 1
                            self.save_state()
                            
                            self.send_telegram(
                                f"🚀 <b>BUY EXECUTED (TREND)</b>\n"
                                f"Price: ${price:,.2f}\n"
                                f"Size: {btc_size:.6f} BTC ({size_pct*100:.0f}%)\n"
                                f"Strategy: EMA Crossover + Volume\n"
                                f"Daily Trade: {daily_trades + 1}/4"
                            )
                            logger.info(f"TREND BUY at ${price:,.2f} ({size_pct*100:.0f}% size)")
            
            # SQUEEZE BREAKOUT MODE
            elif self.state['squeeze_breakout_triggered'] and bb_width >= 0.015:
                # Squeeze broke after 6+ hours - check for upward breakout
                if price > latest['upper']:
                    # RSI filter - don't buy into overbought conditions
                    if rsi_15m > 70:
                        logger.info(f"Squeeze breakout UPWARD but RSI {rsi_15m:.1f} > 70 - skipping overbought entry")
                        # Log that we skipped the trade (only once)
                        if self.state.get('squeeze_start_time') and not self.state.get('squeeze_end_alert_sent', False):
                            squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                            squeeze_hours = (datetime.now(timezone.utc) - squeeze_start).total_seconds() / 3600
                            squeeze_start_price = self.state.get('squeeze_start_price')
                            if squeeze_hours >= 1.0:
                                self.log_squeeze_stats(squeeze_hours, "UP", price, False, None, squeeze_start_price)
                                self.state['squeeze_end_alert_sent'] = True
                                self.save_state()
                        return
                    if rsi_1h > 65:
                        logger.info(f"Squeeze breakout UPWARD but RSI(1h) {rsi_1h:.1f} > 65 - skipping overbought entry")
                        # Log that we skipped the trade (only once)
                        if self.state.get('squeeze_start_time') and not self.state.get('squeeze_end_alert_sent', False):
                            squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                            squeeze_hours = (datetime.now(timezone.utc) - squeeze_start).total_seconds() / 3600
                            squeeze_start_price = self.state.get('squeeze_start_price')
                            if squeeze_hours >= 1.0:
                                self.log_squeeze_stats(squeeze_hours, "UP", price, False, None, squeeze_start_price)
                                self.state['squeeze_end_alert_sent'] = True
                                self.save_state()
                        return
                    # Upward breakout - quick trend buy with tight trailing stop
                    balance = self.api.get_balance('USDT')
                    if balance >= 40:
                        size_pct = 0.40  # 40% for squeeze breakout
                        trade_size = min(balance * size_pct, 50)
                        btc_size = trade_size / price
                        
                        result = self.api.place_order(self.symbol, 'buy', btc_size)
                        if result.get('data'):
                            entry_price = price
                            self.position = {
                                'entry_price': entry_price,
                                'size': btc_size,
                                'entry_time': datetime.now(timezone.utc).isoformat(),
                                'signal_type': 'squeeze_breakout',
                                'highest_price': entry_price,
                                'partial_sold': False,
                                'trailing_stop_pct': 0.003  # 0.3% tight trailing stop
                            }
                            self.save_position()
                            self.state['last_trade_time'] = datetime.now(timezone.utc).isoformat()
                            self.save_state()
                            
                            # Log squeeze stats with trade entry (only once)
                            if self.state.get('squeeze_start_time') and not self.state.get('squeeze_end_alert_sent', False):
                                squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                                squeeze_hours = (datetime.now(timezone.utc) - squeeze_start).total_seconds() / 3600
                                squeeze_start_price = self.state.get('squeeze_start_price')
                                self.log_squeeze_stats(squeeze_hours, "UP", price, True, entry_price, squeeze_start_price)
                                self.state['squeeze_end_alert_sent'] = True
                                self.save_state()
                            
                            self.send_telegram(
                                f"🚀 <b>BUY EXECUTED (SQUEEZE BREAKOUT)</b>\n"
                                f"Price: ${entry_price:,.2f}\n"
                                f"Size: {btc_size:.6f} BTC\n"
                                f"Trailing Stop: 0.3% (tight)\n"
                                f"Strategy: Squeeze Breakout (6h+ squeeze ended)"
                            )
                            logger.info(f"SQUEEZE BREAKOUT BUY at ${entry_price:,.2f}")
                elif price < latest['lower']:
                    # Downward breakout - stay flat, don't chase
                    logger.info(f"Squeeze broke DOWNWARD at ${price:,.2f} - staying flat")
                    # Log downward breakout with no trade (only once)
                    if self.state.get('squeeze_start_time') and not self.state.get('squeeze_end_alert_sent', False):
                        squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                        squeeze_hours = (datetime.now(timezone.utc) - squeeze_start).total_seconds() / 3600
                        squeeze_start_price = self.state.get('squeeze_start_price')
                        if squeeze_hours >= 1.0:
                            self.log_squeeze_stats(squeeze_hours, "DOWN", price, False, None, squeeze_start_price)
                            self.state['squeeze_end_alert_sent'] = True
                            self.save_state()
            
            else:
                squeeze_hours = ""
                if self.state['squeeze_start_time']:
                    squeeze_start = datetime.fromisoformat(self.state['squeeze_start_time'])
                    hours_in_squeeze = (datetime.now(timezone.utc) - squeeze_start).total_seconds() / 3600
                    squeeze_hours = f" ({hours_in_squeeze:.1f}h)"
                logger.info(f"BB width {bb_width:.4f} - PAUSE{squeeze_hours}")
        
        except Exception as e:
            logger.error(f"Error: {e}", exc_info=True)

if __name__ == "__main__":
    LOCK_FILE = '/tmp/kucoin_bot.pid'
    
    def is_process_running(pid):
        """Check if a process with given PID is still running"""
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False
    
    def acquire_lock():
        """Acquire PID-based lock file with stale lock detection"""
        try:
            # Try to create lock file exclusively
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR | os.O_EXCL)
            # Write current PID
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            # Lock file exists, check if it's stale
            try:
                with open(LOCK_FILE, 'r') as f:
                    old_pid = int(f.read().strip())
                if is_process_running(old_pid):
                    logger.info(f"Another instance running with PID {old_pid}, skipping")
                    return False
                else:
                    # Stale lock, remove it and try again
                    logger.info(f"Removing stale lock from PID {old_pid}")
                    os.remove(LOCK_FILE)
                    return acquire_lock()  # Retry
            except (ValueError, FileNotFoundError):
                # Corrupted or missing lock file, remove and retry
                try:
                    os.remove(LOCK_FILE)
                    return acquire_lock()
                except:
                    return False
        except Exception as e:
            logger.error(f"Lock acquisition error: {e}")
            return False
    
    def release_lock():
        """Release the lock file"""
        try:
            if os.path.exists(LOCK_FILE):
                with open(LOCK_FILE, 'r') as f:
                    pid = int(f.read().strip())
                if pid == os.getpid():
                    os.remove(LOCK_FILE)
        except Exception as e:
            logger.error(f"Lock release error: {e}")
    
    # Acquire lock
    if not acquire_lock():
        sys.exit(0)
    
    try:
        bot = TradingBot()
        bot.run()
        logger.info("Cycle complete")
    finally:
        release_lock()
