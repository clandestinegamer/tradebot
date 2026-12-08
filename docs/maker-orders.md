# Maker-first buys (limit orders at the maker fee)

**What changed.** On Coinbase, a buy signal no longer sends a market order. The bot places a **post-only
limit buy** 0.05% below the price and leaves it on the order book for up to 30 minutes
(`[execution] maker_orders`, `maker_wait_minutes`, `maker_offset_pct`). Coinbase charges the **maker fee**
(lowest tier ~0.6%, `[maker_fees] coinbase`) instead of the taker fee (~1.2%, `[fees] coinbase`).

- **Filled:** the position opens at the limit price, with the usual stop distance. Telegram and the event log
  say "limit order (maker fee)".
- **Not filled in 30 min:** the order is cancelled and that trade is **skipped** (shown as "missed" in the
  signal log). This is the honest cost: some of the trades that run straight up leave without you.
- **Sells, stops and take-profits stay market orders**, so an exit always goes through.
- While an order waits, the live price feed watches that coin and the Radar shows "Limit buy waiting at …".
- Paper mode fills the order only when a live price trades *below* the limit. Touching it isn't enough,
  because on a real exchange other orders at that price are ahead in the queue.
- Live mode (Coinbase only) uses Advanced Trade `limit_limit_gtc` with `post_only: true`, polls the order
  each check and cancels it at the deadline, keeping any partial fill. **Not yet tried against Coinbase's
  live servers.** Try one ~$1 order before relying on it. Other markets keep market orders.

## Backtest (buys at maker fee, missed if the bar never trades through the limit)

Coinbase hourly candles Dec 2023 to Dec 2026, BTC/ETH/SOL/XRP/DOGE, summed % of each coin's slice:

| Strategy | Market orders (1.2%) | Limit buys (0.6% in, 1.2% out) | Win rate | Missed buys |
|---|---|---|---|---|
| Slow trend confluence | +5.7% | **+9.0%** | 30% → 37% | 10 of 135 |
| Trend + RSI | −39.2% | −27.0% | 3% → 21% | 10 |

BTC (Bitstamp) hourly 2016 to 2026: confluence +22.1% → **+27.8%**, win rate 38% → 42%, 6 missed.
Trend + RSI −25.9% → −16.3%.

The Lab tab now shows this as a ⚡ line on every strategy card.

## What didn't work: buying crashes (tested, not shipped)

A "bounce" rule that rests a limit buy far below the 72-hour average (5–15 ATRs) and sells at a fixed
target looked like the obvious way to trade in a falling market with a high win rate.

- Small targets do give high win rates: 80–84% of trades won with a 1.5% target. **Each of those settings
  still lost money after fees.** The few big losses were larger than all the small wins.
- The best setting on the 2023–2026 coins (+0.5% a trade after fees) fell to about zero on the later half
  of the data, and **lost money on 10 years of BTC even with zero fees.**

So no rule here reaches a 90% win rate *and* makes money after fees. Cutting the fee is the one change that
helps every strategy, which is why it shipped instead.
