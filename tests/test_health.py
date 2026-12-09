"""The "Is everything OK?" card on the overview (health_summary in app/server.py)."""
import json

from fastapi.testclient import TestClient

from app.server import build_app
from app.storage import Store
from tests.test_round3 import engine_at_setup


def status(c, h):
    return c.get("/api/status", headers=h).json()["health"]


def test_health_lists_what_needs_attention(tmp_path):
    eng, _ = engine_at_setup()
    eng.store = Store(str(tmp_path / "bot.db"))
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        h = {"Authorization": "Bearer " + c.post("/api/login", json={"token": "secret"}).json()["session"]}
        st = status(c, h)
        assert st["overall"] in ("ok", "act", "bad") and {"buys_today", "sells_today", "open_positions"} <= set(st)
        assert all(i["level"] in ("bad", "act", "info") for i in st["items"])

        c.post("/api/pause", headers=h)                    # you turned Auto trade off: a note, not an alarm
        st = status(c, h)
        off = [i for i in st["items"] if i["text"].startswith("Auto trade is off")]
        assert off and off[0]["level"] == "info" and st["paused"]
        eng.set_paused(True, "auto-paused: equity is 9.0% below its peak (limit 8%)")
        off = [i for i in status(c, h)["items"] if i["text"].startswith("Auto trade is off")]
        assert off and off[0]["level"] == "act" and off[0]["go"] == "autoCard" and "below its peak" in off[0]["text"]
        c.post("/api/resume", headers=h)
        assert not any(i["text"].startswith("Auto trade is off") for i in status(c, h)["items"])

        (tmp_path / "deploy-status.json").write_text(json.dumps({"waiting": [{"sha": "a" * 40}, {"sha": "b" * 40}]}))
        upd = [i for i in status(c, h)["items"] if i["go"] == "updCard"]
        assert upd and upd[0]["text"] == "2 update(s) waiting for your approval" and upd[0]["level"] == "act"

        eng.store.set("backup_last", {"ts": "2026-01-01T03:00+09:00"})
        assert any(i["go"] == "backupCard" and i["level"] == "act" for i in status(c, h)["items"])

        eng.last_error = "Binance timeout"
        st = status(c, h)
        assert st["overall"] == "bad" and any("Binance timeout" in i["text"] for i in st["items"])
