"""Trade coach: notebook of every buy's setup, walk-forward study, and the paper autopilot on the Trade tab."""
import time

import numpy as np
import pandas as pd

from app import coach
from app import quicktrade as qt
from tests.test_maker import make


def candles(closes, spread=0.002):
    c = np.asarray(closes, float)
    idx = pd.date_range("2026-01-01", periods=len(c), freq="h")
    o = np.concatenate([c[:1], c[:-1]])                  # each candle opens at the last close
    return pd.DataFrame({"open": o, "high": c * (1 + spread), "low": c * (1 - spread), "close": c,
                         "volume": 1.0}, index=idx)


def test_simulate_take_profit_stop_and_time_exit_after_fees():
    up = candles([100] + [100 + i for i in range(1, 30)])
    (i, p), = coach.simulate(up, np.array([True] + [False] * 29), fee=0.01)
    assert i == 0 and abs(p - ((110 * 0.99) / (100 * 1.01) - 1) * 100) < 1e-9   # +10% target, both fees
    down = candles([100, 99, 97, 94, 90, 88])
    (_, p2), = coach.simulate(down, np.array([True] + [False] * 5), fee=0.0)
    assert -5.01 < p2 < -4.99                                                    # 5% stop
    flat = candles([100] * 200)
    (_, p3), = coach.simulate(flat, np.array([True] + [False] * 199), fee=0.0, max_hold=10)
    assert p3 == 0.0
    gap = candles([100, 99, 90, 91])
    gap.loc[gap.index[2], "open"] = 91.0                   # opens 9% lower: filled at the open, not the stop
    (_, p4), = coach.simulate(gap, np.array([True, False, False, False]), fee=0.0)
    assert abs(p4 - -9.0) < 1e-9


def test_one_trade_at_a_time_and_open_trade_at_end_not_counted():
    flat = candles([100] * 50)
    assert coach.simulate(flat, np.ones(50, bool), fee=0.0, max_hold=100) == []
    tr = coach.simulate(flat, np.ones(50, bool), fee=0.0, max_hold=10)
    assert [i for i, _ in tr] == [0, 11, 22, 33]


def test_break_even_win_rate_with_fees():
    assert coach.break_even_win_rate(0.0) == 33.3
    assert 49 < coach.break_even_win_rate(0.012) < 50


def test_study_learns_nothing_on_noise_after_fees_and_reports_why():
    rng = np.random.default_rng(1)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 3000)))
    res = coach.study_frames({"X-USD": candles(c, 0.004)}, 0.012)
    assert res["learned"] == []
    any_row = next(r for r in res["setups"] if r["id"] == "any:swing")
    assert any_row["learn"]["n"] > 30 and any_row["learn"]["avg_pct"] < 0
    assert all(r["why"] for r in res["setups"])
    assert res["split"] and res["break_even_win_rate"] > 49
    assert res["styles"]["flip"]["break_even_win_rate"] > 85        # small target, wide stop: needs a huge win rate
    assert res["best_win_rate"]["style"] == "flip"


def test_study_learns_a_setup_that_pays_in_both_halves():
    c = 100 * np.exp(np.arange(4000) * 0.002)           # steady climb: uptrend buys hit the 10% target
    res = coach.study_frames({"X-USD": candles(c)}, 0.0)
    assert "up:swing" in res["learned"] and "up:flip" in res["learned"]
    row = next(r for r in res["setups"] if r["id"] == "up:swing")
    assert row["learn"]["n"] >= coach.MIN_LEARN and row["check"]["n"] >= coach.MIN_CHECK


def test_notebook_saves_setup_and_profit_after_fees_for_your_trade(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["down", "oversold"],
                                                         "setups": ["down", "down_oversold"], "rsi": 25, "chg24": -6})
    qt.buy(eng, sym.key, 1_000_000)
    assert eng.store.get(f"coach:open:{sym.key}")["who"] == "you"
    data.px = 105.0
    qt.sell(eng, sym.key, 50)
    assert eng.store.get(coach.LOG) in (None, [])            # still open: half sold
    qt.sell(eng, sym.key, 100)
    log = eng.store.get(coach.LOG)
    assert len(log) == 1 and log[0]["who"] == "you" and log[0]["setups"] == ["down", "down_oversold"]
    assert 0 < log[0]["pnl_pct"] < 5                          # +5% move minus 2 × 1.2% fees
    rec = coach.records(eng)
    assert rec["by_who"]["you"]["n"] == 1 and rec["by_setup"]["down_oversold"]["you"]["wins"] == 1
    assert qt.board(eng, sym.key)["fills"][0]["who"] == "you"


def test_losing_real_trades_veto_a_setup():
    eng, _, _ = make()
    eng.store.set(coach.LOG, [{"setups": ["high"], "pnl_usd": -0.1, "who": "you"}] * coach.VETO_N)
    assert coach.vetoed(eng, "high") and not coach.vetoed(eng, "low")


def _learned(eng, sid, style="swing"):
    s = {"n": 40, "wins": 25, "win_rate": 62.5, "avg_pct": 1.0, "total_pct": 40.0}
    eng.store.set(coach.KEY, {"epoch": time.time(), "learned": [f"{sid}:{style}"], "setups": [
        {"id": f"{sid}:{style}", "setup": sid, "style": style, "passes": True, "check": s, "all": s, "learn": s}]})


def test_autopilot_off_by_default_and_waits_without_a_learned_setup(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    coach.set_auto(eng, sym.key, True, 25)
    _learned(eng, "up_high")
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["down"], "setups": ["down"],
                                                         "price": 100.0})
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    assert eng.store.get(f"coach:last:{sym.key}")["did"] == "waited"


def test_autopilot_buys_through_the_trade_tab_with_stop_and_target(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    coach.set_auto(eng, sym.key, True, 25)
    _learned(eng, "up_high")
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["up", "high"],
                                                         "setups": ["up", "high", "up_high"], "price": 100.0})
    cash0 = eng.ex.cash_krw()
    coach.autopilot(eng)
    pos = eng.store.position(sym.key)
    assert pos and eng.is_manual(sym.key)                    # the strategy leaves it alone
    assert abs(pos.avg_price - pos.stop - 5.0) < 1e-6 and abs(pos.target - pos.avg_price - 10.0) < 1e-6  # of $100
    assert 0.24 * cash0 < cash0 - eng.ex.cash_krw() <= 0.25 * cash0 + 1
    t = eng.store.trades()[0]
    assert t["reason"].startswith("Quick trade (bot)")
    b = qt.board(eng, sym.key)
    assert b["fills"][0]["who"] == "coach" and b["position"]["who"] == "coach"
    coach.autopilot(eng)                                     # same hour: no second look
    assert eng.store.position(sym.key).qty == pos.qty


def test_autopilot_time_exit_after_seven_days(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    coach.set_auto(eng, sym.key, True, 25)
    _learned(eng, "up")
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.autopilot(eng)
    o = eng.store.get(f"coach:open:{sym.key}")
    o["opened"] -= coach.MAX_HOLD_H * 3600 + 1
    eng.store.set(f"coach:open:{sym.key}", o)
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    assert eng.store.get(coach.LOG)[-1]["who"] == "coach"


def test_autopilot_paper_only_and_respects_pause(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    coach.set_auto(eng, sym.key, True, 25)
    _learned(eng, "up")
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["up"], "setups": ["up"]})
    eng.set_paused(True)
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    eng.set_paused(False)
    eng.ex.mode = "live"
    eng.store.set(f"coach:bar:{sym.key}", None)
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    import pytest
    with pytest.raises(ValueError):
        coach.set_auto(eng, sym.key, True, 25)


def test_coach_view_and_api(monkeypatch):
    eng, sym, _ = make()
    monkeypatch.setattr(coach, "start", lambda e: False)
    _learned(eng, "up")
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["up"], "setups": ["up"]})
    v = coach.view(eng, sym.key)
    assert v["coin"]["tone"] == "go" and v["coin"]["auto"]["on"] is False
    assert v["coin"]["matches"][0]["style"] == "swing" and "Swing" in v["coin"]["verdict"]


def test_autopilot_uses_the_learned_style_stop_and_target(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    coach.set_auto(eng, sym.key, True, 10)
    _learned(eng, "drop", "flip")
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["drop"], "setups": ["drop"]})
    coach.autopilot(eng)
    pos = eng.store.position(sym.key)
    assert abs(pos.avg_price - pos.stop - 15.0) < 1e-6 and abs(pos.target - pos.avg_price - 3.0) < 1e-6
    assert eng.store.get(f"coach:open:{sym.key}")["style"] == "flip"
