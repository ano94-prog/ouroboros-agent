#!/usr/bin/env python3
"""
Trading Dashboard - Standalone Daily Reporter
Parses squeeze stats and trade logs, generates daily summary
Runs once per day via cron
"""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

# Paths
SQUEEZE_LOG = '/root/kucoin_trader/logs/squeeze_stats.log'
TRADE_LOG = '/root/kucoin_trader/logs/cron.log'
DAILY_REPORT = '/root/kucoin_trader/logs/daily_report.json'
STATE_FILE = '/root/kucoin_trader/logs/dashboard_state.json'


def parse_squeeze_events():
    """Parse all squeeze events from squeeze_stats.log"""
    events = []
    if not os.path.exists(SQUEEZE_LOG):
        return events
    
    with open(SQUEEZE_LOG, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
                events.append(event)
            except json.JSONDecodeError:
                continue
    return events


def parse_trades_from_log():
    """Parse executed trades from cron.log"""
    trades = []
    if not os.path.exists(TRADE_LOG):
        return trades
    
    with open(TRADE_LOG, 'r') as f:
        content = f.read()
    
    # Pattern for BUY executed
    buy_pattern = r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*?✅ BUY executed at \$(\d+\.?\d*)'
    # Pattern for SELL executed with PnL
    sell_pattern = r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*?✅ SELL executed \| PnL: ([+-]\d+\.?\d*)%'
    
    for match in re.finditer(buy_pattern, content):
        timestamp_str = match.group(1)
        price = float(match.group(2))
        trades.append({
            'type': 'BUY',
            'timestamp': timestamp_str,
            'price': price,
            'pnl_pct': None
        })
    
    for match in re.finditer(sell_pattern, content):
        timestamp_str = match.group(1)
        pnl = float(match.group(2))
        trades.append({
            'type': 'SELL',
            'timestamp': timestamp_str,
            'price': None,
            'pnl_pct': pnl
        })
    
    # Sort by timestamp
    trades.sort(key=lambda x: x['timestamp'])
    return trades


def get_today_date():
    """Get current UTC date as string"""
    return datetime.now(timezone.utc).strftime('%Y-%m-%d')


def filter_today_events(events, date_str):
    """Filter events to today's date"""
    today_events = []
    for event in events:
        event_ts = event.get('timestamp', '')
        if event_ts.startswith(date_str):
            today_events.append(event)
    return today_events


def filter_today_trades(trades, date_str):
    """Filter trades to today's date"""
    return [t for t in trades if t['timestamp'].startswith(date_str)]


def calculate_daily_stats(squeeze_events, trades):
    """Calculate daily statistics"""
    stats = {
        'date': get_today_date(),
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'squeezes': {
            'total': len(squeeze_events),
            'up_breakouts': len([e for e in squeeze_events if e.get('breakout_direction') == 'UP']),
            'down_breakouts': len([e for e in squeeze_events if e.get('breakout_direction') == 'DOWN']),
            'flat_breakouts': len([e for e in squeeze_events if e.get('breakout_direction') == 'FLAT']),
            'avg_duration_hours': round(sum(e.get('duration_hours', 0) for e in squeeze_events) / len(squeeze_events), 2) if squeeze_events else 0,
            'trades_taken': len([e for e in squeeze_events if e.get('trade_entered')]),
            'trades_skipped': len([e for e in squeeze_events if not e.get('trade_entered')])
        },
        'trades': {
            'total_executed': len([t for t in trades if t['type'] == 'SELL']),
            'buys': len([t for t in trades if t['type'] == 'BUY']),
            'wins': len([t for t in trades if t.get('pnl_pct', 0) > 0]),
            'losses': len([t for t in trades if t.get('pnl_pct', 0) < 0]),
            'total_pnl_pct': round(sum(t.get('pnl_pct', 0) for t in trades if t['type'] == 'SELL'), 2),
            'avg_pnl_pct': round(sum(t.get('pnl_pct', 0) for t in trades if t['type'] == 'SELL') / len([t for t in trades if t['type'] == 'SELL']), 2) if any(t['type'] == 'SELL' for t in trades) else 0
        }
    }
    return stats


def load_previous_report():
    """Load previous daily report if exists"""
    if os.path.exists(DAILY_REPORT):
        try:
            with open(DAILY_REPORT, 'r') as f:
                return json.load(f)
        except:
            return None
    return None


def save_report(report):
    """Save daily report"""
    os.makedirs(os.path.dirname(DAILY_REPORT), exist_ok=True)
    with open(DAILY_REPORT, 'w') as f:
        json.dump(report, f, indent=2)


def load_state():
    """Load dashboard state"""
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, 'r') as f:
                return json.load(f)
        except:
            pass
    return {'last_run': None, 'events_processed': 0}


def save_state(state):
    """Save dashboard state"""
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f, indent=2)


def generate_report():
    """Main function to generate daily report"""
    today = get_today_date()
    
    # Parse all data
    all_squeezes = parse_squeeze_events()
    all_trades = parse_trades_from_log()
    
    # Filter to today
    today_squeezes = filter_today_events(all_squeezes, today)
    today_trades = filter_today_trades(all_trades, today)
    
    # Calculate stats
    report = calculate_daily_stats(today_squeezes, today_trades)
    
    # Save report
    save_report(report)
    
    # Update state
    state = {
        'last_run': datetime.now(timezone.utc).isoformat(),
        'events_processed': len(all_squeezes),
        'today_squeezes': len(today_squeezes),
        'today_trades': len(today_trades)
    }
    save_state(state)
    
    # Print summary to stdout (for cron logging)
    print(f"[{today}] Dashboard Report Generated")
    print(f"  Squeezes: {report['squeezes']['total']} (UP: {report['squeezes']['up_breakouts']}, DOWN: {report['squeezes']['down_breakouts']})")
    print(f"  Trades: {report['trades']['total_executed']} (Wins: {report['trades']['wins']}, Losses: {report['trades']['losses']})")
    print(f"  Daily PnL: {report['trades']['total_pnl_pct']}%")
    print(f"  Report saved to: {DAILY_REPORT}")


if __name__ == "__main__":
    generate_report()
