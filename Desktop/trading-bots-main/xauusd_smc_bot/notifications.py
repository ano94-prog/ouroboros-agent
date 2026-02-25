"""Simple Telegram notifications"""
import os
import requests

BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '7954609199:AAH7iVOm2V9ZgCgwP-zXlV7xJt6mF8fY7x8')
CHAT_ID = os.getenv('TELEGRAM_CHAT_ID', '7954609199')

def send_message(message):
    """Send Telegram message"""
    if not BOT_TOKEN or not CHAT_ID:
        print(f"Telegram not configured. Message: {message}")
        return
    
    try:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        payload = {
            'chat_id': CHAT_ID,
            'text': message,
            'parse_mode': 'HTML'
        }
        response = requests.post(url, json=payload, timeout=10)
        return response.status_code == 200
    except Exception as e:
        print(f"Telegram error: {e}")
        return False
