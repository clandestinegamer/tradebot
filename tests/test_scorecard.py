"""The Overview scoreboard (app/scorecard.py): win rate always comes with break-even and profit after fees."""
import pytest
from fastapi.testclient import TestClient

from app.scorecard import round_trips, scorecard
from app.server import build_app
from app.storage import Store
from tests.test_round3 import engine_at_setup

RATE = 1000.0  # ₩1,000 = $1 keeps the arithmetic readable


def trade(store, side, pnl=None, fee=10.0, key="coinbase:BTC-USD", qty=1.0):
    # a ₩10,000 ($10) buy, sold at the price that gives exactly this pnl after both fees
    value = 10_000.0 + (0 if pnl is None else pnl + 2 * fee)
    store.add_trade(ts="2026-12-08T00:00:00+00:00", key=key, symbol=key.split(":")[-1], market="coinbase", side=side,
                    qty=qty, price=value / RATE, value_krw=value, fee_krw=fee, pnl_krw=pnl, reason="t", mode="paper")


def test_high_win_rate_that_loses_money_is_shown_below_break_even(tmp_path):
    st = Store(str(tmp_path / "s.db"))
    # 9 small wins of ₩100 and one ₩2,000 loss: a 90% win rate that loses ₩1,100.
    for _ in range(9):
        trade(st, "BUY"); trade(st, "SELL", pnl=100.0)
    trade(st, "BUY"); trade(st, "SELL", pnl=-2000.0)
    d = scorecard(st, 100_000, 100_000, RATE, "all")
    assert d["win_rate"] == pytest.approx(90.0)
    assert d["breakeven_win_rate"] == pytest.approx(2000 / 2100 * 100)   # needs ~95% to make money
    assert d["win_rate"] < d["breakeven_win_rate"]
    assert d["net_usd"] == pytest.approx(-1.1) and d["per_trade_usd"] == pytest.approx(-0.11)
    assert d["fees_usd"] == pytest.approx(0.2)                                # 10 round trips × ₩20
    assert d["goal_win_rate"] == 90.0 and len(d["recent"]) == 10


def test_fees_that_turn_a_win_into_a_loss_are_counted(tmp_path):
    st = Store(str(tmp_path / "s.db"))
    trade(st, "BUY", fee=12.0); trade(st, "SELL", pnl=-5.0, fee=12.0)       # +₩19 before fees, -₩5 after
    trade(st, "BUY", fee=12.0); trade(st, "SELL", pnl=50.0, fee=12.0)
    d = scorecard(st, 100_000, 100_000, RATE, "all")
    assert d["win_rate"] == 50.0 and d["win_rate_before_fees"] == 100.0 and d["fee_flipped"] == 1
    assert round_trips(st.all_trades())[0]["gross_krw"] == pytest.approx(19.0)


def test_long_term_holdings_are_left_out(tmp_path):
    st = Store(str(tmp_path / "s.db"))
    trade(st, "BUY", key="dca:coinbase:BTC-USD"); trade(st, "SELL", pnl=500.0, key="dca:coinbase:BTC-USD")
    d = scorecard(st, 100_000, 100_000, RATE, "all")
    assert d["closed"] == 0 and d["win_rate"] is None and d["breakeven_win_rate"] is None


def test_scorecard_endpoint(tmp_path):
    eng, _ = engine_at_setup()
    eng.tick()
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        tok = c.post("/api/login", json={"token": eng.cfg.secrets.dashboard_token, "code": "", "device": "t"}).json()["session"]
        d = c.get("/api/scorecard?range=30d", headers={"Authorization": "Bearer " + tok}).json()
    assert d["range"] == "30d" and d["equity_usd"] > 0 and "breakeven_win_rate" in d
    assert any(m["side"] == "BUY" for m in d["marks"])
