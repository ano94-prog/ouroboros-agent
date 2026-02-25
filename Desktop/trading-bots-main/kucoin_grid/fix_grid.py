with open('/root/kucoin_grid/grid_bot.py', 'r') as f:
    content = f.read()

old = "orders = self.trade_client.get_order_list(SYMBOL)"
new = "orders = self.trade_client.get_order_list(symbol=SYMBOL)"
content = content.replace(old, new)

old2 = """            for order in orders.get('items', []):
                try:
                    self.trade_client.cancel_order(order.get('id'))
                    logger.info(f"🚫 Cancelled: {order.get('id', 'unknown')[:20]}...")
                except:
                    pass"""
new2 = """            active_orders = [o for o in orders.get('items', []) if o.get('isActive') == True]
            for order in active_orders:
                try:
                    self.trade_client.cancel_order(order.get('id'))
                    logger.info(f"Cancelled: {order.get('id', 'unknown')[:20]}...")
                except:
                    pass
            if not active_orders:
                logger.info("No active orders to cancel")"""
content = content.replace(old2, new2)

with open('/root/kucoin_grid/grid_bot.py', 'w') as f:
    f.write(content)
print("Fixed!")
