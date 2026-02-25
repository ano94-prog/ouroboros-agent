"""
Telegram notification sender for KuCoin Futures Bot
"""
import requests
import logging
from config import TELEGRAM_ENABLED, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, MULTIPLIER

logger = logging.getLogger("futures_bot")


def escape_html(text: str) -> str:
    """Escape HTML special characters for Telegram."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def send_telegram(message: str):
    """Send Telegram notification."""
    if not TELEGRAM_ENABLED or not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        # Escape HTML in message to prevent parse errors
        safe_message = escape_html(message)
        resp = requests.post(url, json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": safe_message,
            "parse_mode": "HTML",
        }, timeout=5)
        if resp.status_code != 200:
            logger.error(f"Telegram error: {resp.text}")
    except Exception as e:
        logger.error(f"Telegram send failed: {e}")


def notify_trade_open(direction: str, size: int, price: float, signal: dict):
    """Send trade entry notification."""
    msg = (
        f"🚀 <b>FUTURES TRADE</b>\n"
        f"Direction: <b>{direction}</b>\n"
        f"Contracts: {size} (~${size * price * MULTIPLIER:,.2f})\n"
        f"Price: ${price:,.2f}\n"
        f"Signal: {signal.get('strength', 'N/A')}\n"
        f"Regime: {signal.get('regime', 'N/A')}\n"
        f"RSI: {signal['indicators'].get('rsi_15m', 'N/A')}\n"
        f"BB Width: {signal['indicators'].get('bb_width', 'N/A')}"
    )
    send_telegram(msg)


def notify_trade_close(direction: str, entry: float, exit_price: float,
                       pnl: float, reason: str, duration_min: int):
    """Send trade exit notification."""
    emoji = "✅" if pnl >= 0 else "❌"
    msg = (
        f"{emoji} <b>FUTURES CLOSED</b>\n"
        f"Direction: {direction}\n"
        f"Entry: ${entry:,.2f}\n"
        f"Exit: ${exit_price:,.2f}\n"
        f"PnL: <b>${pnl:+.2f}</b>\n"
        f"Reason: {reason}\n"
        f"Duration: {duration_min}min"
    )
    send_telegram(msg)


def notify_status(balance: float, equity: float, position: dict = None):
    """Send bot start / status notification."""
    pos_text = "None"
    if position:
        qty = int(position.get("currentQty", 0))
        if qty != 0:
            direction = "LONG" if qty > 0 else "SHORT"
            unrealized = float(position.get("unrealisedPnl", 0))
            pos_text = f"{direction} {abs(qty)} contracts (PnL: ${unrealized:+.2f})"

    msg = (
        f"🤖 <b>FUTURES BOT Started</b>\n"
        f"Balance: ${balance:,.2f}\n"
        f"Equity: ${equity:,.2f}\n"
        f"Position: {pos_text}"
    )
    send_telegram(msg)


def notify_error(error: str):
    """Send error notification."""
    msg = f"⚠️ <b>Futures Error</b>\n{error}"
    send_telegram(msg)


def notify_circuit_breaker():
    """Send circuit breaker notification."""
    msg = (
        f"🛑 <b>CIRCUIT BREAKER</b>\n"
        f"3 consecutive losses.\n"
        f"Trading paused for 6 hours."
    )
    send_telegram(msg)
