"""Full control: while Auto trade is ON (paper), the bot makes every buy and manages every sell."""
import time

import numpy as np

from app import coach
from app import quicktrade as qt
from app.config import load_config
from app.engine import lock_stop
from app.models import Signal
from app.variants import variant_config
from tests.test_coach import _bad_study, candles
from tests.test_maker import make


def full(maker_orders=False):
    eng, sym, data = make(maker_orders=maker_orders)
    eng.cfg.autopilot.full_control = True
    data.px = 100.0
    return eng, sym, data


def test_config_turns_full_control_on_with_practice_buys_and_a_profit_trail():
    cfg = load_config("config.toml")
    assert cfg.autopilot.full_control is True and cfg.autopilot.entries == "practice"
    assert cfg.risk.lock_profit_pct == 3.0 and cfg.risk.trail_pct == 2.0
    assert variant_config(cfg, {"name": "x"}).autopilot.full_control is False   # side-by-side accounts: rules only


def test_full_control_needs_auto_trade_on_and_paper():
    eng, _, _ = full()
    assert eng.full_control and eng.auto_trade()["full_control"]
    eng.set_paused(True)
    assert not eng.full_control
    eng.set_paused(False)
    eng.ex.mode = "live"
    assert not eng.full_control
    eng.ex.mode = "paper"
    eng.cfg.autopilot.full_control = False
    assert not eng.full_control


def test_coach_trades_every_coin_without_the_per_coin_switch(monkeypatch):
    eng, sym, data = full()
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    assert not (eng.store.get(coach.AUTO) or {}).get(sym.key)        # never switched on for this coin
    ac = coach.auto_cfg(eng, sym.key)
    assert ac["on"] and ac["practice"] and ac["full"] and ac["preset"] == 25
    coach.autopilot(eng)
    pos = eng.store.position(sym.key)
    assert pos and "practice · Uptrend" in eng.store.trades()[0]["reason"]


def test_proven_only_waits_when_nothing_paid_after_fees(monkeypatch):
    eng, sym, _ = full()
    eng.store.set("autopilot_entries", "proven")
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    assert "none has paid after fees" in eng.store.get(f"coach:last:{sym.key}")["why"]


def test_auto_trade_off_stops_full_control_buys(monkeypatch):
    eng, sym, _ = full()
    eng.set_paused(True)
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None


def test_bot_sells_your_trade_tab_buy_on_a_trend_reversal():
    eng, sym, data = full()
    qt.buy(eng, sym.key, 1_000_000)
    eng.strategies[sym.key].evaluate = lambda *a, **k: Signal("SELL", "trend reversed")
    eng._process(sym)
    assert eng.store.position(sym.key) is None
    assert "trend reversed" in eng.store.trades()[0]["reason"]


def test_auto_trade_off_hands_your_trade_back_to_you():
    eng, sym, data = full()
    eng.set_paused(True)
    qt.buy(eng, sym.key, 1_000_000)
    eng.strategies[sym.key].evaluate = lambda *a, **k: Signal("SELL", "trend reversed")
    eng._process(sym)
    assert eng.store.position(sym.key) is not None


def test_coach_trade_keeps_its_own_exit_plan(monkeypatch):
    eng, sym, data = full()
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.autopilot(eng)
    assert eng.store.position(sym.key)
    eng.strategies[sym.key].evaluate = lambda *a, **k: Signal("SELL", "trend reversed")
    eng._process(sym)
    assert eng.store.position(sym.key) is not None


def test_coach_time_limit_runs_even_after_its_switch_is_off(monkeypatch):
    eng, sym, data = full()
    monkeypatch.setattr(coach, "start", lambda *a, **k: False)
    _bad_study(eng)
    monkeypatch.setattr(coach, "setup_now", lambda e, s, *a: {"ready": True, "tags": ["up"], "setups": ["up"]})
    coach.autopilot(eng)
    o = eng.store.get(f"coach:open:{sym.key}")
    o["opened"] -= coach.MAX_HOLD_H * 3600 + 1
    eng.store.set(f"coach:open:{sym.key}", o)
    eng.set_paused(True)                              # Auto trade off: no full control, per-coin switch never on
    coach.autopilot(eng)
    assert eng.store.position(sym.key) is None
    assert "time exit" in eng.store.trades()[0]["reason"]


def test_profit_trail_follows_the_price_after_the_lock_in():
    eng, sym, data = full()
    qt.buy(eng, sym.key, 1_000_000)
    pos = eng.store.position(sym.key)
    fee = eng.cfg.fee_rate(sym.market)
    eng.fast_check(sym.key, pos.avg_price * 1.031)
    assert abs(eng.store.position(sym.key).stop - lock_stop(pos.avg_price, fee)) < 1e-6   # lock-in first
    eng.fast_check(sym.key, pos.avg_price * 1.10)                                      # then +10%
    assert abs(eng.store.position(sym.key).stop - pos.avg_price * 1.10 * 0.98) < 1e-6    # trails 2% under
    eng.fast_check(sym.key, pos.avg_price * 1.07)                                      # pulls back 2.7%
    assert eng.store.position(sym.key) is None
    assert eng.store.trades()[0]["pnl_krw"] > 0


def test_simulate_replays_the_profit_trail():
    path = candles([100, 104, 110, 112, 106, 100, 95], spread=0.0)
    m = np.array([True] + [False] * 6)
    (_, locked), = coach.simulate(path, m, fee=0.012, take_pct=0, lock_pct=3.0)
    (_, trailed), = coach.simulate(path, m, fee=0.012, take_pct=0, lock_pct=3.0, trail_pct=2.0)
    assert trailed > locked > 0
    assert abs(trailed - ((112 * 0.98 * 0.988) / (100 * 1.012) - 1) * 100) < 1e-9


def test_autotrade_api_sets_entries_without_touching_the_switch():
    from fastapi.testclient import TestClient
    from app.server import build_app
    from tests.test_round3 import engine_at_setup
    eng, _ = engine_at_setup()
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        h = {"Authorization": "Bearer " + c.post("/api/login", json={"token": "secret"}).json()["session"]}
        r = c.post("/api/autotrade", json={"entries": "proven"}, headers=h).json()
        assert r["entries"] == "proven" and r["on"] and eng.autopilot_entries == "proven"
        assert c.post("/api/autotrade", json={"entries": "yolo"}, headers=h).status_code == 400
