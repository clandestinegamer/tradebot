"""Order execution: PaperExecutor (simulated) and LiveExecutor (real Upbit / Binance / Coinbase / KIS / E*TRADE orders)."""
from __future__ import annotations

import time

from .brokers.binance import BinanceClient
from .brokers.coinbase import CoinbaseClient
from .brokers.etrade import ETradeClient, ETradeLoginNeeded
from .brokers.kis import KISClient
from .brokers.upbit import UpbitClient
from .config import Config, SymbolCfg, is_crypto
from .models import Fill
from .storage import Store

SLIPPAGE = 0.0005  # paper fills assume 0.05% worse than the quoted price


class PaperExecutor:
    """Simulated account in KRW. Uses live (or demo) prices; never touches a broker."""

    mode = "paper"

    def __init__(self, cfg: Config, store: Store):
        self.cfg, self.store = cfg, store
        if store.get("paper_cash") is None:
            store.set("paper_cash", cfg.starting_cash_krw)
            store.set("start_equity", cfg.starting_cash_krw)

    def cash_krw(self, market: str | None = None) -> float:
        return float(self.store.get("paper_cash", 0.0))

    def total_cash_krw(self) -> float:
        return self.cash_krw()

    def buy(self, s: SymbolCfg, qty: float, price: float, fx: float) -> Fill:
        px = price * (1 + SLIPPAGE)
        value = qty * px * fx
        fee = value * self.cfg.fee_rate(s.market)
        cash = self.cash_krw()
        if value + fee > cash:
            return Fill(False, message="not enough paper cash")
        self.store.set("paper_cash", cash - value - fee)
        return Fill(True, qty, px, fee, order_id="paper")

    # ── maker-first buys: a post-only limit order that rests until the price trades through it ──
    def maker_supported(self, s: SymbolCfg) -> bool:
        return is_crypto(s.market) and self.cfg.maker_fee_rate(s.market) is not None

    def place_maker_buy(self, s: SymbolCfg, qty: float, limit: float, fx: float) -> str:
        if qty * limit * fx * (1 + (self.cfg.maker_fee_rate(s.market) or 0)) > self.cash_krw():
            raise RuntimeError("not enough paper cash")
        return f"paper-limit-{int(time.time())}"

    def poll_maker_buy(self, s: SymbolCfg, order: dict, price: float, fx: float) -> tuple[str, Fill | None]:
        """Simulated fill: only when a live price trades BELOW the limit (touching it isn't enough, because
        on a real exchange other orders at the same price are ahead in the queue). Fills at the limit, no
        slippage, maker fee. Returns ("open" | "filled" | "dead", fill)."""
        limit = float(order["limit"])
        if not price < limit:
            return "open", None
        value = order["qty"] * limit * fx
        fee = value * (self.cfg.maker_fee_rate(s.market) or self.cfg.fee_rate(s.market))
        cash = self.cash_krw()
        if value + fee > cash:
            return "dead", None
        self.store.set("paper_cash", cash - value - fee)
        return "filled", Fill(True, order["qty"], limit, fee, order_id=order["order_id"])

    def cancel_maker_buy(self, s: SymbolCfg, order: dict, fx: float) -> Fill | None:
        return None   # nothing rests anywhere in paper mode, and partial fills aren't simulated

    # ── maker exits: a post-only limit sell that rests until the price trades through it ──
    def place_maker_sell(self, s: SymbolCfg, qty: float, limit: float, fx: float) -> str:
        return f"paper-limit-sell-{int(time.time())}"

    def poll_maker_sell(self, s: SymbolCfg, order: dict, price: float, fx: float) -> tuple[str, Fill | None]:
        """Simulated fill: only when a live price trades ABOVE the limit. Fills at the limit, no slippage,
        maker fee. Returns ("open" | "filled" | "dead", fill)."""
        limit = float(order["limit"])
        if not price > limit:
            return "open", None
        value = order["qty"] * limit * fx
        fee = value * (self.cfg.maker_fee_rate(s.market) or self.cfg.fee_rate(s.market))
        self.store.set("paper_cash", self.cash_krw() + value - fee)
        return "filled", Fill(True, order["qty"], limit, fee, order_id=order["order_id"])

    def cancel_maker_sell(self, s: SymbolCfg, order: dict, fx: float) -> Fill | None:
        return None

    def sell(self, s: SymbolCfg, qty: float, price: float, fx: float) -> Fill:
        px = price * (1 - SLIPPAGE)
        value = qty * px * fx
        fee = value * self.cfg.fee_rate(s.market)
        self.store.set("paper_cash", self.cash_krw() + value - fee)
        return Fill(True, qty, px, fee, order_id="paper")


class LiveExecutor:
    """Places real orders. Fills are confirmed from the broker before the bot records them."""

    mode = "live"

    def __init__(self, cfg: Config, upbit: UpbitClient | None, kis: KISClient | None,
                 binance: BinanceClient | None = None, fx=None, coinbase: CoinbaseClient | None = None,
                 etrade: ETradeClient | None = None):
        self.cfg, self.upbit, self.kis, self.binance = cfg, upbit, kis, binance
        self.coinbase, self.etrade = coinbase, etrade
        self._fx = fx or (lambda: cfg.usd_krw)   # USD→KRW, for USD / USDT balances

    def _binance_ready(self) -> bool:
        return bool(self.binance and self.binance.api_key)

    def _coinbase_ready(self) -> bool:
        return bool(self.coinbase and self.coinbase.api_key)

    def _etrade_ready(self) -> bool:
        return bool(self.etrade and self.etrade.connected)

    def cash_krw(self, market: str | None = None) -> float:
        if market == "upbit":
            return self.upbit.krw_available() if self.upbit else 0.0
        if market == "binance":
            return self.binance.free("USDT") * self._fx() if self._binance_ready() else 0.0
        if market == "coinbase":
            return self.coinbase.free("USD") * self._fx() if self._coinbase_ready() else 0.0
        if market == "etrade":
            return self.etrade.cash() * self._fx() if self._etrade_ready() else 0.0
        if market in ("kis_kr", "kis_us"):
            # kis_us assumes 통합증거금 (integrated margin) so KRW can fund USD buys
            return self.kis.kr_balance()[1] if self.kis else 0.0
        return self.total_cash_krw()

    def total_cash_krw(self) -> float:
        total = 0.0
        if self.upbit and self.upbit.access_key:
            total += self.upbit.krw_available()
        if self._binance_ready():
            total += self.binance.free("USDT") * self._fx()
        if self._coinbase_ready():
            total += self.coinbase.free("USD") * self._fx()
        if self._etrade_ready():
            total += self.etrade.cash() * self._fx()
        if self.kis and self.kis.app_key:
            total += self.kis.kr_balance()[1]
        return total

    # ── helpers ──
    def _kis_qty(self, s: SymbolCfg) -> tuple[float, float]:
        if s.market == "kis_kr":
            return self.kis.kr_balance()[0].get(s.symbol, (0.0, 0.0))
        return self.kis.us_holdings(s.exchange).get(s.symbol, (0.0, 0.0))

    def _us_chase(self, s: SymbolCfg, side: str, qty: int, price: float, before: float) -> tuple[float, str]:
        """Place a US limit order; if it hasn't filled, re-price it step by step, then cancel what's left.
        Returns (filled quantity, order number)."""
        ex = self.cfg.execution
        sign = 1 if side == "buy" else -1
        limit = round(price * (1 + sign * 0.005), 2)
        o = self.kis.us_order(side, s.symbol, s.exchange, qty, limit)
        oid = (o.get("output") or {}).get("ODNO", "")
        filled, _ = self._kis_wait(s, before, side)
        for attempt in range(ex.us_retries):
            if filled >= qty or not oid:
                break
            limit = round(limit * (1 + sign * ex.us_step_pct / 100), 2)
            try:
                self.kis.us_modify(oid, s.symbol, s.exchange, int(qty - filled), limit)
            except Exception as err:  # e.g. it filled in the meantime
                self.last_note = f"re-price failed: {err}"
                break
            more, _ = self._kis_wait(s, before, side)
            filled = max(filled, more)
        if filled < qty and oid:
            try:
                self.kis.us_cancel(oid, s.symbol, s.exchange, int(qty - filled))
            except Exception as err:
                self.last_note = f"cancel failed — CHECK THE KIS APP: {err}"
            filled = max(filled, self._kis_qty(s)[0] - before if side == "buy" else before - self._kis_qty(s)[0])
        return max(0.0, filled), oid

    last_note = ""
    etrade_wait_seconds = 20.0   # how long an E*TRADE limit order gets to fill before the rest is cancelled

    def _kis_wait(self, s: SymbolCfg, before: float, side: str, timeout: float = 20) -> tuple[float, float]:
        deadline = time.time() + timeout
        qty, avg = before, 0.0
        while time.time() < deadline:
            time.sleep(2)
            qty, avg = self._kis_qty(s)
            if (side == "buy" and qty > before) or (side == "sell" and qty < before):
                break
        return abs(qty - before), avg

    def _binance_fill(self, f: dict, fx: float, fee_rate: float) -> Fill:
        terminal = f["state"] in ("FILLED", "CANCELED", "REJECTED", "EXPIRED", "EXPIRED_IN_MATCH")
        if f["qty"] <= 0:
            return Fill(False, order_id=f["order_id"], message=f"order {f['state']} with no fill", terminal=terminal)
        fee_usdt = f["fee_usdt"]
        if f["fee_other"]:   # fee paid in BNB etc.: value it at the configured rate
            fee_usdt += f["quote"] * fee_rate
        return Fill(True, f["qty"], f["avg_price"], fee_usdt * fx, f["order_id"], terminal=terminal)

    def _coinbase_fill(self, f: dict, fx: float) -> Fill:
        return Fill(f["qty"] > 0, f["qty"], f["avg_price"], f["fee_usd"] * fx, f["order_id"],
                    f"Coinbase order state: {f['state']}", terminal=f["state"] in ("FILLED", "CANCELLED", "EXPIRED", "FAILED"))

    # ── maker-first buys (Coinbase only) ──
    def maker_supported(self, s: SymbolCfg) -> bool:
        return s.market == "coinbase" and self._coinbase_ready() and self.cfg.maker_fee_rate(s.market) is not None

    def place_maker_buy(self, s: SymbolCfg, qty: float, limit: float, fx: float, client_id: str = "") -> str:
        return self.coinbase.buy_limit_post_only(s.symbol, qty, limit, **({"client_id": client_id} if client_id else {}))

    def poll_maker_buy(self, s: SymbolCfg, order: dict, price: float, fx: float) -> tuple[str, Fill | None]:
        f = self.coinbase.order_status(order["order_id"])
        if f["state"] == "FILLED":
            return "filled", self._coinbase_fill(f, fx)
        if f["state"] in ("CANCELLED", "EXPIRED", "FAILED"):
            fill = self._coinbase_fill(f, fx)      # cancelled after a partial fill: keep what was bought
            return "dead", fill if fill.ok else None
        return "open", None

    def cancel_maker_buy(self, s: SymbolCfg, order: dict, fx: float) -> Fill | None:
        state, fill = self.poll_maker_buy(s, order, 0, fx)
        if state != "open":
            return fill
        self.coinbase.cancel(order["order_id"])
        state, fill = self.poll_maker_buy(s, order, 0, fx)
        if state == "open":
            raise RuntimeError("Coinbase cancellation is awaiting confirmation")
        return fill

    # ── maker exits (Coinbase only) ──
    def place_maker_sell(self, s: SymbolCfg, qty: float, limit: float, fx: float, client_id: str = "") -> str:
        return self.coinbase.sell_limit_post_only(s.symbol, qty, limit, **({"client_id": client_id} if client_id else {}))

    def poll_maker_sell(self, s: SymbolCfg, order: dict, price: float, fx: float) -> tuple[str, Fill | None]:
        return self.poll_maker_buy(s, order, price, fx)     # same order-status call for either side

    def cancel_maker_sell(self, s: SymbolCfg, order: dict, fx: float) -> Fill | None:
        return self.cancel_maker_buy(s, order, fx)

    def _etrade_held(self, symbol: str) -> float:
        return self.etrade.holdings().get(symbol, (0.0, 0.0))[0]

    def _etrade_order(self, s: SymbolCfg, side: str, qty: int, price: float, fx: float) -> Fill:
        """Marketable day-limit order (0.5% through the price); whatever hasn't filled in ~20 s is cancelled.
        Fills are confirmed from the E*TRADE portfolio, like KIS."""
        if not self._etrade_ready():
            return Fill(False, message="E*TRADE login needed today (Settings → E*TRADE)")
        before = self._etrade_held(s.symbol)
        if side == "sell":
            qty = min(int(qty), int(before))
            if qty <= 0:
                return Fill(False, message="E*TRADE shows no shares to sell")
        sign = 1 if side == "buy" else -1
        limit = round(price * (1 + sign * 0.005), 2)
        try:
            oid = self.etrade.limit_order(side, s.symbol, int(qty), limit)
        except ETradeLoginNeeded as e:
            return Fill(False, message=str(e))
        deadline, now = time.time() + self.etrade_wait_seconds, before
        while time.time() < deadline:
            time.sleep(2)
            now = self._etrade_held(s.symbol)
            if abs(now - before) >= qty:
                break
        filled = abs(now - before)
        if filled < qty:
            try:
                self.etrade.cancel(oid)
            except Exception as err:      # e.g. it filled in the meantime
                self.last_note = f"cancel failed — CHECK THE E*TRADE APP: {err}"
            time.sleep(1)
            filled = abs(self._etrade_held(s.symbol) - before)
        if filled <= 0:
            return Fill(False, order_id=oid, message="order didn't fill and was cancelled" +
                        (f" ({self.last_note})" if self.last_note else ""))
        return Fill(True, filled, price, filled * price * fx * self.cfg.fee_rate(s.market), oid)

    # ── orders ──
    @staticmethod
    def _upbit_fill(f: dict, order_id: str) -> Fill:
        return Fill(f["qty"] > 0, f["qty"], f["avg_price"], f["fee"], order_id,
                    f"Upbit order state: {f['state']}", terminal=f["state"] in ("done", "cancel"))

    def recover_market_order(self, market: str, symbol: str, client_id: str, created_at: str, fx: float) -> Fill | None:
        if market == "upbit":
            f = self.upbit.order_by_identifier(client_id)
            return self._upbit_fill(f, f["order_id"])
        if market == "binance":
            f = self.binance.order_by_client_id(symbol, client_id)
            return self._binance_fill(f, fx, self.cfg.fee_rate(market))
        if market == "coinbase":
            f = self.coinbase.find_order(symbol, client_id, created_at)
            return self._coinbase_fill(f, fx) if f else None
        return None

    def find_maker_order(self, symbol: str, order: dict) -> str | None:
        f = self.coinbase.find_order(symbol, order["client_id"], order["created_at"])
        return f["order_id"] if f else None

    def buy(self, s: SymbolCfg, qty: float, price: float, fx: float, client_id: str = "") -> Fill:
        fee_rate = self.cfg.fee_rate(s.market)
        if s.market == "binance":
            return self._binance_fill(self.binance.buy_market_quote(s.symbol, qty * price, **({"client_id": client_id} if client_id else {})), fx, fee_rate)
        if s.market == "coinbase":
            return self._coinbase_fill(self.coinbase.buy_market_quote(s.symbol, qty * price, **({"client_id": client_id} if client_id else {})), fx)
        if s.market == "etrade":
            self.last_note = ""
            return self._etrade_order(s, "buy", int(qty), price, fx)
        if s.market == "upbit":
            o = self.upbit.buy_market_krw(s.symbol, qty * price, **({"identifier": client_id} if client_id else {}))
            f = self.upbit.wait_fill(o["uuid"])
            return self._upbit_fill(f, o["uuid"])

        before, _ = self._kis_qty(s)
        self.last_note = ""
        if s.market == "kis_kr":
            o = self.kis.kr_order("buy", s.symbol, int(qty), self.cfg.execution.kr_order_type)
            oid = (o.get("output") or {}).get("ODNO", "")
            filled, avg = self._kis_wait(s, before, "buy")
        else:  # marketable limit, re-priced if it doesn't fill, remainder cancelled
            filled, oid = self._us_chase(s, "buy", int(qty), price, before)
            avg = 0.0
        if filled <= 0:
            return Fill(False, order_id=oid, message="order didn't fill and was cancelled" +
                        (f" ({self.last_note})" if self.last_note else ""))
        px = price if s.market == "kis_us" else (avg or price)
        return Fill(True, filled, px, filled * px * fx * fee_rate, oid)

    def sell(self, s: SymbolCfg, qty: float, price: float, fx: float, client_id: str = "") -> Fill:
        fee_rate = self.cfg.fee_rate(s.market)
        if s.market == "binance":
            held = self.binance.balances().get(self.binance.symbol_info(s.symbol)["base"], 0.0)
            qty = min(qty, held)   # never try to sell more than the wallet holds
            if qty <= 0:
                return Fill(False, message="Binance shows none of this coin to sell")
            return self._binance_fill(self.binance.sell_market(s.symbol, qty, **({"client_id": client_id} if client_id else {})), fx, fee_rate)
        if s.market == "coinbase":
            held = self.coinbase.balances().get(self.coinbase.symbol_info(s.symbol)["base"], 0.0)
            qty = min(qty, held)
            if qty <= 0:
                return Fill(False, message="Coinbase shows none of this coin to sell")
            return self._coinbase_fill(self.coinbase.sell_market(s.symbol, qty, **({"client_id": client_id} if client_id else {})), fx)
        if s.market == "etrade":
            self.last_note = ""
            return self._etrade_order(s, "sell", int(qty), price, fx)
        if s.market == "upbit":
            o = self.upbit.sell_market(s.symbol, qty, **({"identifier": client_id} if client_id else {}))
            f = self.upbit.wait_fill(o["uuid"])
            return self._upbit_fill(f, o["uuid"])

        before, _ = self._kis_qty(s)
        qty = min(int(qty), int(before))
        if qty <= 0:
            return Fill(False, message="broker shows no shares to sell")
        self.last_note = ""
        if s.market == "kis_kr":
            o = self.kis.kr_order("sell", s.symbol, qty, self.cfg.execution.kr_order_type)
            oid = (o.get("output") or {}).get("ODNO", "")
            filled, _ = self._kis_wait(s, before, "sell")
        else:
            filled, oid = self._us_chase(s, "sell", qty, price, before)
        if filled <= 0:
            return Fill(False, order_id=oid, message="sell didn't fill and was cancelled — the bot will retry next check" +
                        (f" ({self.last_note})" if self.last_note else ""))
        return Fill(True, filled, price, filled * price * fx * fee_rate, oid)
