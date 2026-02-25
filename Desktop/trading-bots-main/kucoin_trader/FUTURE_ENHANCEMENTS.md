# Future Trading Bot Enhancements

Status: **PENDING** — Do not implement until current strategy data is collected (target: 2-3 weeks)

---

## 1. Volume Confirmation Filter
**Trigger:** When BB width expands above 0.015 after squeeze
**Filter:** Require volume 1.5-2x recent 20-period average
**Skip condition:** Low volume breakout = likely fake-out
**Rationale:** Breakouts on low volume often fail; high volume confirms conviction

---

## 2. Multi-Timeframe Trend Filter
**Primary:** 15m candles (current)
**Higher TF:** 1h trend check
**Long entry condition:** 1h trend must be bullish (price above 1h EMA21 or EMA50)
**Short entry condition:** 1h trend must be bearish
**Rationale:** Avoid counter-trend trades; align with higher timeframe bias

---

## 3. Trailing Stop Option (Post-Squeeze)
**Current:** Fixed take-profit at upper BB
**Alternative:** 0.5% trailing stop from entry
**Benefit:** Lock in profits on strong moves; let winners run
**Trade-off:** May give back some profit vs fixed target

---

## 4. Funding Rate Filter
**Data source:** KuCoin perpetual futures funding rate
**Long entry blocker:** Skip if funding rate extremely positive (>0.01%)
**Position sizing:** Reduce size if funding moderately positive
**Rationale:** High funding = overleveraged longs = potential reversal incoming

---

## Decision Timeline
- **Current focus:** Collect squeeze data with existing thresholds
- **Review data:** After 2-3 weeks of squeeze events logged
- **Implement:** Based on which filters would have improved performance

## Current Baseline (Do Not Change)
- BB width threshold: 0.015
- RSI cap: 70 (15m), 65 (1h)
- Position size: 40% (squeeze breakout)
- Take profit: Upper BB or trailing stop (fixed for now)

---

Last updated: 2026-02-16
