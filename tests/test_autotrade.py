"""The dashboard's Auto trade on/off switch (POST /api/autotrade; Engine.set_paused / auto_trade)."""
from fastapi.testclient import TestClient

from app import quicktrade as qt
from app.server import build_app
from app.storage import Store
from tests.test_maker import make
from tests.test_round3 import engine_at_setup


def test_switch_persists_and_shows_in_status(tmp_path):
    eng, _ = engine_at_setup()
    eng.store = Store(str(tmp_path / "bot.db"))
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        h = {"Authorization": "Bearer " + c.post("/api/login", json={"token": "secret"}).json()["session"]}
        assert c.get("/api/status", headers=h).json()["auto_trade"]["on"]
        r = c.post("/api/autotrade", json={"on": False}, headers=h).json()
        assert r["on"] is False and r["why"] == "you turned it off" and r["since"]
        st = c.get("/api/status", headers=h).json()
        assert st["paused"] and not st["auto_trade"]["on"]
    # a restart reads the same database: still off
    assert Store(str(tmp_path / "bot.db")).get("paused") is True
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        h = {"Authorization": "Bearer " + c.post("/api/login", json={"token": "secret"}).json()["session"]}
        assert not c.get("/api/status", headers=h).json()["auto_trade"]["on"]
        assert c.post("/api/autotrade", json={"on": True}, headers=h).json()["on"]
        assert not eng.paused


def test_off_skips_bot_buys_but_manual_trades_and_stops_still_work():
    eng, sym, data = make()
    data.px = 100.0
    eng.set_paused(True)
    assert eng.account_entry_block() == "bot paused"
    assert qt.buy(eng, sym.key, 1_000_000)["ok"]                 # your own Trade-tab buy still works
    pos = eng.store.position(sym.key)
    assert pos and pos.stop > 0
    data.px = pos.stop * 0.99                                    # the stop still sells it while off
    eng._process(sym)
    assert eng.store.position(sym.key) is None


def test_kill_switch_turns_auto_trade_off_and_on_clears_it():
    eng, sym, data = make()
    data.px = 100.0
    eng.kill()
    at = eng.auto_trade()
    assert not at["on"] and at["killed"] and "kill switch" in at["why"]
    eng.store.set("killed", False)
    eng.set_paused(False)
    assert eng.auto_trade()["on"]
