"""Practice mode's default: buy only slow-trend breakouts, sell with the patient plan, obey the account limits.
Plus dollar results that don't move with the USD/KRW rate."""
import time

import numpy as np
import pandas as pd
import pytest

from app import coach
from app import quicktrade as qt
from app.config import SymbolCfg
from app.scorecard import round_trips
from app.strategies import Confluence
from app.usdpnl import usd_results
from tests.test_maker import make

SHOWING = {"ready": True, "tags": ["high", "breakout"], "setups": ["high", "breakout"]}


def practice(monkeypatch, seen=SHOWING, study=None, **kw):
    eng, sym, data = make()
    data.px = 100.0
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: dict(seen))
    eng.store.set(coach.KEY, {"epoch": time.time(), "learned": [], "setups": study or []})
    coach.set_auto(eng, sym.key, True, 25, practice=True, **kw)
    return eng, sym, data


def test_study_from_before_the_patient_plan_is_redone_at_once(monkeypatch):
    eng, _, _ = practice(monkeypatch)
    started = []
    monkeypatch.setattr(coach, "start", lambda e: started.append(1))
    eng.store.set(coach.KEY, {"epoch": time.time(), "styles": {"flip": {}, "swing": {}, "runner": {}}})
    coach.study(eng)
    eng.store.set(coach.KEY, {"epoch": time.time(), "styles": dict(coach.STYLES)})
    coach.study(eng)
    assert started == [1]


def test_breakout_tag_is_the_slow_trend_strategys_own_buy_rule():
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.008, 2500)))
    df = pd.DataFrame({"open": c, "high": c * 1.002, "low": c * 0.998, "close": c,
                       "volume": rng.uniform(1, 5, len(c))}, index=pd.date_range("2026-01-01", periods=len(c), freq="h"))
    st = Confluence()
    p = st.prepare(df)
    want = [st.decide(p, i, None, float(c[i])).action == "BUY" for i in range(len(df))]
    got = coach.trend_breakout(df).tolist()
    assert got == want and 0 < sum(got) < len(df) / 4


def test_best_buys_only_on_a_breakout_with_the_patient_plan(monkeypatch):
    eng, sym, _ = practice(monkeypatch, {"ready": True, "tags": ["up", "drop"], "setups": ["up", "drop"]})
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    assert "waiting for Slow-trend breakout" in eng.store.get(f"coach:last:{sym.key}")["why"]
    eng, sym, _ = practice(monkeypatch)          # an empty study (no breakout in six months) doesn't block it
    coach.autopilot(eng)
    pos = eng.store.position(sym.key)
    assert pos.stop == pytest.approx(pos.avg_price - 20) and pos.target == pytest.approx(pos.avg_price + 20)
    assert "practice · Slow-trend breakout [Patient]" in eng.store.trades()[0]["reason"]
    # sized so a full stop, both fees included, stays inside risk_per_trade_pct (1% × 0.75 for Coinbase)
    risk = eng.cfg.risk.risk_per_trade_pct * eng.cfg.risk.market_risk_mult["coinbase"]
    fee = eng.cfg.fee_rate("coinbase")
    assert pos.qty * pos.avg_price * (0.20 + 2 * fee) == pytest.approx(10_000_000 * risk / 100, rel=0.02)


def test_patient_trade_locks_in_at_six_percent_not_three(monkeypatch):
    eng, sym, _ = practice(monkeypatch)
    coach.autopilot(eng)
    pos = eng.store.position(sym.key)
    eng._trail(sym, pos, pos.avg_price * 1.05)
    assert pos.stop == pytest.approx(pos.avg_price - 20)
    eng._trail(sym, pos, pos.avg_price * 1.061)
    assert pos.stop > pos.avg_price
    eng.cfg.risk.lock_profit_pct = 0             # switched off in Settings: off for every plan
    assert coach.lock_pct(eng, sym.key) == 0


def test_quick_trades_keep_the_three_percent_lock_in(monkeypatch):
    eng, sym, _ = practice(monkeypatch)
    qt.buy(eng, sym.key, 10_000)
    pos = eng.store.position(sym.key)
    eng._trail(sym, pos, pos.avg_price * 1.031)
    assert pos.stop > pos.avg_price


def test_coach_buys_obey_the_account_limits(monkeypatch):
    eng, sym, _ = practice(monkeypatch)
    eth = SymbolCfg("ETH-USD", "coinbase", "60m", "trend_rsi")
    eng.cfg.symbols.append(eth)
    eng.cfg.correlation.groups = [[sym.key, eth.key]]
    qt.buy(eng, eth.key, 10_000)                   # you hold ETH: BTC and ETH count as one bet
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    assert "correlation" in eng.store.get(f"coach:last:{sym.key}")["why"]

    eng, sym, _ = practice(monkeypatch)
    monkeypatch.setattr(eng, "day_stats", lambda eq: (0, -3.5))
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    assert "daily loss limit" in eng.store.get(f"coach:last:{sym.key}")["why"]


def test_armed_timed_entry_is_dropped_when_a_limit_is_hit(monkeypatch):
    eng, sym, _ = practice(monkeypatch, timed=True)
    coach.autopilot(eng)
    assert eng.store.get(f"coach:armed:{sym.key}")["style"] == "patient@t"
    monkeypatch.setattr(eng, "day_stats", lambda eq: (99, 0.0))
    coach.fast_tick(eng)
    assert eng.store.get(f"coach:armed:{sym.key}") is None and eng.pending_order(sym.key) is None


def test_dollar_result_ignores_the_exchange_rate(monkeypatch):
    # Joshua's Dec 22-23 ETH practice trade: a hair of profit in dollars, shown as -$0.03 when the won moved 0.8%
    eng, sym, data = practice(monkeypatch)
    rate = {"now": 1450.0}
    monkeypatch.setattr(data, "fx", lambda s: rate["now"])
    data.px = 1482.34 / 1.0005
    qt.buy(eng, sym.key, 4.25)
    rate["now"] = 1450.0 / 1.008
    data.px = 1519.81 / 0.9995
    qt.sell(eng, sym.key, 100)
    buy, sell = eng.store.all_trades()
    want = sell["qty"] * (1519.81 * 0.988 - 1482.34 * 1.012)
    assert want > 0 > sell["pnl_krw"]            # the won books still carry the currency loss
    assert qt.board(eng, sym.key)["fills"][0]["pnl_usd"] == pytest.approx(want)
    assert round_trips(eng.store.all_trades(), 1400.0)[0]["net_krw"] == pytest.approx(want * 1400)
    rec = eng.store.get(coach.LOG)[-1]
    assert rec["pnl_usd"] == pytest.approx(want, abs=1e-4)
    # a notebook written before this fix is corrected the first time it is read
    eng.store.set(coach.LOG, [dict(rec, pnl_usd=-0.03, pnl_pct=-0.7)])
    eng.store.set("coach:log_usd", None)
    assert coach.records(eng)["recent"][0]["pnl_usd"] == pytest.approx(want, abs=1e-4)


def test_dollar_results_for_partial_sells_and_missing_buys():
    t = lambda i, side, qty, px, fx: {"id": i, "key": "k", "market": "coinbase", "side": side, "qty": qty, "price": px,
                                      "value_krw": qty * px * fx, "fee_krw": qty * px * fx * 0.01, "mode": "paper"}
    r = usd_results([t(1, "BUY", 1, 100, 1400), t(2, "BUY", 1, 120, 1500), t(3, "SELL", 0.5, 130, 1450),
                     t(4, "SELL", 1.5, 90, 1300), t(5, "SELL", 1, 100, 1400)])
    assert r[3]["net"] == pytest.approx(65 * 0.99 - 55 * 1.01)
    assert r[4]["net"] == pytest.approx(135 * 0.99 - 165 * 1.01)
    assert 5 not in r                            # its buy isn't in the history: the caller keeps the won figure
