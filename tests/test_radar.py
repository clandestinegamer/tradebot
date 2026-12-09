"""Trade radar (app/radar.py): how close each coin is to a buy, and what blocks it."""
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app import radar as R
from app.server import build_app
from app.signals import Decision
from app.strategies import Confluence, Minute
from tests.test_round3 import engine_at_setup


def fresh(eng):
    R.clear_cache()
    return R.radar(eng)


def test_setup_candle_shows_ready_then_holding():
    eng, _ = engine_at_setup()
    eng.data.regime = lambda m: (True, "KRW-BTC above its 50-day average")
    row = fresh(eng)["symbols"][0]
    assert row["status"] == "ready" and row["score"] == 1.0
    assert all(c["ok"] for c in row["checks"]) and row["checks"][-1]["label"] == "Fresh trigger"
    eng.tick()
    row = fresh(eng)["symbols"][0]
    assert row["status"] == "holding" and "Stop at" in row["say"] and row["trigger_gap_pct"] < 0


def test_regime_gate_reports_how_far_the_benchmark_must_climb():
    eng, _ = engine_at_setup()
    eng.data.regime = lambda m: (False, "KRW-BTC below its 50-day average (90.00 vs 100.00)")
    r = fresh(eng)
    row = r["symbols"][0]
    gate = next(g for g in row["gates"] if g["label"] == "Market regime")
    assert not gate["ok"] and gate["gap_pct"] == 11.11 and "needs 100.00" in gate["detail"]
    assert row["status"] == "blocked" and "market regime blocks it" in row["say"]
    assert r["common_block"]["label"] == "Market regime"


def test_condition_filter_and_pause_show_as_gates():
    eng, _ = engine_at_setup()
    eng.data.regime = lambda m: (True, "ok")
    eng.signals.check = lambda m, sym=None: [Decision("funding", "block", "funding 0.09%/8h — longs are crowded")]
    eng.set_paused(True)
    gates = {g["label"]: g for g in fresh(eng)["symbols"][0]["gates"]}
    assert not gates["Auto trade is off"]["ok"] and not gates["Market conditions"]["ok"]
    assert "longs are crowded" in gates["Market conditions"]["detail"]


def candles(closes):
    c = np.asarray(closes, dtype=float)
    idx = pd.date_range("2026-01-01", periods=len(c), freq="h").strftime("%Y-%m-%dT%H:%M:%S")
    return pd.DataFrame({"open": c, "high": c * 1.001, "low": c * 0.999, "close": c, "volume": 100.0}, index=idx)


def test_confluence_checklist_and_breakout_price():
    st = Confluence()
    up = candles(np.linspace(100, 200, st.min_bars + 20))
    checks, level = R._confluence(st, st.prepare(up), 200.0)
    assert len(checks) == 6 and all(c["ok"] for c in checks[:4])        # steady climb: trend votes all up
    flat_top = candles(list(np.linspace(100, 200, st.min_bars)) + [195.0] * 20)
    checks, level = R._confluence(st, st.prepare(flat_top), 195.0)
    assert checks[-1]["label"] == "Breaks its 1-week high" and not checks[-1]["ok"]
    assert level > 195 and R._gap(level, 195.0) > 0


def test_minute_checklist_has_breakout_trigger():
    st = Minute()
    df = candles(np.linspace(100, 110, st.min_bars + 5))
    checks, level = R._minute(st, st.prepare(df), 110.0)
    assert [c["label"] for c in checks][-1] == "Breaks its 24-hour high" and level is not None


def test_radar_endpoint():
    eng, _ = engine_at_setup()
    eng.data.regime = lambda m: (True, "ok")
    R.clear_cache()
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        tok = c.post("/api/login", json={"token": eng.cfg.secrets.dashboard_token, "code": "", "device": "t"}).json()["session"]
        d = c.get("/api/radar", headers={"Authorization": "Bearer " + tok}).json()
    assert d["closest"] == "upbit:KRW-TEST" and d["symbols"][0]["checks"]
