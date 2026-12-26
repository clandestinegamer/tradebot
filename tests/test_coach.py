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


def test_keeps_learning_new_exit_plans_each_round_and_retests_the_best():
    first = coach.next_plans({})
    assert len(first) == coach.ROUND_PLANS and all(p in coach.GRID for p in first)
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 3000)))
    res = coach.study_frames({"X-USD": candles(c, 0.004)}, 0.012, first[:5])
    explored = coach.merge_round({}, res, now=1.0)
    assert set(first[:5]) <= set(explored) and "flip" in explored and "swing" in explored
    second = coach.next_plans(explored)
    assert set(second[:5]) == set(first[:5])                          # best so far re-tested on new candles
    assert not (set(second[5:]) & set(explored))                      # then plans never tried
    board = coach.leaderboard(explored, 0.012)
    assert board["plans_tried"] == len(explored) and board["best_any"]["win"] > 0
    assert board["best_paying"] is None and board["reached"] is False   # noise doesn't pay after fees


def test_wide_stop_tiny_target_gets_a_high_win_rate_but_never_counts_unless_it_pays():
    explored = {"g1.5-40-720": {"ts": 1, "cells": [
        {"setup": "drop", "n": 600, "win": 94.5, "avg": -1.2, "check_win": 93.0, "check_avg": -1.3, "passes": False}]}}
    b = coach.leaderboard(explored, 0.006)
    assert b["best_any"]["win"] == 94.5 and b["best_paying"] is None and not b["reached"]
    assert b["best_any"]["break_even"] > 94.5


def test_compute_round_saves_progress(monkeypatch):
    eng, sym, _ = make()
    rng = np.random.default_rng(5)
    df = candles(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 1500))), 0.004)
    monkeypatch.setattr(eng, "history", lambda s, bars: df)
    r1 = coach.compute(eng)
    r2 = coach.compute(eng)
    assert r1["round"] == 1 and r2["round"] == 2 and "grid" not in r2
    prog = eng.store.get(coach.PROGRESS)
    assert len(prog) == 2 and prog[1]["plans"] > prog[0]["plans"]
    explored = eng.store.get(coach.EXPLORED)
    assert r2["board"]["plans_tried"] == len({p.removesuffix(coach.TIMED) for p in explored})
    assert "swing@t" in explored                       # every plan is also studied with the timed entry


def test_autopilot_can_use_a_learned_grid_plan(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    coach.set_auto(eng, sym.key, True, 10)
    s = {"n": 40, "wins": 25, "win_rate": 62.5, "avg_pct": 1.0, "total_pct": 40.0}
    row = {"id": "up:g8-20-336", "setup": "up", "style": "g8-20-336", "passes": True, "check": s, "all": s, "learn": s}
    eng.store.set(coach.KEY, {"epoch": time.time(), "learned": [row["id"]], "setups": [], "grid_learned": [row]})
    monkeypatch.setattr(coach, "setup_now", lambda e, s: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.autopilot(eng)
    pos = eng.store.position(sym.key)
    assert abs(pos.avg_price - pos.stop - 20.0) < 1e-6 and abs(pos.target - pos.avg_price - 8.0) < 1e-6
    assert eng.store.get(f"coach:open:{sym.key}")["style"] == "g8-20-336"


def test_timed_entry_saves_the_buy_fee_and_can_miss():
    c = [100.0] * 30
    df = candles(c, 0.002)
    df.loc[df.index[1], "low"] = 99.5            # the hour after the signal dips 0.5%: the 0.3% limit fills
    m = np.array([True] + [False] * 29)
    (_, mkt), = coach.simulate(df, m, 0.012, max_hold=5)
    (_, tmd), = coach.simulate(df, m, 0.012, max_hold=5, timed=True, buy_fee=0.006)
    assert tmd > mkt + 0.8                        # 0.3% better price + 0.6% lower buy fee
    df.loc[df.index[1], "low"] = 99.9             # no dip: the timed entry misses the trade
    assert coach.simulate(df, m, 0.012, max_hold=5, timed=True, buy_fee=0.006) == []
    assert coach.break_even_win_rate(0.012, 5, 10, 0.006) < coach.break_even_win_rate(0.012, 5, 10)
    assert coach.break_even_win_rate(0.012, 5, 1) is None        # a 1% target can't beat 2.4% of fees


def _timed_learned(eng, sid="up", style="swing@t"):
    s = {"n": 40, "wins": 25, "win_rate": 62.5, "avg_pct": 1.0, "total_pct": 40.0}
    eng.store.set(coach.KEY, {"epoch": time.time(), "learned": [f"{sid}:{style}"], "setups": [
        {"id": f"{sid}:{style}", "setup": sid, "style": style, "passes": True, "check": s, "all": s, "learn": s}]})


def test_timed_entry_arms_then_buys_on_a_dip_with_a_maker_limit(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    coach.set_auto(eng, sym.key, True, 25, timed=True)
    _timed_learned(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"],
                                                             "price": 100.0})
    coach.autopilot(eng)                                     # hourly: arms, doesn't buy
    assert eng.store.position(sym.key) is None and eng.pending_order(sym.key) is None
    assert eng.store.get(f"coach:armed:{sym.key}")["style"] == "swing@t"
    monkeypatch.setattr(coach, "short_dip", lambda df: (False, "no dip yet"))
    coach.fast_tick(eng)                                     # 45 s later: no dip, no order
    assert eng.pending_order(sym.key) is None
    monkeypatch.setattr(coach, "short_dip", lambda df: (True, "price under its 15-minute average"))
    coach.fast_tick(eng)                                     # dip: post-only limit just under the price
    o = eng.pending_order(sym.key)
    assert o and abs(o["limit"] - 99.9) < 1e-9 and o["manual"] and "(bot)" in o["reason"]
    eng._check_maker(sym, 99.8, 1.0)                         # trades through it: filled at the maker fee
    pos = eng.store.position(sym.key)
    assert pos and pos.avg_price == 99.9
    t = eng.store.trades()[0]
    assert abs(t["fee_krw"] - t["value_krw"] * 0.006) < 1e-6
    assert abs(pos.avg_price - pos.stop - 99.9 * 0.05) < 1e-6 and abs(pos.target - 99.9 * 1.10) < 1e-6
    coach.fast_tick(eng)
    assert eng.store.get(f"coach:armed:{sym.key}") is None
    assert eng.store.get(f"coach:open:{sym.key}")["style"] == "swing@t"


def test_timed_entry_reprices_then_gives_up_after_an_hour(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    coach.set_auto(eng, sym.key, True, 25, timed=True)
    _timed_learned(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    monkeypatch.setattr(coach, "short_dip", lambda df: (True, "dip"))
    coach.autopilot(eng)
    coach.fast_tick(eng)
    o = eng.pending_order(sym.key)
    o["placed"] -= coach.REPRICE_MIN * 60 + 1
    eng.store.set(f"maker:{sym.key}", o)
    data.px = 101.0
    coach.fast_tick(eng)                                     # stale: pulled and placed again under the new price
    assert abs(eng.pending_order(sym.key)["limit"] - 101.0 * 0.999) < 1e-9
    arm = eng.store.get(f"coach:armed:{sym.key}")
    arm["until"] = time.time() - 1
    eng.store.set(f"coach:armed:{sym.key}", arm)
    coach.fast_tick(eng)                                     # the hour is up: cancelled, signal skipped
    assert eng.pending_order(sym.key) is None and eng.store.position(sym.key) is None
    assert eng.store.get(f"coach:last:{sym.key}")["did"] == "missed"


def test_market_mode_ignores_timed_plans_and_45s_loop_is_idle(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    coach.set_auto(eng, sym.key, True, 25)
    _timed_learned(eng)                                      # only the timed version passed
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None and eng.store.get(f"coach:armed:{sym.key}") is None
    called = []
    monkeypatch.setattr(coach, "time_entry", lambda *a: called.append(a))
    coach.fast_tick(eng)
    assert called == []


def _bad_study(eng):
    def cell(sid, style, avg, n=60):
        s = {"n": n, "wins": 20, "win_rate": 33.0, "avg_pct": avg, "total_pct": avg * n}
        return {"id": f"{sid}:{style}", "setup": sid, "style": style, "passes": False, "check": s, "all": s,
                "learn": s}
    eng.store.set(coach.KEY, {"epoch": time.time(), "learned": [], "setups": [
        cell("up", "swing", -1.5), cell("up", "flip", -2.5), cell("down", "swing", -0.9),
        cell("any", "swing", -0.5), cell("high", "runner", -0.2, n=5)]})


def test_practice_mode_trades_a_pinned_setup_and_labels_it(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up", "high"],
                                                             "setups": ["up", "high"]})
    coach.set_auto(eng, sym.key, True, 25)
    coach.autopilot(eng)                                     # strict track: nothing passed, no trade
    assert eng.store.position(sym.key) is None
    coach.set_auto(eng, sym.key, True, 25, practice=True, p_setup="up")
    eng.store.set(f"coach:bar:{sym.key}", None)
    coach.autopilot(eng)
    pos = eng.store.position(sym.key)                        # "up" with the style that did least badly
    assert pos and abs(pos.avg_price - pos.stop - 5.0) < 1e-6
    t = eng.store.trades()[0]
    assert "practice · Uptrend [Swing]" in t["reason"]
    b = qt.board(eng, sym.key)
    assert b["fills"][0]["who"] == "practice" and b["position"]["who"] == "practice"
    data.px = 112.0
    qt.sell(eng, sym.key, 100)
    rec = coach.records(eng)
    assert rec["practice"]["n"] == 1 and rec["practice"]["wins"] == 1 and rec["practice_by_setup"]["up"]["n"] == 1
    assert eng.store.get(coach.KEY)["learned"] == []        # practice never counts as learned


def test_practice_can_pin_a_setup_and_style(monkeypatch):
    eng, sym, data = make()
    data.px = 100.0
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.set_auto(eng, sym.key, True, 10, practice=True, p_setup="up", p_style="flip")
    coach.autopilot(eng)
    assert "Uptrend [Quick flip]" in eng.store.trades()[0]["reason"]
    eng2, sym2, data2 = make()
    data2.px = 100.0
    _bad_study(eng2)
    coach.set_auto(eng2, sym2.key, True, 10, practice=True, p_setup="down")
    coach.autopilot(eng2)                                    # pinned setup isn't showing: waits
    assert eng2.store.position(sym2.key) is None
    assert "practice: waiting for Downtrend" in eng2.store.get(f"coach:last:{sym2.key}")["why"]
    import pytest
    with pytest.raises(ValueError):
        coach.set_auto(eng2, sym2.key, True, 10, p_setup="nope")


def test_practice_options_and_view(monkeypatch):
    eng, sym, _ = make()
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.set_auto(eng, sym.key, False, 25, practice=True)
    v = coach.view(eng, sym.key)
    opts = {o["id"]: o for o in v["coin"]["practice_options"]}
    assert opts["any"]["avg_pct"] == -0.5 and opts["up"]["style"] == "swing" and opts["high"]["avg_pct"] is None
    assert v["coin"]["practice_now"] == []                  # "best" waits for a slow-trend breakout
    coach.set_auto(eng, sym.key, False, 25, practice=True, p_setup="up")
    assert coach.view(eng, sym.key)["coin"]["practice_now"][0]["setup"] == "up"


def test_simulate_lock_in_sells_at_break_even_instead_of_the_stop():
    # up 4% then down 10%: without the lock it's a -5% stop, with it the stop sits at break-even after fees
    path = candles([100, 102, 104, 103, 99, 95, 90], spread=0.0)
    m = np.array([True] + [False] * 6)
    (_, plain), = coach.simulate(path, m, fee=0.012)
    (_, locked), = coach.simulate(path, m, fee=0.012, lock_pct=3.0)
    assert plain < -6
    assert abs(locked - ((100 * 1.012 / 0.988 * 1.002 * 0.988) / (100 * 1.012) - 1) * 100) < 1e-9 and locked > 0
