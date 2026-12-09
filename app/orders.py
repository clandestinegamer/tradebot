"""Durable market-order submission and exactly-once local fill application."""
from dataclasses import asdict
import json
import math
from uuid import uuid4

from .models import Fill


class OrderLedger:
    def __init__(self, engine):
        self.engine = engine

    @property
    def mode(self):
        return self.engine.ex.mode

    def pending(self):
        return self.engine.store.unresolved_orders(self.mode)

    def submit(self, symbol, side, qty, price, fx, **context):
        engine = self.engine
        store = engine.store
        order_id = str(uuid4())
        intent = dict(context, key=context.get("key", symbol.key), qty=qty, price=price, fx=fx)
        if self.mode == "live" and side == "buy" and (self.pending() or engine._unknown_makers()):
            return Fill(False, message="entry blocked while an exchange order needs recovery")
        if side == "buy" and context["kind"] not in ("entry", "manual_add"):
            blocked = engine.account_entry_block()
            if blocked:
                return Fill(False, message=blocked)
        if not store.start_order(order_id, self.mode, symbol.market, symbol.symbol, side, intent):
            return Fill(False, message="an earlier order for this pair still needs recovery")
        execute = getattr(engine.ex, side)
        try:
            if self.mode == "live":
                fill = execute(symbol, qty, price, fx, client_id=order_id)
                if fill.terminal:
                    store.finish_order(order_id, asdict(fill))
            else:
                with store.atomic():
                    fill = execute(symbol, qty, price, fx)
                    store.finish_order(order_id, asdict(fill))
        except Exception:
            if self.mode != "live":
                store.finish_order(order_id, asdict(Fill(False, message="paper transaction rolled back")))
                self.apply(order_id, intent)
                raise
            self.warn(order_id, symbol.symbol)
            return Fill(False, message=f"exchange outcome unknown ({order_id})", terminal=False)
        if fill.terminal:
            self.apply(order_id, intent)
        else:
            self.warn(order_id, symbol.symbol)
        return fill

    def apply(self, order_id, intent):
        def apply_fill(result):
            fill = Fill(**result)
            if fill.ok:
                if not (math.isfinite(fill.qty) and fill.qty > 0 and math.isfinite(fill.price)
                        and fill.price > 0 and math.isfinite(fill.fee_krw)):
                    raise ValueError("exchange reported an invalid fill")
                self.engine.apply_order_fill(intent, fill)

        self.engine.store.apply_order(order_id, apply_fill)

    def warn(self, order_id, symbol):
        self.engine.notify(f"Order recovery required for {symbol} ({order_id}). Check the exchange.",
                           key=f"order-recovery:{order_id}")

    def recover(self):
        for order in self.pending():
            intent = json.loads(order["intent"])
            order_id = order["id"]
            try:
                if order["status"] == "submitted":
                    # The paper cash change and result commit together. A bare intent had no effect.
                    if self.mode == "paper":
                        fill = Fill(False, message="paper submission interrupted")
                    else:
                        fill = self.engine.ex.recover_market_order(
                            order["market"], order["symbol"], order_id, order["created_at"], intent["fx"])
                    if fill is None or not fill.terminal:
                        self.warn(order_id, order["symbol"])
                        continue
                    self.engine.store.finish_order(order_id, asdict(fill))
                self.apply(order_id, intent)
            except Exception as exc:
                self.engine.store.event(f"Order recovery failed for {order_id}: {type(exc).__name__}: {exc}", "error")
                self.warn(order_id, order["symbol"])
