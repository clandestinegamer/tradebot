"""Preview-before-live: Settings → Updates (Approve / Undo) and the server's status file."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server import build_app
from app.storage import Store
from tests.test_round3 import engine_at_setup

ROOT = Path(__file__).resolve().parents[1]
A, B, C = "a" * 40, "b" * 40, "c" * 40


def client(tmp_path):
    eng, _ = engine_at_setup()
    eng.store = Store(str(tmp_path / "bot.db"))
    c = TestClient(build_app(eng.cfg, eng, run_loop=False))
    h = {"Authorization": "Bearer " + c.post("/api/login", json={"token": "secret"}).json()["session"]}
    return c, h


def write_status(tmp_path, **kw):
    st = {"live": {"sha": A, "subject": "old", "date": "2026-12-06T10:00:00+09:00"},
          "preview": {"sha": C, "subject": "newest", "date": "2026-12-06T11:00:00+09:00"},
          "waiting": [{"sha": C, "subject": "newest"}, {"sha": B, "subject": "middle"}],
          "previous": None, "preview_url": "https://preview.example.com", "message": ""}
    st.update(kw)
    (tmp_path / "deploy-status.json").write_text(json.dumps(st))


def test_approve_writes_request_for_server(tmp_path):
    c, h = client(tmp_path)
    with c:
        assert c.get("/api/deploy").status_code == 401                         # needs login
        assert c.get("/api/deploy", headers=h).json()["pending"] is None       # no status yet: card stays hidden
        write_status(tmp_path)
        assert c.get("/api/deploy", headers=h).json()["waiting"][0]["sha"] == C
        assert c.post("/api/deploy/approve", json={"commit": "f" * 40}, headers=h).status_code == 400  # not tested
        assert c.post("/api/deploy/approve", json={"commit": C}, headers=h).json() == {"ok": True}
        assert json.loads((tmp_path / "deploy-request.json").read_text()) == {"action": "approve", "commit": C}
        assert c.get("/api/deploy", headers=h).json()["pending"]["action"] == "approve"
        assert c.post("/api/deploy/approve", json={"commit": C}, headers=h).status_code == 409  # one at a time


def test_undo_needs_a_previous_version(tmp_path):
    c, h = client(tmp_path)
    with c:
        write_status(tmp_path)
        assert c.post("/api/deploy/undo", headers=h).status_code == 400
        write_status(tmp_path, previous={"sha": B, "subject": "middle", "date": ""})
        assert c.post("/api/deploy/undo", headers=h).json() == {"ok": True}
        assert json.loads((tmp_path / "deploy-request.json").read_text()) == {"action": "undo"}


def test_preview_copy_cannot_deploy(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADEBOT_PREVIEW", "1")
    c, h = client(tmp_path)
    with c:
        write_status(tmp_path)
        assert c.get("/api/build").json()["preview"] is True                   # shows the PREVIEW banner
        assert c.get("/api/deploy", headers=h).status_code == 404
        assert c.post("/api/deploy/approve", json={"commit": C}, headers=h).status_code == 404
        assert not (tmp_path / "deploy-request.json").exists()


def test_status_file_lists_waiting_changes_and_undo_target(tmp_path, monkeypatch):
    def git(*a):
        return subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()
    try:
        git("init", "-q")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git not available")
    git("config", "user.email", "t@example.com"); git("config", "user.name", "t")
    shas = []
    for msg in ("first", "second", "third"):
        git("commit", "-q", "--allow-empty", "-m", msg)
        shas.append(git("rev-parse", "HEAD"))
    git("checkout", "-q", shas[1])                                             # live is on "second"
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "deploy-history.txt").write_text(shas[0] + "\n")      # it was on "first" before
    (tmp_path / ".env").write_text("DOMAIN=bot.example.com\nANTHROPIC_API_KEY=secret\n")
    spec = importlib.util.spec_from_file_location("deploy_status", ROOT / "deploy" / "deploy_status.py")
    ds = importlib.util.module_from_spec(spec); spec.loader.exec_module(ds)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["deploy_status.py", shas[2], "Approved: second"])
    ds.main()
    st = json.loads((tmp_path / "data" / "deploy-status.json").read_text())
    assert st["live"]["subject"] == "second" and st["preview"]["subject"] == "third"
    assert [w["subject"] for w in st["waiting"]] == ["third"]
    assert st["previous"]["subject"] == "first"
    assert st["preview_url"] == "https://preview.bot.example.com"
    assert st["message"] == "Approved: second" and "secret" not in json.dumps(st)
