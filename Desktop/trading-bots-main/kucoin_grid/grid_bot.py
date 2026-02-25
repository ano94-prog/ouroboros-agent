#!/usr/bin/env python3
"""
KuCoin BTC-USDT Grid Trading Bot
Profits from BTC bouncing within a price range
"""

import os
import sys
import json
import time
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple
from kucoin.client import Trade, Market, User

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('/root/kucoin_grid/grid_bot.log')
    ]
)
logger = logging.getLogger("GridBot")

# Constants
SYMBOL = "BTC-USDT"
GRID_LEVELS = 4
ORDER_SIZE_USD = 5.0  # $5 per level for $50 total across 10 levels
MIN_BALANCE = 15.0  # Only need buffer for sell orders after buys fill
MAX_OPEN_ORDERS = 20
RECALC_INTERVAL_HOURS = 6
LOCKFILE = "/tmp/kucoin_grid_bot.lock"
STATE_FILE = "/root/kucoin_grid/grid_state.json"

class GridBot:
    def __init__(self):
        # Check lockfile
        self.check_lockfile()
        
        # Dry run mode
        self.dry_run = os.environ.get('GRID_DRY_RUN', '0') == '1'
        if self.dry_run:
            logger.info("🔴 DRY RUN MODE - No real orders will be placed")
        
        # KuCoin clients
        api_key = os.environ.get('KUCOIN_API_KEY', '')
        api_secret = os.environ.get('KUCOIN_API_SECRET', '')
        api_passphrase = os.environ.get('KUCOIN_API_PASSPHRASE', '')
        
        # Initialize KuCoin clients
        try:
            self.trade_client = Trade(key=api_key, secret=api_secret, passphrase=api_passphrase)
        except TypeError:
            # Try without is_sandbox for older library versions
            from kucoin.client import Client
            self.trade_client = Client(api_key, api_secret, api_passphrase)
        
        self.market_client = Market()
        self.user_client = User(key=api_key, secret=api_secret, passphrase=api_passphrase)
        
        # Grid state
        self.grid_low = 0.0
        self.grid_high = 0.0
        self.grid_levels: List[float] = []
        self.open_orders: List[Dict] = []
        self.completed_cycles = 0
        self.total_profit = 0.0
        self.btc_inventory = 0.0
        self.last_recalc = datetime.now(timezone.utc)
        
        # Error tracking
        self.consecutive_errors = 0
        
        # Load or init state
        self.load_state()
    
    def check_lockfile(self):
        """Prevent duplicate instances"""
        if os.path.exists(LOCKFILE):
            try:
                with open(LOCKFILE, 'r') as f:
                    old_pid = int(f.read().strip())
                if os.path.exists(f"/proc/{old_pid}"):
                    logger.error(f"Another instance running (PID: {old_pid})")
                    sys.exit(1)
                else:
                    os.remove(LOCKFILE)
            except:
                os.remove(LOCKFILE)
        
        with open(LOCKFILE, 'w') as f:
            f.write(str(os.getpid()))
        logger.info(f"🔒 Lockfile created: {LOCKFILE}")
    
    def remove_lockfile(self):
        if os.path.exists(LOCKFILE):
            os.remove(LOCKFILE)
            logger.info("🔓 Lockfile removed")
    
    def load_state(self):
        """Load grid state from file"""
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, 'r') as f:
                    state = json.load(f)
                self.grid_low = state.get('grid_range', {}).get('low', 0)
                self.grid_high = state.get('grid_range', {}).get('high', 0)
                self.grid_levels = state.get('grid_levels', [])
                self.open_orders = state.get('open_orders', [])
                self.completed_cycles = state.get('completed_cycles', 0)
                self.total_profit = state.get('total_profit_usd', 0.0)
                self.btc_inventory = state.get('btc_inventory', 0.0)
                self.last_recalc = datetime.fromisoformat(state.get('last_recalc', datetime.now(timezone.utc).isoformat()))
                logger.info(f"📂 State loaded: {len(self.open_orders)} open orders, {self.completed_cycles} cycles")
            except Exception as e:
                logger.warning(f"Could not load state: {e}")
    
    def save_state(self):
        """Save grid state to file"""
        state = {
            'grid_range': {'low': self.grid_low, 'high': self.grid_high},
            'grid_levels': self.grid_levels,
            'open_orders': self.open_orders,
            'completed_cycles': self.completed_cycles,
            'total_profit_usd': self.total_profit,
            'btc_inventory': self.btc_inventory,
            'last_recalc': self.last_recalc.isoformat()
        }
        try:
            with open(STATE_FILE, 'w') as f:
                json.dump(state, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save state: {e}")
    
    def get_24h_stats(self) -> Tuple[float, float]:
        """Fetch 24h high and low from KuCoin"""
        try:
            stats = self.market_client.get_24h_stats(SYMBOL)
            high = float(stats.get('high', 0))
            low = float(stats.get('low', 0))
            return high, low
        except Exception as e:
            logger.error(f"Failed to get 24h stats: {e}")
            self.consecutive_errors += 1
            return 0, 0
    
    def calculate_grid(self) -> bool:
        """Calculate grid range and levels"""
        high, low = self.get_24h_stats()
        if high == 0 or low == 0:
            return False
        
        # Add 0.5% padding
        self.grid_high = high * 1.005
        self.grid_low = low * 0.995
        
        # Calculate 10 evenly spaced levels
        step = (self.grid_high - self.grid_low) / (GRID_LEVELS - 1)
        self.grid_levels = [round(self.grid_low + (step * i), 2) for i in range(GRID_LEVELS)]
        
        self.last_recalc = datetime.now(timezone.utc)
        logger.info(f"📊 Grid calculated: ${self.grid_low:,.2f} - ${self.grid_high:,.2f}")
        logger.info(f"   Levels: {len(self.grid_levels)} levels, ${step:,.2f} spacing")
        return True
    
    def get_current_price(self) -> float:
        """Get current BTC price"""
        try:
            ticker = self.market_client.get_ticker(SYMBOL)
            return float(ticker.get('price', 0))
        except Exception as e:
            logger.error(f"Failed to get price: {e}")
            return 0
    
    def get_balance(self) -> Tuple[float, float]:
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
    
    def place_grid_orders(self, current_price: float):
        """Place initial buy and sell orders at grid levels"""
        usdt_balance, btc_balance = self.get_balance()
        
        if usdt_balance < MIN_BALANCE:
            logger.warning(f"Low balance: ${usdt_balance:.2f} USDT (min: ${MIN_BALANCE})")
            return False
        
        logger.info(f"💰 Balance: ${usdt_balance:.2f} USDT, {btc_balance:.6f} BTC")
        
        # Cancel any existing orders first
        self.cancel_all_orders()
        
        self.open_orders = []
        
        for i, level in enumerate(self.grid_levels):
            if level >= current_price:
                # Above current price = SELL order (we need BTC first)
                # For now, skip sell orders until we have BTC inventory
                pass
            else:
                # Below current price = BUY order
                size = round(ORDER_SIZE_USD / level, 6)
                
                if self.dry_run:
                    logger.info(f"[DRY RUN] Would place BUY: {size} BTC @ ${level:,.2f}")
                    order_id = f"DRY_BUY_{i}_{int(time.time())}"
                else:
                    try:
                        order = self.trade_client.create_limit_order(
                            SYMBOL,
                            side='buy',
                            price=str(round(level, 1)),
                            size=str(size),
                            client_oid=f"GRID_BUY_{i}_{int(time.time())}"
                        )
                        order_id = order.get('orderId', 'unknown')
                        logger.info(f"✅ BUY order placed: {order_id[:20]}... @ ${level:,.2f}")
                    except Exception as e:
                        logger.error(f"Failed to place BUY order at ${level}: {e}")
                        continue
                
                self.open_orders.append({
                    'level': i,
                    'side': 'buy',
                    'price': level,
                    'size': size,
                    'order_id': order_id,
                    'placed_at': datetime.now(timezone.utc).isoformat()
                })
        
        logger.info(f"📋 Placed {len(self.open_orders)} initial orders")
        self.save_state()
        return True
    
    def cancel_all_orders(self):
        """Cancel all open orders"""
        if self.dry_run:
            logger.info("[DRY RUN] Would cancel all orders")
            return
        
        try:
            # Get all open orders
            orders = self.trade_client.get_order_list(symbol=SYMBOL)
            active_orders = [o for o in orders.get('items', []) if o.get('isActive') == True]
            for order in active_orders:
                try:
                    self.trade_client.cancel_order(order.get('id'))
                    logger.info(f"Cancelled: {order.get('id', 'unknown')[:20]}...")
                except:
                    pass
            if not active_orders:
                logger.info("No active orders to cancel")
        except Exception as e:
            logger.error(f"Error cancelling orders: {e}")
    
    def check_filled_orders(self):
        """Check for filled orders and replace them"""
        if self.dry_run:
            # Simulate fills for dry run
            return
        
        try:
            # Get filled orders in last 5 minutes
            end_time = int(time.time() * 1000)
            start_time = end_time - (5 * 60 * 1000)
            
            # Try different method to get fills
            try:
                fills = self.trade_client.get_fill_list(
                    'TRADE',
                    symbol=SYMBOL,
                    startAt=start_time,
                    endAt=end_time
                )
            except TypeError:
                # Fallback - skip fill checking for now
                fills = {'items': []}
            
            for fill in fills.get('items', []):
                fill_price = float(fill.get('price', 0))
                fill_side = fill.get('side', '').lower()
                fill_size = float(fill.get('size', 0))
                
                # Find which level this was
                level_idx = None
                for i, level in enumerate(self.grid_levels):
                    if abs(level - fill_price) < 1:
                        level_idx = i
                        break
                
                if level_idx is None:
                    continue
                
                if fill_side == 'buy':
                    # BUY filled - place SELL one level up
                    if level_idx < len(self.grid_levels) - 1:
                        sell_price = self.grid_levels[level_idx + 1]
                        profit = (sell_price - fill_price) * fill_size
                        
                        logger.info(f"💰 BUY filled @ ${fill_price:,.2f} → placing SELL @ ${sell_price:,.2f}")
                        logger.info(f"   Potential profit: ${profit:.2f}")
                        
                        try:
                            order = self.trade_client.create_limit_order(
                                SYMBOL,
                                side='sell',
                                price=str(sell_price),
                                size=str(fill_size),
                                client_oid=f"GRID_SELL_{level_idx+1}_{int(time.time())}"
                            )
                            self.btc_inventory += fill_size
                            logger.info(f"✅ SELL order placed: {order.get('orderId', 'unknown')[:20]}...")
                        except Exception as e:
                            logger.error(f"Failed to place SELL: {e}")
                
                elif fill_side == 'sell':
                    # SELL filled - place BUY one level down
                    if level_idx > 0:
                        buy_price = self.grid_levels[level_idx - 1]
                        profit = (fill_price - self.grid_levels[level_idx - 1]) * fill_size
                        
                        logger.info(f"💰 SELL filled @ ${fill_price:,.2f} → placing BUY @ ${buy_price:,.2f}")
                        logger.info(f"   Cycle profit: ${profit:.2f}")
                        
                        self.completed_cycles += 1
                        self.total_profit += profit
                        self.btc_inventory -= fill_size
                        
                        try:
                            order = self.trade_client.create_limit_order(
                                SYMBOL,
                                side='buy',
                                price=str(buy_price),
                                size=str(fill_size),
                                client_oid=f"GRID_BUY_{level_idx-1}_{int(time.time())}"
                            )
                            logger.info(f"✅ BUY order placed: {order.get('orderId', 'unknown')[:20]}...")
                        except Exception as e:
                            logger.error(f"Failed to place BUY: {e}")
                
                self.save_state()
        
        except Exception as e:
            logger.error(f"Error checking fills: {e}")
            self.consecutive_errors += 1
    
    def should_recalculate(self, current_price: float) -> bool:
        """Check if price moved outside grid range"""
        if current_price > self.grid_high or current_price < self.grid_low:
            logger.info(f"📈 Price ${current_price:,.2f} outside grid range, recalculation needed")
            return True
        
        # Also recalc every 6 hours
        hours_since_recalc = (datetime.now(timezone.utc) - self.last_recalc).total_seconds() / 3600
        if hours_since_recalc >= RECALC_INTERVAL_HOURS:
            logger.info(f"⏰ {hours_since_recalc:.1f}h since last recalc, checking...")
            return True
        
        return False
    
    def log_summary(self):
        """Log hourly summary"""
        logger.info("=" * 60)
        logger.info(f"📊 GRID SUMMARY")
        logger.info(f"   Range: ${self.grid_low:,.2f} - ${self.grid_high:,.2f}")
        logger.info(f"   Open orders: {len(self.open_orders)}")
        logger.info(f"   Completed cycles: {self.completed_cycles}")
        logger.info(f"   Total profit: ${self.total_profit:.2f}")
        logger.info(f"   BTC inventory: {self.btc_inventory:.6f}")
        logger.info("=" * 60)
    
    def run(self):
        """Main loop"""
        logger.info("=" * 60)
        logger.info("🔥 KUCOIN BTC GRID BOT STARTED")
        logger.info("=" * 60)
        
        if not self.calculate_grid():
            logger.error("Failed to calculate initial grid")
            return
        
        current_price = self.get_current_price()
        if current_price == 0:
            logger.error("Failed to get current price")
            return
        
        logger.info(f"📈 Current BTC price: ${current_price:,.2f}")
        
        # Place initial orders
        self.place_grid_orders(current_price)
        
        last_summary = time.time()
        
        try:
            while True:
                current_price = self.get_current_price()
                
                if current_price == 0:
                    self.consecutive_errors += 1
                    if self.consecutive_errors >= 3:
                        logger.error("3 consecutive errors, pausing 5 minutes")
                        time.sleep(300)
                        self.consecutive_errors = 0
                    continue
                
                self.consecutive_errors = 0
                
                # Check if grid needs recalculation
                if self.should_recalculate(current_price):
                    logger.info(f"🔄 Grid recalculation: ${self.grid_low:,.2f}-${self.grid_high:,.2f}")
                    self.cancel_all_orders()
                    if self.calculate_grid():
                        self.place_grid_orders(current_price)
                
                # Check for fills
                self.check_filled_orders()
                
                # Log summary every hour
                if time.time() - last_summary >= 3600:
                    self.log_summary()
                    last_summary = time.time()
                
                time.sleep(30)  # Check every 30 seconds
                
        except KeyboardInterrupt:
            logger.info("\n👋 Shutting down...")
        finally:
            self.save_state()
            self.remove_lockfile()

if __name__ == "__main__":
    bot = GridBot()
    bot.run()
