"""Claude's API cost next to the paper account's profit (app/ai_budget.py)."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.ai_budget import AIBudget, cost_usd, price_of
from app.ask import ask
from app.config import AICfg
from app.server import build_app
from app.storage import Store
from tests.test_round3 import engine_at_setup


def reply(text, model="claude-sonnet-5-5", tin=10_000, tout=500, searches=0):
    usage = SimpleNamespace(input_tokens=tin, output_tokens=tout, cache_creation_input_tokens=0,
                            cache_read_input_tokens=0, server_tool_use=SimpleNamespace(web_search_requests=searches))
    return SimpleNamespace(model=model, usage=usage, content=[SimpleNamespace(text=text)])


class PricedClaude:
    def __init__(self, text='{"decision": "approve", "confidence": 0.9, "reason": "fine"}', **kw):
        self.messages, self.text, self.kw, self.calls = self, text, kw, 0

    def create(self, **kw):
        self.calls += 1
        return reply(self.text, **self.kw)


def test_cost_of_one_reply():
    usd, t = cost_usd("claude-sonnet-5-5", reply("x", tin=1_000_000, tout=100_000, searches=3).usage)
    assert usd == pytest.approx(2.0 + 1.0 + 0.03) and t["web_searches"] == 3
    assert price_of("claude-sonnet-9-new") == (3.0, 15.0)        # unknown model: dearest Sonnet price


def with_budget(eng, **cfg):
    for k, v in cfg.items():
        setattr(eng.cfg.ai, k, v)
    eng.ai.budget = AIBudget(eng.store, eng.cfg.ai)
    sent = []
    eng.ai.budget.notify = sent.append
    return sent


def test_buy_reviews_and_questions_are_counted_and_warn():
    eng, _ = engine_at_setup()
    sent = with_budget(eng, budget_usd=0.05)
    eng.ai.client = PricedClaude()                     # 10k in + 500 out on Sonnet 5.5 = $0.025
    eng.tick()
    assert eng.store.position("upbit:KRW-TEST") is not None
    assert eng.ai.budget.spent_usd() == pytest.approx(0.025)
    assert any("50%" in m for m in sent)
    eng.ai.client = PricedClaude(text="All good.")
    ask(eng, "How am I doing?")
    by = eng.store.ai_usage_by_purpose()
    assert by["buy review"]["calls"] == 1 and by["question"]["calls"] == 1
    assert any("whole $0.05 budget" in m for m in sent)


def test_stop_at_budget_skips_claude():
    eng, _ = engine_at_setup()
    with_budget(eng, budget_usd=0.01, spent_before_usd=0.02, stop_at_budget=True)
    fc = eng.ai.client = PricedClaude()
    eng.tick()
    assert fc.calls == 0 and eng.store.position("upbit:KRW-TEST") is None      # fail_open is off: buy skipped
    with pytest.raises(ValueError, match="used up"):
        ask(eng, "hi")


def test_dashboard_shows_budget_and_takes_topups(tmp_path):
    eng, _ = engine_at_setup()
    eng.store = Store(str(tmp_path / "bot.db"))
    eng.ex.store = eng.store
    with_budget(eng, budget_usd=20, spent_before_usd=1.5)
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        h = {"Authorization": "Bearer " + c.post("/api/login", json={"token": "secret"}).json()["session"]}
        b = c.get("/api/status", headers=h).json()["ai_budget"]
        assert b["added_usd"] == 20 and b["spent_usd"] == 1.5 and b["left_usd"] == 18.5
        assert b["net_usd"] == pytest.approx(b["pnl_usd"] - 1.5, abs=0.01)
        assert c.post("/api/ai-budget/topup", headers=h, json={"usd": 10}).status_code == 200
        assert c.post("/api/ai-budget/topup", headers=h, json={"usd": -5}).status_code == 400
        b = c.get("/api/status", headers=h).json()["ai_budget"]
        assert b["added_usd"] == 30 and [t["usd"] for t in b["topups"]] == [20, 10]
        # starting the paper account over keeps the Claude bill
        c.post("/api/paper/reset", headers=h, json={"confirm": "RESET"})
        assert c.get("/api/status", headers=h).json()["ai_budget"]["added_usd"] == 30
