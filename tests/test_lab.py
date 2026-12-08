"""Strategy showdown (app/lab.py): every strategy replayed on the watchlist coins, with and without fees."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd

from app import lab
from app.backtest import run_backtest
from app.config import Config, RegimeCfg, RiskCfg, SymbolCfg


def hourly(n=1500, seed=3):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range("2026-01-01", periods=n, freq="h").strftime("%Y-%m-%dT%H:%M:%S")
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.003, "low": np.minimum(o, c) * 0.997,
                         "close": c, "volume": 1000.0}, index=idx)


class FakeStore(dict):
    def set(self, k, v):
        self[k] = json.loads(json.dumps(v))   # like the real store: must be JSON


def fake_engine(symbols):
    cfg = Config(symbols=symbols, regime=RegimeCfg(enabled=False))
    data = {s.symbol: hourly(seed=i + 3) for i, s in enumerate(symbols)}
    return SimpleNamespace(cfg=cfg, store=FakeStore(start_equity=70_000), _usdkrw=lambda: 1400.0,
                           paused_reason=lambda s: None, data=SimpleNamespace(fx=lambda s: 1400.0),
                           history=lambda s, bars: data[s.symbol].tail(bars))


def test_keep_curve_is_opt_in():
    df = hourly()
    assert "curve" not in run_backtest(df, "trend_rsi", "coinbase", RiskCfg(), 0.012)
    r = run_backtest(df, "trend_rsi", "coinbase", RiskCfg(), 0.012, keep_curve=True)
    assert len(r["curve"]) == r["bars"]


def test_showdown_ranks_by_money_kept_after_fees():
    syms = [SymbolCfg("BTC-USD", "coinbase", "60m", "trend_rsi"), SymbolCfg("ETH-USD", "coinbase", "60m", "trend_rsi"),
            SymbolCfg("AAPL", "etrade", "day", "trend_rsi"),                       # stocks are left out
            SymbolCfg("SOL-USD", "coinbase", "60m", "dip_buy", enabled=False)]     # so are disabled coins
    r = lab.compute(fake_engine(syms), bars=1200)
    json.dumps(r)
    assert [c["symbol"] for c in r["coins"]] == ["BTC-USD", "ETH-USD"]
    assert {x["strategy"] for x in r["strategies"]} == set(lab.LAB_STRATEGIES)
    usd = [x["after_fees"]["usd"] for x in r["strategies"]]
    assert usd == sorted(usd, reverse=True)
    assert r["account_usd"] == 50.0 and r["fee_pct"] == 1.2
    for x in r["strategies"]:
        a, b = x["after_fees"], x["no_fees"]
        assert len(a["curve_usd"]) <= lab.CURVE_POINTS
        if a["trades"]:
            assert b["usd"] >= a["usd"] - 1e-6        # fees never help
            assert x["fees_cost_usd"] == round(b["usd"] - a["usd"], 2)
    assert next(x for x in r["strategies"] if x["strategy"] == "trend_rsi")["in_use"] == ["BTC-USD", "ETH-USD"]


def test_minute_coins_are_replayed_on_hourly_candles():
    seen = []
    eng = fake_engine([SymbolCfg("BTC-USD", "coinbase", "1m", "minute")])
    h = eng.history
    eng.history = lambda s, bars: seen.append(s.interval) or h(s, bars)
    r = lab.compute(eng, bars=1000)
    assert seen == ["60m"] and r["coins"][0]["interval"] == "60m"


def test_showdown_runs_in_background_and_is_cached():
    eng = fake_engine([SymbolCfg("BTC-USD", "coinbase", "60m", "trend_rsi")])
    first = lab.showdown(eng)
    assert "strategies" not in first
    lab._thread.join(30)
    again = lab.showdown(eng)
    assert again["strategies"] and not again["running"]
