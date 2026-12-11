"""Quick trade (Trade tab): one-tap paper buys and sells through the engine's own order ledger."""
import time

import pytest

from app import quicktrade as qt
from app.models import Signal
from tests.test_maker import make


def setup(price=100.0):
    eng, sym, data = make()
    data.px = price
    return eng, sym, data


def test_market_buy_opens_a_manual_position_with_a_stop():
    eng, sym, _ = setup()
    cash0 = eng.ex.cash_krw()
    r = qt.buy(eng, sym.key, 2_500_000)
    assert r["ok"]
    pos = eng.store.position(sym.key)
    assert pos and pos.qty > 0 and eng.is_manual(sym.key)
    assert abs(pos.stop - (pos.avg_price - 5.0)) < 1e-6 and pos.target == 0   # 5% of the $100 quote
    assert 0 <= cash0 - eng.ex.cash_krw() <= 2_500_000 + 1e-6
    t = eng.store.trades()[0]
    assert t["reason"].startswith("Quick trade") and t["mode"] == "paper"


def test_buy_all_cash_fits_fees_and_take_profit_is_set():
    eng, sym, _ = setup()
    qt.buy(eng, sym.key, eng.ex.cash_krw(), stop_pct=3, take_pct=10)
    pos = eng.store.position(sym.key)
    assert pos and eng.ex.cash_krw() >= 0
    assert abs(pos.target - (pos.avg_price + 10.0)) < 1e-6 and abs(pos.stop - (pos.avg_price - 3.0)) < 1e-6


def test_buy_more_adds_to_the_position():
    eng, sym, _ = setup()
    qt.buy(eng, sym.key, 1_000_000)
    q1 = eng.store.position(sym.key).qty
    qt.buy(eng, sym.key, 1_000_000)
    assert eng.store.position(sym.key).qty > q1 * 1.9
    assert (eng.store.get(f"pos_extra:{sym.key}") or {}).get("adds") == 0


def test_strategy_sell_signal_leaves_a_quick_trade_position_alone_but_the_stop_still_sells():
    eng, sym, data = setup()
    qt.buy(eng, sym.key, 1_000_000)
    eng.strategies[sym.key].evaluate = lambda *a, **k: Signal("SELL", "trend faded")
    eng._process(sym)
    assert eng.store.position(sym.key) is not None
    data.px = 90.0                                   # below the 5% stop
    eng.store.set(f"last_bar:{sym.key}", None)
    eng._process(sym)
    assert eng.store.position(sym.key) is None
    assert "stop" in eng.store.trades()[0]["reason"]


def test_sell_half_then_the_rest():
    eng, sym, _ = setup()
    qt.buy(eng, sym.key, 2_000_000)
    q = eng.store.position(sym.key).qty
    qt.sell(eng, sym.key, 50)
    assert abs(eng.store.position(sym.key).qty - q / 2) < 1e-6
    qt.sell(eng, sym.key, 100)
    assert eng.store.position(sym.key) is None
    sells = [t for t in eng.store.trades() if t["side"] == "SELL"]
    assert len(sells) == 2 and all(t["pnl_krw"] is not None for t in sells)


def test_limit_buy_rests_then_fills_below_the_limit():
    eng, sym, _ = setup()
    with pytest.raises(qt.QuickTradeError):
        qt.buy(eng, sym.key, 1_000_000, "limit", 101.0)    # above the price: use market
    qt.buy(eng, sym.key, 1_000_000, "limit", 98.0)
    o = eng.pending_order(sym.key)
    assert o["manual"] and o["expires"] - time.time() > 23 * 3600
    assert eng._check_maker(sym, 99.0, 1.0) is True
    eng._check_maker(sym, 97.5, 1.0)
    pos = eng.store.position(sym.key)
    assert pos and pos.avg_price == 98.0 and eng.is_manual(sym.key)
    assert abs(pos.stop - 98.0 * 0.95) < 1e-6


def test_pause_keeps_a_quick_limit_buy_but_cancel_and_kill_remove_it():
    eng, sym, data = setup()
    qt.buy(eng, sym.key, 1_000_000, "limit", 98.0)
    eng.set_paused(True)
    eng._process(sym)
    assert eng.pending_order(sym.key)
    qt.cancel(eng, sym.key, "buy")
    assert eng.pending_order(sym.key) is None
    qt.buy(eng, sym.key, 1_000_000, "limit", 98.0)
    eng.kill()
    assert eng.pending_order(sym.key) is None
    with pytest.raises(qt.QuickTradeError):
        qt.buy(eng, sym.key, 1_000_000)                     # killed until Resume


def test_limit_sell_fills_above_or_expires_without_a_market_sell():
    eng, sym, data = setup()
    qt.buy(eng, sym.key, 1_000_000)
    qt.sell(eng, sym.key, 100, "limit", 105.0)
    o = eng.pending_sell(sym.key)
    assert o["manual"]
    o["expires"] = time.time() - 1
    eng.store.set(f"maker_sell:{sym.key}", o)
    eng._check_maker_sell(sym, eng.store.position(sym.key), 101.0, 1.0)
    assert eng.pending_sell(sym.key) is None and eng.store.position(sym.key) is not None
    qt.sell(eng, sym.key, 100, "limit", 105.0)
    eng._check_maker_sell(sym, eng.store.position(sym.key), 106.0, 1.0)
    assert eng.store.position(sym.key) is None
    assert eng.store.trades()[0]["price"] == 105.0


def test_refused_in_live_mode_and_for_bad_input():
    eng, sym, _ = setup()
    with pytest.raises(qt.QuickTradeError):
        qt.buy(eng, sym.key, 100)                           # under the minimum order
    with pytest.raises(qt.QuickTradeError):
        qt.buy(eng, sym.key, 1e12)                          # more than the cash
    with pytest.raises(qt.QuickTradeError):
        qt.sell(eng, sym.key, 50)                           # nothing held
    eng.ex.mode = "live"
    with pytest.raises(qt.QuickTradeError, match="paper"):
        qt.buy(eng, sym.key, 1_000_000)


def test_board_lists_coin_position_orders_and_fills():
    eng, sym, _ = setup()
    qt.buy(eng, sym.key, 1_000_000)
    qt.sell(eng, sym.key, 100, "limit", 110.0)
    b = qt.board(eng, sym.key)
    assert b["enabled"] and b["key"] == sym.key and b["price"] == 100.0
    assert b["position"]["manual"] and b["orders"][0]["side"] == "sell"
    assert b["fills"] and b["fills"][0]["side"] == "BUY"
    assert b["fees"]["taker_pct"] > b["fees"]["maker_pct"] > 0


def test_trade_tab_lists_strategy_trades_and_says_why_when_there_are_none():
    eng, sym, _ = setup()
    b = qt.board(eng, sym.key)
    assert b["fills"] == [] and "hasn't seen a buy setup" in b["quiet"][0]["why"]
    eng.store.add_signal(sym.key, "BUY", "breakout", "blocked by market regime: BTC under its 50-day average", {})
    assert "50-day filter" in qt.board(eng, sym.key)["quiet"][0]["why"]
    eng.store.add_signal(sym.key, "BUY", "breakout", "blocked by market conditions: FOMC rate decision (2026-12-09 US)", {})
    assert "news-day filter" in qt.board(eng, sym.key)["quiet"][0]["why"]
    eng.store.add_signal(sym.key, "BUY", "uptrend, but price is below its 200-candle average", "filtered", {})
    why = qt.board(eng, sym.key)["quiet"][0]["why"]
    assert "own entry rule said no: uptrend, but price is below its 200-candle average" in why
    from tests.test_maker import buy_signal
    eng.cfg.execution.maker_orders = False
    buy_signal(eng, sym, 100.0)                        # a strategy buy, not a Trade-tab tap
    b = qt.board(eng, sym.key)
    assert b["fills"] and b["fills"][0]["who"] == "strategy" and b["fills"][0]["side"] == "BUY" and b["quiet"] == []


def test_quick_trade_up_3pct_locks_break_even_after_fees_then_sells_there_not_at_the_5pct_stop():
    eng, sym, data = setup()
    qt.buy(eng, sym.key, 1_000_000)
    pos = eng.store.position(sym.key)
    fee = eng.cfg.fee_rate(sym.market)
    data.px = pos.avg_price * 1.02                   # up 2%: not enough to lock in yet
    eng.fast_check(sym.key, data.px)
    assert abs(eng.store.position(sym.key).stop - pos.avg_price * 0.95) < 0.2
    data.px = pos.avg_price * 1.031                  # up 3.1%: stop jumps to break-even after both fees
    eng.fast_check(sym.key, data.px)
    be = pos.avg_price * (1 + fee) / (1 - fee) * 1.002
    assert abs(eng.store.position(sym.key).stop - be) < 1e-6
    assert any("break-even" in str(e) for e in eng.store.events(50))
    data.px = pos.avg_price * 0.97                   # drops back: sold at the lock, not ridden down to -5%
    eng.fast_check(sym.key, data.px)
    assert eng.store.position(sym.key) is None
    assert "trailing stop" in eng.store.trades()[0]["reason"]


def test_lock_in_off_keeps_the_old_behaviour():
    eng, sym, data = setup()
    eng.cfg.risk.lock_profit_pct = 0
    qt.buy(eng, sym.key, 1_000_000)
    pos = eng.store.position(sym.key)
    eng.fast_check(sym.key, pos.avg_price * 1.04)
    assert abs(eng.store.position(sym.key).stop - pos.stop) < 1e-9


def test_lock_in_never_arms_from_an_old_high_and_sells_at_a_loss():
    # Dec 10: a practice BTC buy had peaked at +3.1% before the lock-in was deployed. On the first check
    # after the update, the stored high armed the lock and the stop jumped above the price: sold at -2.8%.
    eng, sym, data = setup()
    qt.buy(eng, sym.key, 1_000_000)
    pos = eng.store.position(sym.key)
    pos.highest = pos.avg_price * 1.031
    eng.store.save_position(pos)
    eng.fast_check(sym.key, pos.avg_price * 0.972)
    p = eng.store.position(sym.key)
    assert p is not None and p.stop < pos.avg_price
