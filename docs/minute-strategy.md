# The 60-second check (`minute` strategy)

The bot already wakes up every 60 seconds (`loop_seconds = 60`). With the `minute` strategy, each wake-up looks
at the 1-minute candle that just closed and decides BUY / SELL / HOLD. Stops and the take-profit don't wait for
the next minute: they are checked on every live price tick (Coinbase WebSocket feed).

## Rules (defaults)

| | |
|---|---|
| Buy | the minute closes above the highest price of the last 24 hours (`breakout = 1440` minutes), the last ~4 hours are rising (20-min EMA > 60-min EMA > 240-min average) and RSI(14) < 80. Optional volume check: `vol_mult` (0 = off). |
| Sell | +6% take-profit (`take_profit_pct`, real-time), the stop (≈ 2 × 30 × the 1-minute ATR, about 4% on BTC, trailing after that), or after 3 days (`max_hold = 4320` minutes). `exit_on_trend = 1` also sells when the 20-min EMA drops below the 60-min EMA. |
| Claude | **not asked** (`claude_review = 0`). One review per buy could happen several times a day per coin; each costs a few cents with web search, so a busy week could use a real share of a $20 budget. Set `claude_review = 1` per coin to turn it back on. |
| 50-day market check | **not applied** (`use_regime = 0`). It judges a months-long trend and right now blocks every crypto buy (BTC ~31% under its 50-day average), while this rule holds for minutes to days and has its own 4-hour trend check. `use_regime = 1` turns it back on. The other market-condition filters ([signals]: ETF flows, funding, Fear & Greed, macro days) still apply. |
| Fees | Coinbase taker ≈ 1.2% per side, ≈ 2.4% round trip. That is why the target is 6% and the stop is wide: a 1-minute ATR on BTC is only ~0.05–0.1%. |

Pick it per coin in **Settings → Watchlist → strategy dropdown → "60-second check"**. The candle size switches to
1-minute automatically (and back to hourly if you switch away).

## Backtest: BTC/USD 1-minute candles, Jan 2025 – Dec 2026

Data: Bitstamp BTC/USD 1-minute candles (public dataset `ff137/bitstamp-btcusd-minute-data`, 1,006,841 minutes,
2025-01-07 → 2026-12-07). Coinbase's own 1-minute history isn't reachable from the cloud; BTC trades at nearly the
same price on both. Same simulator the bot uses (`app/backtest.py`: real stops, trailing, break-even, 10% max
position, risk 1% × 0.75 crypto), ₩70,000 start, fees per side as shown. Return is % of the whole account.
"Hold" = holding the same-size position all year.

| Setting | Fee / side | 2025 | 2026 (bear year) |
|---|---|---|---|
| **default** (24-hour high) | 0% | 94 trades, **+2.1%**, PF 1.22 | 90 trades, **−2.6%**, PF 0.77 |
| | 0.6% | −9.1% | −10.7% |
| | **1.2% (Coinbase)** | 106 trades, **−19.3%**, win 14% | 93 trades, **−19.5%**, win 14% |
| 4-hour high, 3× volume | 0% | 147 trades, −0.6% | 141 trades, −6.9% |
| | 1.2% | −33.1% | −33.1% |
| 1-hour high, 3% target, quick trend exit | 0% | 1,639 trades, −15.0% | 1,401 trades, −15.4% |
| | 1.2% | −78.6% (account too small to keep trading) | −78.6% |
| Hold same size | — | −1.0% to −1.4% | −4.6% |

An earlier sweep of 96 settings (breakout 1 h / 4 h / 24 h, volume filter on/off, 3% / 6% targets, trend exit
on/off, narrow/wide stops, 1- or 3-day holds) found **none that made money after Coinbase fees**, and even before
fees only one of the 96 was above zero in 2026 (+0.1%). A separate test of 1-minute dip-buying (price 2.5–3.5
standard deviations under its 1- or 4-hour average) was no better.

## What this means

- On 1-minute candles the average trade moves the price by about ±0.1% before fees. Coinbase takes ~2.4% per round
  trip, so the fee is 20× the edge. Faster checking doesn't change this; it only adds trades and fees.
- The default is the least-bad setting: about two trades a week on BTC, roughly −20% of the account a year after
  fees in the test. Fine for watching the bot work on paper. **Don't take it live on Coinbase.**
- What would change the picture: much lower fees (Coinbase volume tiers, or maker-only limit orders at ~0.4–0.6%)
  — and even at 0.6% the test lost 9–11% a year — or a slower rule (see `confluence`, docs/combined-signals.md).
