#!/usr/bin/env python3
"""
KuCoin Trader - Fixed Version with SL/TP
- Prevents multiple instances (PID file)
- Unbuffered output
- Proper entry/exit logic
- Balance checks
- STOP LOSS & TAKE PROFIT
- Trailing stop
"""

import os
import sys
import time
import json
import requests
import pandas as pd
import hmac
import hashlib
import base64
from datetime import datetime
from dotenv import load_dotenv

# Unbuffered output
sys.stdout.reconfigure(line_buffering=True)

load_dotenv()

PID_FILE = "/tmp/kucoin_trader.pid"

def check_single_instance():
    """Prevent multiple bot instances"""
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, 'r') as f:
                old_pid = int(f.read().strip())
            os.kill(old_pid, 0)
            print(f"❌ Bot already running (PID {old_pid})")
            print("   Run: ./stop.sh to stop it first")
            sys.exit(1)
        except (OSError, ValueError):
            os.remove(PID_FILE)
    
    with open(PID_FILE, 'w') as f:
        f.write(str(os.getpid()))

def cleanup():
    """Remove PID file on exit"""
    if os.path.exists(PID_FILE):
        os.remove(PID_FILE)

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
    
    def get_price(self, symbol):
        url = f"{self.base_url}/api/v1/market/orderbook/level1?symbol={symbol}"
        r = requests.get(url, timeout=10)
        return float(r.json()['data']['price'])
    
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
            "size": str(size)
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

class KuCoinTrader:
    def __init__(self):
        self.symbol = os.getenv('TRADING_PAIR', 'BTC-USDT')
        self.ema_fast = int(os.getenv('EMA_FAST', '7'))
        self.ema_slow = int(os.getenv('EMA_SLOW', '21'))
        self.risk_pct = float(os.getenv('RISK_PER_TRADE', '0.02'))
        self.stop_loss_pct = float(os.getenv('STOP_LOSS_PERCENT', '0.015'))
        self.take_profit_pct = float(os.getenv('TAKE_PROFIT_PERCENT', '0.03'))
        self.trailing_stop_pct = float(os.getenv('TRAILING_STOP_PERCENT', '0.01'))
        
        self.telegram_token = os.getenv('TELEGRAM_BOT_TOKEN')
        self.telegram_chat = os.getenv('TELEGRAM_CHAT_ID')
        
        self.api = KuCoinAPI()
        self.price_history = []
        self.position = None
        self.entry_price = 0
        self.highest_price = 0  # For trailing stop
        
        print("="*60)
        print("🚀 KuCoin Trader v3.0 (SL/TP)")
        print(f"Symbol: {self.symbol}")
        print(f"EMA: {self.ema_fast}/{self.ema_slow}")
        print(f"SL: {self.stop_loss_pct*100:.1f}% | TP: {self.take_profit_pct*100:.1f}%")
        if self.trailing_stop_pct > 0:
            print(f"Trailing Stop: {self.trailing_stop_pct*100:.1f}%")
        print("="*60)
    
    def send_alert(self, message):
        try:
            url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
            requests.post(url, json={"chat_id": self.telegram_chat, "text": message, "parse_mode": "HTML"}, timeout=10)
        except:
            pass
    
    def calculate_ema(self, prices, period):
        if len(prices) < period:
            return None
        df = pd.DataFrame({'price': prices})
        return df['price'].ewm(span=period, adjust=False).mean().iloc[-1]
    
    def check_sl_tp(self, price):
        """Check if stop loss or take profit hit"""
        if not self.position or self.entry_price == 0:
            return None
        
        pnl_pct = (price - self.entry_price) / self.entry_price * 100
        
        # Update highest price for trailing stop
        if price > self.highest_price:
            self.highest_price = price
        
        # Check stop loss
        if pnl_pct <= -self.stop_loss_pct * 100:
            return "STOP_LOSS", f"SL hit: {pnl_pct:.2f}%"
        
        # Check take profit
        if pnl_pct >= self.take_profit_pct * 100:
            return "TAKE_PROFIT", f"TP hit: {pnl_pct:.2f}%"
        
        # Check trailing stop (only if we're in profit)
        if self.trailing_stop_pct > 0 and pnl_pct > 0:
            peak_pnl = (self.highest_price - self.entry_price) / self.entry_price * 100
            pullback = peak_pnl - pnl_pct
            if pullback >= self.trailing_stop_pct * 100:
                return "TRAILING_STOP", f"Trailing stop: pullback {pullback:.2f}%"
        
        return None, f"PnL: {pnl_pct:+.2f}%"
    
    def check_signal(self, price):
        """Check entry/exit signals"""
        if len(self.price_history) < self.ema_slow:
            return None, f"Collecting... {len(self.price_history)}/{self.ema_slow}"
        
        ema_f = self.calculate_ema(self.price_history, self.ema_fast)
        ema_s = self.calculate_ema(self.price_history, self.ema_slow)
        momentum = ((ema_f - ema_s) / ema_s) * 100
        
        trend = "UP" if ema_f > ema_s else "DOWN"
        
        # Check SL/TP first if in position
        if self.position:
            exit_reason, msg = self.check_sl_tp(price)
            if exit_reason:
                return exit_reason, msg
            
            # Trend reversal exit
            if self.position == "LONG" and trend == "DOWN":
                return "EXIT", f"Trend reversal | {msg}"
        
        # Entry logic
        if not self.position and abs(momentum) > 0.15:
            if trend == "UP":
                return "BUY", f"UP momentum: +{momentum:.3f}%"
            elif trend == "DOWN":
                return "SELL", f"DOWN momentum: {momentum:.3f}%"
        
        status = f"PnL: {((price - self.entry_price) / self.entry_price * 100):+.2f}%" if self.position else ""
        return None, f"{trend} | Mom: {momentum:.3f}% | {status}"
    
    def execute_buy(self, price):
        """Execute buy order"""
        balance = self.api.get_balance('USDT')
        if balance < 11:
            print(f"⚠️ Insufficient USDT: ${balance:.2f}")
            return False
        
        size = (balance * self.risk_pct) / price
        size = round(size, 6)
        
        print(f"💰 Buying {size} BTC @ ${price:,.2f}")
        result = self.api.place_order(self.symbol, 'buy', size)
        
        if result.get('data'):
            self.position = "LONG"
            self.entry_price = price
            self.highest_price = price
            cost = size * price
            
            sl_price = price * (1 - self.stop_loss_pct)
            tp_price = price * (1 + self.take_profit_pct)
            
            self.send_alert(
                f"🚀 <b>BUY EXECUTED</b>\n"
                f"Size: {size} BTC\n"
                f"Price: ${price:,.2f}\n"
                f"Cost: ${cost:.2f}\n"
                f"SL: ${sl_price:,.2f} ({self.stop_loss_pct*100:.1f}%)\n"
                f"TP: ${tp_price:,.2f} ({self.take_profit_pct*100:.1f}%)"
            )
            print(f"✅ Buy successful | SL: ${sl_price:,.2f} | TP: ${tp_price:,.2f}")
            return True
        else:
            print(f"❌ Buy failed: {result}")
            return False
    
    def execute_sell(self, price, reason=""):
        """Execute sell order"""
        btc_balance = self.api.get_balance('BTC')
        if btc_balance <= 0:
            print("⚠️ No BTC to sell")
            self.position = None
            self.entry_price = 0
            return False
        
        size = round(btc_balance, 6)
        print(f"💰 Selling {size} BTC @ ${price:,.2f} | Reason: {reason}")
        result = self.api.place_order(self.symbol, 'sell', size)
        
        if result.get('data'):
            pnl = (price - self.entry_price) / self.entry_price * 100
            pnl_usd = size * price - size * self.entry_price
            
            emoji = "🟢" if pnl > 0 else "🔴"
            
            self.send_alert(
                f"{emoji} <b>SELL EXECUTED</b>\n"
                f"Size: {size} BTC\n"
                f"Price: ${price:,.2f}\n"
                f"PnL: {pnl:+.2f}% (${pnl_usd:+.2f})\n"
                f"Reason: {reason}"
            )
            print(f"✅ Sell successful | PnL: {pnl:+.2f}% (${pnl_usd:+.2f})")
            
            self.position = None
            self.entry_price = 0
            self.highest_price = 0
            return True
        else:
            print(f"❌ Sell failed: {result}")
            return False
    
    def run(self):
        print("\n⏳ Starting in 3 seconds... (Ctrl+C to stop)")
        time.sleep(3)
        
        self.send_alert(f"✅ Bot Started v3.0\n{self.symbol} | SL {self.stop_loss_pct*100:.1f}% | TP {self.take_profit_pct*100:.1f}%")
        
        try:
            while True:
                try:
                    price = self.api.get_price(self.symbol)
                    self.price_history.append(price)
                    if len(self.price_history) > 50:
                        self.price_history.pop(0)
                    
                    now = datetime.now().strftime('%H:%M:%S')
                    signal, reason = self.check_signal(price)
                    
                    pos_status = f"[POS: {self.position}]" if self.position else ""
                    print(f"[{now}] ${price:,.2f} | {reason} {pos_status}")
                    
                    if signal == "BUY":
                        self.execute_buy(price)
                    elif signal in ["EXIT", "STOP_LOSS", "TAKE_PROFIT", "TRAILING_STOP"]:
                        self.execute_sell(price, signal.replace("_", " "))
                    
                    time.sleep(30)
                    
                except Exception as e:
                    print(f"❌ Error: {e}")
                    time.sleep(10)
        except KeyboardInterrupt:
            print("\n\n🛑 Bot stopped by user")
            cleanup()

if __name__ == "__main__":
    check_single_instance()
    try:
        trader = KuCoinTrader()
        trader.run()
    finally:
        cleanup()
