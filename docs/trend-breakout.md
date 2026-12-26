# Practice mode: slow-trend breakout, sold patiently (Dec 2026)

Why the trade coach's practice mode stopped buying "whichever setup looks least bad" and now waits for one setup.

## What was wrong

Practice bought the setup with the best last two months, at market, and sold it with the swing plan (+10% / -5%)
and a 3% lock-in. Seven practice trades closed Dec 21 to 25: the wins were $0.00 to $0.03 and the two full stops
were -$0.31 and -$0.34. Replaying that policy (re-picking the setup every 30 days from the six months before,
BTC/ETH/SOL/XRP/DOGE, 1.2% taker fee) shows the same shape:

| Policy, market buys, Jul 2025 to Dec 2026 | Trades | Won | Average per trade after fees |
|---|---|---|---|
| Old practice policy | 979 | 57% | -2.73% |
| Slow-trend breakout + patient plan | 59 | 73% | -0.45% |

## The rule

- **Buy** when an hourly candle closes above the 7-day high with all five slow trend signals up: the `confluence`
  strategy's own entry rule (`coach.trend_breakout`, checked against `Confluence.decide` in the tests).
- **Sell** at +20%, at -20%, or after 30 days. Once up 6%, the stop moves to break-even after fees.
- **Size** is the preset share of cash, cut so that a full stop with both fees costs at most `risk_per_trade_pct`.
- All coach buys now also obey the daily loss limit, buys per day, open positions and the one-position rule for
  coins that move together. Before, only strategy buys did.

## Longer replays

| Market buys | Trades | Won | Average per trade | Average win | Average loss |
|---|---|---|---|---|---|
| 5 coins, Jan 2024 to Dec 2026 | 166 | 76% | +0.11% | +5.2% | -16.0% |
| BTC (Bitstamp), 2016 to 2026 | 133 | 77% | +1.53% | +6.5% | -14.7% |

With limit buys on a dip: 72% and -0.15% on the five coins, 78% and +1.72% on BTC.

## Read this before trusting it

- It is about break-even after fees on recent data, not a money maker. The gain over the old policy comes mostly
  from trading far less and from not paying fees on weak setups.
- About half of all trades are small wins under 1%: the lock-in sells them at break-even. One loss (about -16%)
  undoes about three average wins.
- The sell plan was picked after comparing over a hundred target / stop / time / lock combinations on this same
  data, so expect real results to be somewhat worse. Neighbouring plans (15-25% targets and stops, 5-8% lock,
  limit buys) won 58-85% in every period tested, so the win rate doesn't hang on one lucky setting.
- Entries are rare: about one a month per coin, and none on BTC between Sep 22 and Dec 25, 2026.
- The plain `confluence` strategy, which lets winners run, also made money in replays but won only 35-39% of trades.
