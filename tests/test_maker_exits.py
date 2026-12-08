"""Maker exits: strategy sells rest as post-only limit sells (maker fee), falling back to market; stops never wait."""
import time

import numpy as np

from app.backtest import MakerSim, run_backtest
from app.brokers.coinbase import CoinbaseClient
from app.config import RiskCfg, load_config
from app.models import Signal
from tests.test_bot import candles_from, v_shape
from tests.test_maker import make


def open_position(eng, sym, price=100.0):
    eng._try_buy(sym, Signal("BUY", "test setup", price, 2.0, {}), price, 1.0, "b0100", eng.data.df)
    eng._check_maker(sym, price * 0.999, 1.0)            # the limit buy fills
    pos = eng.store.position(sym.key)
    assert pos
    return pos


def strategy_sell(eng, sym, pos, price):
    if eng._maker_exit_on(sym):
        eng._place_maker_sell(sym, pos, price, 1.0, "trend faded")
    else:
        eng._sell(sym, pos, price, 1.0, "trend faded")


def test_config_turns_maker_exits_on():
    assert load_config("config.toml").execution.maker_exits is True


def test_signal_sell_rests_as_limit_then_fills_at_maker_fee():
    eng, sym, _ = make()
    pos = open_position(eng, sym)
    cash0 = eng.ex.cash_krw()
    strategy_sell(eng, sym, pos, 110.0)
    o = eng.pending_sell(sym.key)
    assert o and abs(o["limit"] - 110.055) < 1e-9
    assert eng.store.position(sym.key) is not None             # still held while the order rests
    eng._check_maker_sell(sym, pos, o["limit"], 1.0)            # touching is not a fill
    assert eng.store.position(sym.key) is not None
    eng._check_maker_sell(sym, pos, 110.06, 1.0)                # trades through it
    assert eng.store.position(sym.key) is None and eng.pending_sell(sym.key) is None
    sell = eng.store.trades()[0]
    assert sell["side"] == "SELL" and sell["price"] == o["limit"] and "maker fee" in sell["reason"]
    assert abs(sell["fee_krw"] - sell["value_krw"] * 0.006) < 1e-6
    assert abs(eng.ex.cash_krw() - cash0 - (sell["value_krw"] - sell["fee_krw"])) < 1e-6


def test_unfilled_limit_sell_falls_back_to_market():
    eng, sym, _ = make()
    pos = open_position(eng, sym)
    strategy_sell(eng, sym, pos, 110.0)
    o = eng.pending_sell(sym.key)
    o["expires"] = time.time() - 1
    eng.store.set(f"maker_sell:{sym.key}", o)
    eng._check_maker_sell(sym, pos, 108.0, 1.0)                 # price fell away: sell anyway
    assert eng.store.position(sym.key) is None and eng.pending_sell(sym.key) is None
    sell = eng.store.trades()[0]
    assert "sold at market" in sell["reason"] and abs(sell["fee_krw"] - sell["value_krw"] * 0.012) < 1e-6


def test_stop_hit_cancels_resting_sell_and_sells_at_once():
    eng, sym, _ = make()
    pos = open_position(eng, sym)
    strategy_sell(eng, sym, pos, 100.5)
    assert eng.pending_sell(sym.key)
    eng.fast_check(sym.key, pos.stop - 0.01)                    # real-time stop beats the resting order
    assert eng.store.position(sym.key) is None and eng.pending_sell(sym.key) is None
    sells = [t for t in eng.store.trades() if t["side"] == "SELL"]
    assert len(sells) == 1 and "stop" in sells[0]["reason"]


def test_market_sell_when_maker_off_or_unsupported():
    for kw in (dict(maker_orders=False), dict(market="upbit", symbol="KRW-BTC")):
        eng, sym, _ = make(**kw)
        eng._try_buy(sym, Signal("BUY", "t", 100.0, 2.0, {}), 100.0, 1.0, "b0100", eng.data.df)
        eng._check_maker(sym, 99.9, 1.0)
        pos = eng.store.position(sym.key)
        strategy_sell(eng, sym, pos, 101.0)
        assert eng.pending_sell(sym.key) is None and eng.store.position(sym.key) is None


def test_backtest_maker_exits_pay_less_and_never_skip_an_exit():
    df = candles_from(v_shape(n_down=80, n_up=200, seed=3))
    risk = RiskCfg(trail_atr=0, breakeven_r=0)
    p = {"long_ma": 0, "adx_min": 0, "vol_mult": 0}
    buys = run_backtest(df, "trend_rsi", "coinbase", risk, 0.012, params=p, maker=MakerSim(0.006))
    both = run_backtest(df, "trend_rsi", "coinbase", risk, 0.012, params=p, maker=MakerSim(0.006, exits=True))
    assert both["trades"] == buys["trades"]                     # same trades; only the exit fee/price differ
    assert "maker_exit_missed" in both
    flat = df.copy()
    flat["high"] = np.minimum(flat["high"], flat["open"])       # never trades above the open: limit sells can't fill
    f = run_backtest(flat, "trend_rsi", "coinbase", risk, 0.012, params=p, maker=MakerSim(0.006, exits=True))
    assert not any(t.get("maker_out") for t in f["log"])


def test_coinbase_post_only_sell_rounds_up():
    sent = {}

    class C(CoinbaseClient):
        def _req(self, method, path, params=None, body=None, signed=False):
            if "products" in path:
                return {"base_increment": "0.00000001", "quote_increment": "0.01", "base_currency_id": "BTC",
                        "quote_currency_id": "USD"}
            sent.update(body or {})
            return {"success": True, "success_response": {"order_id": "s1"}}

    oid = C("k", "s").sell_limit_post_only("BTC-USD", 0.00012345678, 90123.451)
    cfg = sent["order_configuration"]["limit_limit_gtc"]
    assert oid == "s1" and sent["side"] == "SELL" and cfg["post_only"] is True and cfg["limit_price"] == "90123.46"
