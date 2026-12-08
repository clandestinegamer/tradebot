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

## Maker exits: strategy sells as limit orders too (`[execution] maker_exits`, on by default)

Most of confluence's exits are not emergencies. 97 of 115 sells on the 2023–2026 coins were "trend faded"
signals decided on a closed hourly candle. So those sells now rest as a post-only **limit sell 0.05% above
the price** and pay the maker fee. If nothing fills within `maker_wait_minutes` (30), the order is cancelled
and the position is **sold at the market anyway**, so an exit is never skipped. Stops, trailing stops and
take-profits still sell at the market at once, and a stop hit while a limit sell is waiting cancels it first.
The Radar shows the waiting sell; the Lab's ⚡ line includes it.

Backtest with the 50-day BTC check on (same data as above, summed % of each coin's slice):

| Strategy | Market orders | Limit buys (PR 10) | Limit buys + sells | Win rate |
|---|---|---|---|---|
| Slow trend confluence, 5 coins 2023–26 | +3.1% | +6.4% | **+9.2%** | 30% → 34% → 36% |
| Slow trend confluence, BTC 2016–26 | +20.8% | +26.3% | **+29.4%** | 36% → 39% → 39% |
| Trend + RSI, 5 coins 2023–26 | −22.8% | −15.4% | −15.0% | 4% → 28% → 28% |

Limit sells filled 98 of 105 signal exits on the coins and 67 of 75 on BTC; the rest fell back to market.
The fill test is "the next hour's high traded above the limit"; the live wait is 30 minutes, so live fills
may be a little lower. Trend + RSI barely changes because almost all of its exits are stops.

(These numbers are slightly lower than the table above because the saved 10-year BTC file had broken
timestamps, so earlier runs skipped the 50-day check. The file is fixed.)

## Also tested this round and not shipped

- **Smarter 50-day check.** Per-coin trend, BTC 20/200-day, or quarter-size buys in a downtrend instead of no
  buys. For confluence it barely matters (+1.3% a coin with the check, +1.4% without), because confluence
  already needs an uptrend. For trend + RSI, removing it loses more (−3.1% → −5.4% a coin). Loosening it
  would not create profitable trades now, since confluence itself sees no uptrend in any coin.
- **Auto grid bot** (limit buys every 2–5% down, sell each one step up, maker fee both sides). Every closed
  grid trade wins (87–100% win rate), but the coins it is left holding after a fall sink the account:
  −13% to −90% on the 2023–26 coins, worse than holding in most settings, and −57% in BTC's 2018. This is
  the "high win rate" trap: closed trades win, the account loses.
- **Interest on idle USDC.** Coinbase now pays USDC rewards (3.75%) only to paid Coinbase One members,
  so on a $50 account the fee costs more than it earns.
- **Bigger positions.** Raising risk per trade scales confluence's profit and drawdown together (BTC
  2016–26: +26% at 1% risk, +65% at 2%, +108% at 3%, drawdown −4% → −9% → −13%). Same edge, more risk,
  so it's left as a setting for later, after live results.
