
import pytest

from app.config import load_config
from app.engine import Engine
from app.execution import LiveExecutor, PaperExecutor
from app.models import Fill
from app.storage import Store
from tests.test_bot import make_engine, v_shape
from tests.test_maker import make
from tests.test_maker_exits import open_position


def setup_order(tmp_path):
    original, _ = make_engine(v_shape())
    path = str(tmp_path / "orders.db")
    store = Store(path)
    engine = Engine(original.cfg, store, original.data, PaperExecutor(original.cfg, store), original.ai)
    symbol = engine.cfg.symbols[0]
    context = dict(kind="entry", bar_id="test", reason="regression", atr=3, snapshot={},
                   stop_dist=5, target_dist=10, ai_decision="skipped", ai_reason="test")
    return engine, symbol, context, path


def test_accepted_market_order_with_lost_response_recovers_without_resubmission(tmp_path):
    engine, symbol, context, path = setup_order(tmp_path)

    class SimulatedUpbit:
        access_key = "test"

        def __init__(self):
            self.orders = {}

        def buy_market_krw(self, symbol, amount, identifier):
            assert engine.store.unresolved_orders("live")[0]["id"] == identifier
            self.orders[identifier] = dict(state="done", qty=2, avg_price=100, fee=4, order_id="exchange-order")
            raise TimeoutError("response lost after acceptance")

        def order_by_identifier(self, identifier):
            return self.orders[identifier]

    broker = SimulatedUpbit()
    executor = LiveExecutor(engine.cfg, broker, None)
    engine.ex = executor
    assert not engine.orders.submit(symbol, "buy", 2, 100, 1, **context).ok
    assert not engine.orders.submit(symbol, "buy", 2, 100, 1, **context).ok
    assert len(broker.orders) == 1
    engine.store.conn.close()
    recovered = Engine(engine.cfg, Store(path), engine.data, executor, engine.ai)
    recovered.orders.recover()
    recovered.orders.recover()
    assert recovered.store.position(symbol.key).qty == 2
    assert [trade["order_id"] for trade in recovered.store.trades()] == ["exchange-order"]
    assert not recovered.orders.pending()


def test_confirmed_fill_is_applied_once_after_restart_and_local_write_failure(tmp_path, monkeypatch):
    engine, symbol, context, path = setup_order(tmp_path)
    cash = engine.ex.cash_krw()

    def fail(**values):
        raise RuntimeError("could not write trade")

    with monkeypatch.context() as patch:
        patch.setattr(engine.store, "add_trade", fail)
        with pytest.raises(RuntimeError):
            engine.orders.submit(symbol, "buy", 2, 100, 1, **context)
    assert engine.orders.pending()[0]["status"] == "confirmed"
    assert engine.store.position(symbol.key) is None
    engine.store.conn.close()
    store = Store(path)
    recovered = Engine(engine.cfg, store, engine.data, PaperExecutor(engine.cfg, store), engine.ai)
    recovered.orders.recover()
    recovered.orders.recover()
    trade, = store.trades()
    assert recovered.store.position(symbol.key).qty == 2
    assert recovered.ex.cash_krw() == pytest.approx(cash - trade["value_krw"] - trade["fee_krw"])


def test_pending_maker_cancel_racing_partial_fill_sells_only_remainder(monkeypatch):
    engine, symbol, _ = make()
    position = open_position(engine, symbol)
    engine._place_maker_sell(symbol, position, 110, 1, "strategy exit")
    order = engine.pending_sell(symbol.key)
    sold = []
    half_qty = position.qty / 2

    def unconfirmed(*args):
        raise TimeoutError("cancel not yet confirmed")

    def market(s, qty, price, fx):
        sold.append(qty)
        return Fill(True, qty, price, order_id="market-remainder")

    monkeypatch.setattr(engine.ex, "cancel_maker_sell", unconfirmed)
    monkeypatch.setattr(engine.ex, "sell", market)
    assert not engine._sell(symbol, position, 100, 1, "stop")
    assert engine.pending_sell(symbol.key) == order and not sold
    monkeypatch.setattr(engine.ex, "cancel_maker_sell",
                        lambda *args: Fill(True, half_qty, 110, order_id=order["order_id"]))
    assert engine._sell(symbol, position, 100, 1, "stop")
    assert sold == [half_qty]
    assert engine.store.position(symbol.key) is None
    assert engine.pending_sell(symbol.key) is None


def test_kill_cancels_resting_maker_buy_and_reports_remaining_positions(monkeypatch):
    from app.models import Signal

    engine, symbol, _ = make()
    engine._try_buy(symbol, Signal("BUY", "regression", 100, 2), 100, 1, "bar", engine.data.df)
    assert engine.pending_order(symbol.key)
    engine.kill()
    assert engine.paused and engine.pending_order(symbol.key) is None
    engine.set_paused(False)
    engine.store.set("killed", False)
    position = open_position(engine, symbol)
    monkeypatch.setattr(engine.ex, "sell", lambda *args: Fill(True, position.qty / 2, 100))
    assert any("remains" in result for result in engine.kill())
    assert engine.store.position(symbol.key).qty == position.qty / 2


def test_open_exchange_order_remains_unresolved_and_paper_config_stays_on(tmp_path):
    engine, symbol, context, _ = setup_order(tmp_path)
    assert not load_config("config.toml").is_live
    intent = dict(context, key=symbol.key, price=100, fx=1)
    engine.store.start_order("interrupted", "live", symbol.market, symbol.symbol, "buy", intent)
    engine.ex = LiveExecutor(engine.cfg, None, None)
    engine.ex.recover_market_order = lambda *args: Fill(True, 1, 100, terminal=False)
    engine.orders.recover()
    order, = engine.orders.pending()
    assert order["status"] == "submitted"
    assert engine.store.position(symbol.key) is None


def test_maker_buy_is_recovered_by_client_id_after_submission_timeout(monkeypatch):
    from app.models import Signal

    engine, symbol, _ = make()
    engine.ex.mode = "live"
    submission_ids = []

    def place(s, qty, limit, fx, client_id):
        assert engine.pending_order(s.key)["client_id"] == client_id
        submission_ids.append(client_id)
        raise TimeoutError("maker accepted, response lost")

    monkeypatch.setattr(engine.ex, "place_maker_buy", place)
    monkeypatch.setattr(engine.ex, "find_maker_order", lambda symbol, order: "maker-exchange-id", raising=False)
    monkeypatch.setattr(engine.ex, "poll_maker_buy",
                        lambda s, order, price, fx: ("filled", Fill(True, order["qty"], order["limit"],
                                                                    order_id=order["order_id"])))
    engine._try_buy(symbol, Signal("BUY", "regression", 100, 2), 100, 1, "bar", engine.data.df)
    assert engine.pending_order(symbol.key)["order_id"] is None
    engine._try_buy(symbol, Signal("BUY", "regression", 100, 2), 100, 1, "bar", engine.data.df)
    assert len(submission_ids) == 1
    engine._check_maker(symbol, 99, 1)
    assert engine.store.position(symbol.key)
    trade, = engine.store.trades()
    assert trade["order_id"] == "maker-exchange-id"


def test_add_and_partial_exit_use_krw_basis_and_fees_from_both_buys():
    engine, symbol, _ = make()
    position = open_position(engine, symbol)
    first_basis, first_fee = engine.entry_basis(position, 1)
    engine._record_add(symbol, position, Fill(True, position.qty, 150, 12), 150, 2, "add",
                       engine.store.get(f"pos_extra:{symbol.key}"))
    basis = first_basis + position.qty / 2 * 150 * 2
    expected_pnl = position.qty / 2 * 200 * 3 - basis / 2 - (first_fee + 12) / 2 - 7
    engine._record_sell(symbol, position, Fill(True, position.qty / 2, 200, 7), 200, 3, "partial")
    assert engine.store.trades()[0]["pnl_krw"] == pytest.approx(expected_pnl)
