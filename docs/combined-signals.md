# Combining trade signals: research notes and backtest (Dec 2026)

Why the `confluence` strategy exists, what it does, and how it compared with `trend_rsi`.

## What the research says

1. **Trend and momentum signals do work in crypto, but mostly over days and weeks, not hours.**
   Hudson & Urquhart tested about 15,000 technical rules on BTC, ETH, XRP and LTC. A large share stayed
   significant after correcting for data snooping. The out-of-sample results were weaker, and BTC rules lost
   money in early 2018 ([Annals of Operations Research, 2019](https://link.springer.com/article/10.1007/s10479-019-03357-1)).
   Liu & Tsyvinski find strong time-series momentum in crypto at 1 to 4 week horizons
   ([NBER w24877](https://www.nber.org/papers/w24877)).
2. **Costs decide everything. Slower rules survive bigger fees.** Detzel et al. found moving-average rules on
   bitcoin can break even after switching costs of about 1.1% (5-day average) up to about 4.5% (100-day average)
   ([summary](https://www.cxoadvisory.com/currency-trading/timing-bitcoin-with-smas/),
   [paper](https://ideas.repec.org/a/bla/finmgt/v50y2021i1p107-137.html)).
   Coinbase charges this account about 1.2% per side, so roughly 2.5% per round trip with slippage. A rule
   that trades every few days can't beat that. Rules that hold for weeks can.
3. **Several trend signals together beat one tuned signal.** An ensemble of Donchian breakout models with
   different lookbacks, plus volatility-based sizing, gave a net Sharpe above 1.5 on a survivorship-free
   crypto dataset ([Zarattini, Pagani & Barbon, 2025](https://ideas.repec.org/p/chf/rpseri/rp2580.html)).
   A 2026 study combines a momentum entry with an ATR trailing stop and notes that the trailing stop does
   most of the risk control. Its results also fade as costs rise
   ([arXiv 2602.11708](https://arxiv.org/pdf/2602.11708)).
4. **Short-horizon effects exist but are too small for retail fees.** Intraday momentum in bitcoin is real
   ([Bitcoin intraday time-series momentum](https://research.birmingham.ac.uk/en/publications/bitcoin-intraday-time-series-momentum/)),
   but its edge is far below a 2.5% round trip.

**Takeaway for this bot:** require several independent trend signals to agree, enter only on a fresh breakout
(so it doesn't buy every candle of a trend, and Claude reviews stay rare), hold for weeks, and use stops wide
enough that normal hourly noise doesn't hand the gains to fees.

## Why trend_rsi loses on Coinbase

`trend_rsi` reacts to hourly candles. Its stops are 2 × the *hourly* ATR (about 1.5% on BTC), and it exits on
an hourly EMA cross. Over 10 years of BTC its trades moved about +0.2% on average before costs, against about
2.5% in fees and slippage per round trip. That's why almost every trade loses (2–3% win rate). Changing
filters won't fix that. The trades are simply too short for this fee level.

## The `confluence` strategy

Hourly candles. Lengths are in candles, so 168 is about 1 week.

| Part | Rule |
|---|---|
| Votes (5) | 7-day momentum up · 30-day momentum up · price above its 480-candle (20-day) EMA · 120-EMA above the 480-EMA · more volume on up candles than down candles over 7 days |
| Buy | All 5 votes up (`min_votes`) **and** price closes above the highest high of the last 168 candles (`entry_len`) |
| Sell | 2 or fewer votes still up (`exit_votes`), or a close below the lowest low of the last 240 candles (`exit_len`) |
| Stops | The engine's usual stop-loss, break-even and trailing stop. The strategy reports 10 × the hourly ATR (`atr_scale`), so stops sit about as far away as a daily-candle strategy's would |
| Optional | `er_min` skips choppy markets (Kaufman efficiency ratio over 7 days) |

It needs about 730 hourly candles of history. The engine now loads that automatically.

## Backtest results (walk-forward, after fees)

Settings: Coinbase fee 1.2% per side, 0.05% slippage, the bot's real risk rules (10% max position, ATR
stops, break-even, trailing stop), and the BTC 50-day regime filter on. Each fold tunes on 2 stretches of
history and is scored on the next, unseen stretch. Returns are **% of the whole account**, because each
trade uses at most 10% of it. Hold-same-size means holding 10% of the account in the coin for the same
unseen stretches.

| Data (unseen part) | confluence | trend_rsi | hold same size |
|---|---|---|---|
| BTC, Bitstamp hourly, 10 folds (Dec 2017 to Dec 2026) | **+10.2%** (68 trades, PF 1.86) | −13.9% (67 trades, PF 0.11) | +38.6% |
| BTC-USD, Coinbase, 4 folds (Dec 2024 to Dec 2026) | −4.8% (25 trades) | −10.1% (40 trades) | −5.8% |
| ETH-USD, Coinbase, 4 folds | **+0.6%** (11 trades) | −3.2% (14 trades) | −5.9% |
| SOL-USD, Coinbase, 4 folds | **+3.2%** (15 trades) | −2.1% (7 trades) | −8.5% |
| XRP-USD, Coinbase, 4 folds | −3.2% (12 trades) | −4.0% (17 trades) | −8.0% |
| DOGE-USD, Coinbase, 4 folds | −3.9% (14 trades) | −3.7% (11 trades) | −13.5% |

How to read it:
- `confluence` beat `trend_rsi` on 5 of 6 tests. DOGE was a tie.
- Over 10 years of BTC it made money on unseen data, but far less than just holding. It's in the market
  about a third of the time and never more than 10% of the account.
- In the 2025–26 bear market on Coinbase data it still lost a little on BTC, XRP and DOGE. It lost less than
  holding, and less than `trend_rsi`. No long-only rule wins much in a market falling that hard.
- Buys are rare, about 10 a year per coin. That keeps fees and Claude review costs low.

**Caveats.** The default settings and tuning grid were chosen for slow trading because of the fee research
above. I picked them after looking at full-history BTC results, so the BTC Bitstamp number is somewhat
optimistic. The Coinbase tests have few trades (11–25 per coin), so they are weak evidence on their own. The
Claude veto and the market-condition filters (ETF flows, funding, Fear & Greed) aren't simulated.

## Reproduce

`python -m app.backtest --market coinbase --symbol ETH-USD --interval 60m --bars 26000 --strategy confluence --walkforward --regime`
(needs internet access to Coinbase).
