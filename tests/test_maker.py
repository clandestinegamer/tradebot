"""Maker-first buys: resting post-only limit orders at the maker fee (paper simulation + backtest)."""
import time

import numpy as np
import pandas as pd

from app.ai_review import AIReviewer
from app.backtest import MakerSim, run_backtest
from app.brokers.coinbase import CoinbaseClient
from app.config import AICfg, Config, ExecutionCfg, RiskCfg, Secrets, SignalsCfg, SymbolCfg, load_config
from app.engine import Engine
from app.execution import PaperExecutor
from app.models import Signal
from app.storage import Store
from tests.test_bot import FakeAI, FakeData, candles_from, v_shape


def make(maker_orders=True, market="coinbase", symbol="BTC-USD"):
    sym = SymbolCfg(symbol, market, "60m", "trend_rsi", params={"long_ma": 0, "adx_min": 0, "vol_mult": 0})
    cfg = Config(symbols=[sym], ai=AICfg(enabled=False, web_search=False), secrets=Secrets(dashboard_token="x"),
                 starting_cash_krw=10_000_000, signals=SignalsCfg(enabled=False), weekly_review=False,
                 execution=ExecutionCfg(maker_orders=maker_orders, maker_wait_minutes=30, maker_offset_pct=0.05))
    store = Store(":memory:")
    data = FakeData(v_shape())
    eng = Engine(cfg, store, data, PaperExecutor(cfg, store), AIReviewer(cfg.ai, "", client=FakeAI()))
    return eng, sym, data


def buy_signal(eng, sym, price=100.0):
    sig = Signal("BUY", "test setup", price, 2.0, {})
    eng._try_buy(sym, sig, price, 1.0, "b0100", eng.data.df)


def test_config_has_maker_fee_for_coinbase_only():
    cfg = load_config("config.toml")
    assert cfg.execution.maker_orders is True
    assert cfg.maker_fee_rate("coinbase") == 0.006 and cfg.fee_rate("coinbase") == 0.012
    assert cfg.maker_fee_rate("upbit") is None


def test_buy_rests_as_limit_then_fills_at_maker_fee():
    eng, sym, _ = make()
    buy_signal(eng, sym, 100.0)
    o = eng.pending_order(sym.key)
    assert o and abs(o["limit"] - 99.95) < 1e-9
    assert eng.store.position(sym.key) is None
    assert eng._check_maker(sym, 99.95, 1.0) is True           # touching the limit is not a fill
    assert eng.store.position(sym.key) is None
    eng._check_maker(sym, 99.90, 1.0)                           # trades through it: filled
    pos = eng.store.position(sym.key)
    assert pos and pos.avg_price == 99.95 and eng.pending_order(sym.key) is None
    t = eng.store.trades()[0]
    assert abs(t["fee_krw"] - t["value_krw"] * 0.006) < 1e-6     # maker fee, not the 1.2% taker fee
    assert abs((pos.avg_price - pos.stop) - o["stop_dist"]) < 1e-9 and o["stop_dist"] > 0


def test_unfilled_limit_expires_and_trade_is_skipped():
    eng, sym, _ = make()
    buy_signal(eng, sym, 100.0)
    o = eng.pending_order(sym.key)
    o["expires"] = time.time() - 1
    eng.store.set(f"maker:{sym.key}", o)
    assert eng._check_maker(sym, 103.0, 1.0) is False           # price ran away
    assert eng.store.position(sym.key) is None and eng.pending_order(sym.key) is None
    assert any("missed" in s["outcome"] for s in eng.store.signals(10))


def test_market_order_when_maker_off_or_market_unsupported():
    for kw in (dict(maker_orders=False), dict(market="upbit", symbol="KRW-BTC")):
        eng, sym, _ = make(**kw)
        buy_signal(eng, sym, 100.0)
        assert eng.pending_order(sym.key) is None and eng.store.position(sym.key) is not None


def test_backtest_maker_pays_less_but_can_miss():
    df = candles_from(v_shape(n_down=80, n_up=200, seed=3))
    risk = RiskCfg(trail_atr=0, breakeven_r=0)
    p = {"long_ma": 0, "adx_min": 0, "vol_mult": 0}
    taker = run_backtest(df, "trend_rsi", "coinbase", risk, 0.012, params=p)
    maker = run_backtest(df, "trend_rsi", "coinbase", risk, 0.012, params=p, maker=MakerSim(0.006))
    assert "maker_missed" in maker
    assert maker["trades"] + maker["maker_missed"] >= taker["trades"] - 1
    if maker["trades"]:
        assert any(t.get("maker_in") for t in maker["log"])
    gap = df.copy()
    gap["low"] = np.maximum(gap["low"], gap["open"])          # price never dips below the open: nothing fills
    none = run_backtest(gap, "trend_rsi", "coinbase", risk, 0.012, params=p, maker=MakerSim(0.006))
    assert none["trades"] == 0


def test_coinbase_post_only_order_body():
    sent = {}

    class C(CoinbaseClient):
        def _req(self, method, path, params=None, body=None, signed=False):
            if "products" in path:
                return {"base_increment": "0.00000001", "quote_increment": "0.01", "base_currency_id": "BTC",
                        "quote_currency_id": "USD"}
            sent.update(body or {})
            return {"success": True, "success_response": {"order_id": "abc"}}

    oid = C("k", "s").buy_limit_post_only("BTC-USD", 0.00012345678, 90123.456)
    cfg = sent["order_configuration"]["limit_limit_gtc"]
    assert oid == "abc" and cfg["post_only"] is True and cfg["limit_price"] == "90123.45"
    assert sent["side"] == "BUY" and cfg["base_size"] == "0.00012345"
