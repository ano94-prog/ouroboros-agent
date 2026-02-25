#!/usr/bin/env python3
"""
KuCoin BTC-USDT DCA (Dollar Cost Average) Bot
Buys on dips, sells on recovery
"""

import os
import sys
import json
import time
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional
from kucoin.client import Trade, Market, User

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('/root/kucoin_dca/dca_bot.log')
    ]
)
logger = logging.getLogger("DCABot")

# Constants
SYMBOL = "BTC-USDT"
STATE_FILE = "/root/kucoin_dca/dca_state.json"

# Buy triggers (drop % -> USD amount)
BUY_TRIGGERS = {
    2: 5.0,   # 2% drop = $5
    4: 8.0,   # 4% drop = $8
    6: 12.0,  # 6% drop = $12
    8: 15.0   # 8%+ drop = $15
}

# Limits
MAX_DAILY_SPEND = 15.0  # For $50 balance, max $15/day
MAX_TOTAL_POSITION = 80.0
MIN_BALANCE = 20.0  # DCA buys are small ($5-15), can trade with $20
EMERGENCY_DROP_PCT = 12.0
MAX_LOSS_USD = 15.0

class DCABot:
    def __init__(self):
        # Dry run mode
        self.dry_run = os.environ.get('DCA_DRY_RUN', '0') == '1'
        if self.dry_run:
            logger.info("🔴 DRY RUN MODE - No real orders will be placed")
        
        # KuCoin clients
        api_key = os.environ.get('KUCOIN_API_KEY', '')
        api_secret = os.environ.get('KUCOIN_API_SECRET', '')
        api_passphrase = os.environ.get('KUCOIN_API_PASSPHRASE', '')
        
        try:
            self.trade_client = Trade(key=api_key, secret=api_secret, passphrase=api_passphrase)
        except TypeError:
            from kucoin.client import Client
            self.trade_client = Client(api_key, api_secret, api_passphrase)
        
        self.market_client = Market()
        self.user_client = User(key=api_key, secret=api_secret, passphrase=api_passphrase)
        
        # State
        self.state = self.load_state()
        self.check_daily_reset()
    
    def load_state(self) -> Dict:
        """Load DCA state from file"""
        default_state = {
            "total_btc": 0.0,
            "total_spent_usdt": 0.0,
            "avg_entry": 0.0,
            "buys_today": [],
            "triggers_fired": {"2pct": False, "4pct": False, "6pct": False, "8pct": False},
            "reference_high": 0.0,
            "reference_updated": datetime.now(timezone.utc).isoformat(),
            "sells": [],
            "total_profit": 0.0,
            "highest_profit_pct": 0.0  # For trailing stop
        }
        
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, 'r') as f:
                    state = json.load(f)
                # Merge with defaults
                for key, val in default_state.items():
                    if key not in state:
                        state[key] = val
                return state
            except Exception as e:
                logger.warning(f"Could not load state: {e}")
        
        return default_state
    
    def save_state(self):
        """Save DCA state to file"""
        try:
            with open(STATE_FILE, 'w') as f:
                json.dump(self.state, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save state: {e}")
    
    def check_daily_reset(self):
        """Reset triggers at 00:00 UTC"""
        last_update = datetime.fromisoformat(self.state.get('reference_updated', datetime.now(timezone.utc).isoformat()))
        now = datetime.now(timezone.utc)
        
        if now.date() != last_update.date():
            logger.info("🌅 New day - resetting triggers and updating reference high")
            
            # Log daily summary
            daily_spent = sum(buy['usd'] for buy in self.state['buys_today'])
            logger.info(f"📊 Yesterday's Summary: Bought ${daily_spent:.2f}, "
                       f"Total BTC: {self.state['total_btc']:.6f}, "
                       f"Avg Entry: ${self.state['avg_entry']:,.2f}")
            
            # Reset triggers
            self.state['triggers_fired'] = {"2pct": False, "4pct": False, "6pct": False, "8pct": False}
            self.state['buys_today'] = []
            self.state['highest_profit_pct'] = 0.0
            
            # Update reference high
            new_high = self.get_24h_high()
            if new_high > 0:
                self.state['reference_high'] = new_high
                self.state['reference_updated'] = now.isoformat()
                logger.info(f"📈 New reference high: ${new_high:,.2f}")
            
            self.save_state()
    
    def get_24h_high(self) -> float:
        """Get 24h high from KuCoin"""
        try:
            stats = self.market_client.get_24h_stats(SYMBOL)
            return float(stats.get('high', 0))
        except Exception as e:
            logger.error(f"Failed to get 24h high: {e}")
            return self.state.get('reference_high', 0)
    
    def get_current_price(self) -> float:
        """Get current BTC price"""
        try:
            ticker = self.market_client.get_ticker(SYMBOL)
            return float(ticker.get('price', 0))
        except Exception as e:
            logger.error(f"Failed to get price: {e}")
            return 0
    
    def get_balance(self) -> tuple:
        """Get USDT and BTC balance"""
        try:
            accounts = self.user_client.get_account_list()
            usdt_balance = 0.0
            btc_balance = 0.0
            for acc in accounts:
                if acc.get('currency') == 'USDT' and acc.get('type') == 'trade':
                    usdt_balance = float(acc.get('available', 0))
                if acc.get('currency') == 'BTC' and acc.get('type') == 'trade':
                    btc_balance = float(acc.get('available', 0))
            return usdt_balance, btc_balance
        except Exception as e:
            logger.error(f"Failed to get balance: {e}")
            return 0, 0
    
    def calculate_drop_pct(self, current_price: float) -> float:
        """Calculate % drop from reference high"""
        ref_high = self.state['reference_high']
        if ref_high == 0:
            return 0
        return ((ref_high - current_price) / ref_high) * 100
    
    def get_trigger_to_fire(self, drop_pct: float) -> Optional[int]:
        """Determine which buy trigger should fire"""
        # Check triggers in descending order (8%, 6%, 4%, 2%)
        for threshold in sorted(BUY_TRIGGERS.keys(), reverse=True):
            if drop_pct >= threshold:
                trigger_key = f"{threshold}pct"
                if not self.state['triggers_fired'].get(trigger_key, False):
                    return threshold
        return None
    
    def execute_buy(self, trigger_pct: int, current_price: float):
        """Execute DCA buy"""
        usd_amount = BUY_TRIGGERS[trigger_pct]
        btc_amount = round(usd_amount / current_price, 8)
        
        # Check daily spend limit
        daily_spent = sum(buy['usd'] for buy in self.state['buys_today'])
        if daily_spent + usd_amount > MAX_DAILY_SPEND:
            logger.warning(f"Daily spend limit reached (${daily_spent:.2f}/${MAX_DAILY_SPEND})")
            return False
        
        # Check total position limit
        if self.state['total_spent_usdt'] + usd_amount > MAX_TOTAL_POSITION:
            logger.warning(f"Max position limit reached (${self.state['total_spent_usdt']:.2f}/${MAX_TOTAL_POSITION})")
            return False
        
        logger.info(f"🎯 DCA TRIGGER: {trigger_pct}% drop - Buying ${usd_amount} BTC @ ${current_price:,.2f}")
        
        if self.dry_run:
            logger.info(f"[DRY RUN] Would buy: {btc_amount} BTC for ${usd_amount}")
            order_id = f"DRY_BUY_{int(time.time())}"
        else:
            try:
                order = self.trade_client.create_limit_order(
                    symbol=SYMBOL,
                    side='buy',
                    price=str(round(current_price * 0.9995, 2)),  # Slightly below market
                    size=str(btc_amount),
                    client_oid=f"DCA_BUY_{trigger_pct}pct_{int(time.time())}"
                )
                order_id = order.get('orderId', 'unknown')
                logger.info(f"✅ Buy order placed: {order_id[:20]}...")
            except Exception as e:
                logger.error(f"Buy order failed: {e}")
                return False
        
        # Update state
        self.state['total_btc'] += btc_amount
        self.state['total_spent_usdt'] += usd_amount
        self.state['avg_entry'] = self.state['total_spent_usdt'] / self.state['total_btc']
        self.state['triggers_fired'][f"{trigger_pct}pct"] = True
        self.state['buys_today'].append({
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'usd': usd_amount,
            'btc': btc_amount,
            'price': current_price,
            'trigger': f"{trigger_pct}%"
        })
        
        logger.info(f"💰 DCA Buy #{len(self.state['buys_today'])}: ${usd_amount} @ ${current_price:,.2f} | "
                   f"Avg Entry: ${self.state['avg_entry']:,.2f} | Total BTC: {self.state['total_btc']:.6f}")
        
        self.save_state()
        return True
    
    def check_sell_triggers(self, current_price: float):
        """Check if we should sell (profit taking or stop loss)"""
        if self.state['total_btc'] <= 0 or self.state['avg_entry'] <= 0:
            return
        
        profit_pct = ((current_price - self.state['avg_entry']) / self.state['avg_entry']) * 100
        unrealized_usd = (current_price - self.state['avg_entry']) * self.state['total_btc']
        
        # Update highest profit for trailing stop
        if profit_pct > self.state['highest_profit_pct']:
            self.state['highest_profit_pct'] = profit_pct
        
        logger.debug(f"Unrealized P&L: {profit_pct:.2f}% (${unrealized_usd:.2f})")
        
        # Emergency exit - too much loss
        if profit_pct <= -EMERGENCY_DROP_PCT:
            logger.error(f"🚨 EMERGENCY EXIT: Loss {profit_pct:.1f}% exceeds {EMERGENCY_DROP_PCT}% threshold")
            self.sell_all(current_price, f"Emergency exit: {profit_pct:.1f}% loss")
            return
        
        # Max loss in USD
        if unrealized_usd < -MAX_LOSS_USD:
            logger.error(f"🚨 EMERGENCY EXIT: Loss ${abs(unrealized_usd):.2f} exceeds ${MAX_LOSS_USD}")
            self.sell_all(current_price, f"Emergency exit: ${abs(unrealized_usd):.2f} loss")
            return
        
        # Trailing stop: if profit was 2%+ but dropped to 0.5%
        if self.state['highest_profit_pct'] >= 2.0 and profit_pct <= 0.5:
            logger.info(f"📉 Trailing stop triggered: profit dropped from {self.state['highest_profit_pct']:.1f}% to {profit_pct:.1f}%")
            self.sell_all(current_price, f"Trailing stop: {profit_pct:.1f}%")
            return
        
        # Profit targets
        if profit_pct >= 3.0:
            logger.info(f"🎯 Profit target 3% reached: {profit_pct:.2f}%")
            self.sell_all(current_price, f"3% profit target")
        elif profit_pct >= 1.5:
            # Sell 50%
            logger.info(f"🎯 Profit target 1.5% reached: {profit_pct:.2f}% - Selling 50%")
            self.sell_half(current_price)
    
    def sell_all(self, current_price: float, reason: str):
        """Sell all BTC"""
        if self.state['total_btc'] <= 0:
            return
        
        btc_to_sell = self.state['total_btc']
        usd_value = btc_to_sell * current_price
        profit = usd_value - self.state['total_spent_usdt']
        
        logger.info(f"💸 SELL ALL: {btc_to_sell:.6f} BTC @ ${current_price:,.2f} (${usd_value:.2f}) | Reason: {reason}")
        
        if self.dry_run:
            logger.info(f"[DRY RUN] Would sell all: {btc_to_sell} BTC")
        else:
            try:
                order = self.trade_client.create_limit_order(
                    symbol=SYMBOL,
                    side='sell',
                    price=str(round(current_price * 1.0005, 2)),  # Slightly above market
                    size=str(btc_to_sell),
                    client_oid=f"DCA_SELL_ALL_{int(time.time())}"
                )
                logger.info(f"✅ Sell order placed: {order.get('orderId', 'unknown')[:20]}...")
            except Exception as e:
                logger.error(f"Sell failed: {e}")
                return
        
        # Update state
        self.state['sells'].append({
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'btc': btc_to_sell,
            'price': current_price,
            'usd': usd_value,
            'profit': profit,
            'reason': reason
        })
        self.state['total_profit'] += profit
        self.state['total_btc'] = 0
        self.state['total_spent_usdt'] = 0
        self.state['avg_entry'] = 0
        self.state['highest_profit_pct'] = 0
        
        logger.info(f"💰 Cycle complete! Profit: ${profit:.2f} | Total profit: ${self.state['total_profit']:.2f}")
        self.save_state()
    
    def sell_half(self, current_price: float):
        """Sell 50% of BTC"""
        if self.state['total_btc'] <= 0:
            return
        
        btc_to_sell = self.state['total_btc'] / 2
        usd_value = btc_to_sell * current_price
        cost_basis = btc_to_sell * self.state['avg_entry']
        profit = usd_value - cost_basis
        
        logger.info(f"💸 SELL HALF: {btc_to_sell:.6f} BTC @ ${current_price:,.2f}")
        
        if self.dry_run:
            logger.info(f"[DRY RUN] Would sell half: {btc_to_sell} BTC")
        else:
            try:
                order = self.trade_client.create_limit_order(
                    symbol=SYMBOL,
                    side='sell',
                    price=str(round(current_price * 1.0005, 2)),
                    size=str(btc_to_sell),
                    client_oid=f"DCA_SELL_HALF_{int(time.time())}"
                )
                logger.info(f"✅ Sell order placed: {order.get('orderId', 'unknown')[:20]}...")
            except Exception as e:
                logger.error(f"Sell failed: {e}")
                return
        
        # Update state
        self.state['sells'].append({
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'btc': btc_to_sell,
            'price': current_price,
            'usd': usd_value,
            'profit': profit,
            'reason': '1.5% profit - 50%'
        })
        self.state['total_profit'] += profit
        self.state['total_btc'] -= btc_to_sell
        self.state['total_spent_usdt'] -= cost_basis
        
        logger.info(f"💰 Partial profit: ${profit:.2f} | Remaining BTC: {self.state['total_btc']:.6f}")
        self.save_state()
    
    def run(self):
        """Main execution"""
        current_price = self.get_current_price()
        if current_price == 0:
            logger.error("Failed to get current price")
            return
        
        usdt_balance, btc_balance = self.get_balance()
        
        # Update reference high if price is higher
        if current_price > self.state['reference_high']:
            self.state['reference_high'] = current_price
            self.state['reference_updated'] = datetime.now(timezone.utc).isoformat()
            logger.info(f"📈 New reference high: ${current_price:,.2f}")
            self.save_state()
        
        # Calculate drop
        drop_pct = self.calculate_drop_pct(current_price)
        
        # Status log
        daily_spent = sum(buy['usd'] for buy in self.state['buys_today'])
        profit_pct = 0
        if self.state['avg_entry'] > 0:
            profit_pct = ((current_price - self.state['avg_entry']) / self.state['avg_entry']) * 100
        
        logger.info(f"📊 Status: Price ${current_price:,.2f} | Ref: ${self.state['reference_high']:,.2f} | "
                   f"Drop: {drop_pct:.1f}% | Position: {self.state['total_btc']:.6f} BTC @ ${self.state['avg_entry']:,.2f} avg | "
                   f"P&L: {profit_pct:.1f}% | Daily spent: ${daily_spent:.0f}/${MAX_DAILY_SPEND}")
        
        # Check sell triggers first
        self.check_sell_triggers(current_price)
        
        # Check buy triggers (only if we have balance)
        if usdt_balance >= MIN_BALANCE:
            trigger = self.get_trigger_to_fire(drop_pct)
            if trigger:
                self.execute_buy(trigger, current_price)
        else:
            logger.warning(f"Low balance: ${usdt_balance:.2f} USDT (min: ${MIN_BALANCE}) - monitoring for sells only")

if __name__ == "__main__":
    bot = DCABot()
    bot.run()
