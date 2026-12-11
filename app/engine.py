"""The trading loop: data → strategy → filters → risk → AI review → order → log/alert."""
from __future__ import annotations

import logging
import threading
import time
import traceback
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .ai_review import AIReviewer, Review
from .config import Config, SymbolCfg, apply_overrides, is_crypto, is_us_stock, is_usd
from .models import Position
from .risk import RiskManager
from .storage import Store, now_iso
from .strategies import get_strategy

log = logging.getLogger("tradebot")
SEOUL = ZoneInfo("Asia/Seoul")
MKT = {"upbit": "Upbit", "binance": "Binance", "coinbase": "Coinbase", "kis_kr": "KRX", "kis_us": "US",
       "etrade": "E*TRADE"}


QUICK = "Quick trade"   # reason prefix for orders placed from the dashboard's Trade tab (app/quicktrade.py)


LOCK_CUSHION = 0.002   # the lock-in stop sits 0.2% above exact break-even, for slippage on the market sell


def lock_stop(entry: float, fee_rate: float) -> float:
    """Sell price that gets back what was paid, both fees included, plus the small cushion."""
    return entry * (1 + fee_rate) / (1 - fee_rate) * (1 + LOCK_CUSHION)


def trailed_stop(pos: Position, price: float, risk, fee_rate: float) -> float:
    """Where the stop should be given the best price seen. Shared by the engine, shadows and the backtester."""
    high = max(pos.highest or pos.avg_price, price)
    stop = pos.stop
    one_r = pos.avg_price - (pos.initial_stop or pos.stop)
    if risk.breakeven_r > 0 and one_r > 0 and high >= pos.avg_price + risk.breakeven_r * one_r:
        stop = max(stop, pos.avg_price * (1 + 2 * fee_rate))  # break-even after round-trip fees
    # Trade-tab, coach and practice buys have no ATR, so neither the trail below nor (with a wide % stop) the
    # +1R rule above ever kicks in. Lock them at break-even after fees once they've been up lock_profit_pct.
    # Armed by the price seen now, not the stored high: a high recorded before the lock was switched on (or
    # turned up) must not set a stop above today's price, which would sell at once at a loss.
    lock = getattr(risk, "lock_profit_pct", 0.0)
    if lock > 0 and pos.entry_atr <= 0 and price >= pos.avg_price * (1 + lock / 100):
        stop = max(stop, lock_stop(pos.avg_price, fee_rate))
        trail = getattr(risk, "trail_pct", 0.0)
        if trail > 0:   # past the lock-in, follow the price up so a bigger gain isn't given back down to break-even
            stop = max(stop, high * (1 - trail / 100))
    if risk.trail_atr > 0 and pos.entry_atr > 0:
        stop = max(stop, high - risk.trail_atr * pos.entry_atr)
    return stop


def is_crypto_weekend(now: datetime | None = None) -> bool:
    """Saturday 00:00 → Monday 09:00 KST: thin trading, sharp gaps."""
    t = (now or datetime.now(SEOUL)).astimezone(SEOUL)
    return t.weekday() in (5, 6) or (t.weekday() == 0 and t.hour < 9)


def day_start_utc() -> str:
    """Trading day starts at 00:00 KST."""
    t = datetime.now(SEOUL).replace(hour=0, minute=0, second=0, microsecond=0)
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _fmt(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.4g}"


class Engine:
    def __init__(self, cfg: Config, store: Store, data, executor, ai: AIReviewer, notifier=None, fx=None):
        from .longterm import LongTerm
        from .monitor import Monitor
        from .shadow import ShadowTracker
        from .signals import MarketSignals
        self.base_cfg = cfg
        self.store, self.data, self.ex, self.ai = store, data, executor, ai
        from .orders import OrderLedger
        self.orders = OrderLedger(self)
        self.notifier, self.fxr = notifier, fx
        self.lock = threading.RLock()
        self.last_prices: dict[str, float] = {}
        self.last_tick: str | None = None
        self.last_error: str | None = None
        self._configure(apply_overrides(cfg, store.get("overrides")))
        self.shadow = ShadowTracker(lambda: self._cfg, store)
        self.monitor = Monitor(self)
        self.longterm = LongTerm(self)
        self.signals = MarketSignals(lambda: self._cfg, fx_rate=self._usdkrw, upbit=getattr(data, "upbit", None),
                                     demo=bool(getattr(data, "demo", None)), kis=getattr(data, "kis", None),
                                     finnhub_key=cfg.secrets.finnhub_key)

    # cfg is read through the engine so settings changed from the phone take effect everywhere
    @property
    def cfg(self) -> Config:
        return self._cfg

    def _configure(self, cfg: Config) -> None:
        self._cfg = cfg
        self.data.cfg = cfg
        self.ai.cfg = cfg.ai
        self.risk = RiskManager(cfg.risk)
        self.strategies = {s.key: get_strategy(s.strategy, s.params) for s in cfg.symbols}

    def apply_settings(self, overrides: dict) -> None:
        """Validate and apply settings changed from the dashboard (raises ValueError if invalid)."""
        new = apply_overrides(self.base_cfg, overrides)
        with self.lock:
            watchlist = {s.key for s in self.cfg.symbols}
            held = {p.key for p in self.store.positions()} & watchlist
            pending = {key for key in watchlist if self.pending_order(key) or self.pending_sell(key)}
            pending.update(f"{o['market']}:{o['symbol']}" for o in self.orders.pending())
            missing = (held | (pending & watchlist)) - {s.key for s in new.symbols}
            if missing:
                raise ValueError(f"can't remove {', '.join(sorted(missing))} while a position or order is open")
            self.store.set("overrides", overrides)
            self._configure(new)
        self.store.event("settings changed from the dashboard")

    # ── alerts ──
    def notify(self, text: str, key: str | None = None) -> None:
        if self.notifier:
            self.notifier.send(text, key)

    # ── state flags ──
    @property
    def paused(self) -> bool:
        return bool(self.store.get("paused", False))

    def set_paused(self, v: bool, why: str = "you turned it off") -> None:
        """The "Auto trade" switch. Paused (= Auto trade OFF) stops every new bot buy: strategy entries,
        coach trades, long-term/DCA buys, pyramid adds, and resting bot limit buys. Exits keep running, so
        open positions stay protected by their stop-loss / take-profit / trailing stop. Manual Trade-tab
        orders still work. Saved in the store, so it survives restarts."""
        self.store.set("paused", v)
        self.store.set("paused_why", why if v else "")
        self.store.set("paused_at", time.time())
        self.store.event(f"Auto trade OFF ({why}): no new bot buys, stops and targets still protect open positions"
                         if v else "Auto trade ON: the bot is scanning and can open trades again")

    @property
    def full_control(self) -> bool:
        """Auto trade ON with [autopilot] full_control, paper only: the bot makes every buy and manages every sell."""
        return (self.cfg.autopilot.full_control and self.ex.mode == "paper"
                and not self.paused and not self.store.get("killed", False))

    @property
    def autopilot_entries(self) -> str:
        """"practice" or "proven": what the coach may buy under full control (dashboard choice wins over config)."""
        v = self.store.get("autopilot_entries")
        return v if v in ("practice", "proven") else self.cfg.autopilot.entries

    def auto_trade(self) -> dict:
        killed = bool(self.store.get("killed", False))
        return {"on": not self.paused and not killed, "killed": killed,
                "full_control": self.full_control, "full_control_set": self.cfg.autopilot.full_control,
                "entries": self.autopilot_entries, "paper": self.ex.mode == "paper",
                "lock_pct": self.cfg.risk.lock_profit_pct, "trail_pct": self.cfg.risk.trail_pct,
                "why": self.store.get("paused_why") or ("" if not self.paused else "paused"),
                "since": self.store.get("paused_at"), "loop_seconds": self.cfg.loop_seconds,
                "coins": sum(1 for s in self.cfg.symbols if s.enabled and not self.paused_reason(s))}

    # ── accounting ──
    def swing_positions(self) -> list[Position]:
        from .longterm import is_longterm
        return [p for p in self.store.positions() if not is_longterm(p.key)]

    def _fx_for(self, market: str) -> float:
        f = getattr(self.data, "fx_market", None)
        return f(market) if f else (self.cfg.usd_krw if is_usd(market) else 1.0)

    def position_value_krw(self) -> float:
        return sum(p.qty * self.last_prices.get(p.key, p.avg_price) * self._fx_for(p.market)
                   for p in self.store.positions())

    def capped(self, equity: float, cash: float) -> tuple[float, float]:
        """Small-live mode: the bot behaves as if the account were only live_capital_krw."""
        cap = self.cfg.live_capital_krw
        if not (self.cfg.is_live and cap > 0):
            return equity, cash
        return min(equity, cap), max(0.0, min(cash, cap - self.position_value_krw()))

    def open_risk_krw(self) -> float:
        """What the account loses if every swing stop is hit (positions at break-even or better count 0)."""
        return sum(max(0.0, p.avg_price - p.stop) * p.qty * self._fx_for(p.market) for p in self.swing_positions())

    def usd_exposure(self) -> dict:
        """How much of the account is in US dollars, and how much the won/dollar rate has added or cost."""
        fx_now = self._usdkrw()
        value, fx_pnl = 0.0, 0.0
        buys = {}
        for t in self.store.all_trades():
            if t["side"] == "BUY":
                buys[t["key"]] = t
        for p in self.store.positions():
            if not is_usd(p.market):
                continue
            px = self.last_prices.get(p.key, p.avg_price)
            value += p.qty * px * fx_now
            fx_buy = (buys.get(p.key) or {}).get("fx_usdkrw") or fx_now
            fx_pnl += p.qty * p.avg_price * (fx_now - fx_buy)
        eq = self.equity_krw()
        return {"usd_value_krw": value, "pct_of_equity": value / eq * 100 if eq else 0.0,
                "fx_effect_krw": fx_pnl, "usd_krw": fx_now}

    def equity_krw(self, cash: float | None = None) -> float:
        cash = self.ex.total_cash_krw() if cash is None else cash
        return cash + self.position_value_krw()

    def day_stats(self, equity: float) -> tuple[int, float]:
        """(buys today, today's P&L % vs the day's opening equity)."""
        key = f"day_open:{day_start_utc()[:10]}"
        opening = self.store.get(key)
        if opening is None:
            opening = equity
            self.store.set(key, opening)
        buys = sum(1 for t in self.store.trades_since(day_start_utc()) if t["side"] == "BUY")
        return buys, (equity / opening - 1) * 100 if opening else 0.0

    def account_entry_block(self) -> str | None:
        if self.paused or self.store.get("killed", False):
            return "bot paused"
        buys, pnl = self.day_stats(self.equity_krw())
        # Position counts apply to swing entries only. Account loss and trade limits apply to every buy.
        return self.risk.check_account(0, buys, pnl)

    def add_entry_basis(self, key, fill, fx: float, position: Position | None = None) -> None:
        cost, fees = self.entry_basis(position, fx) if position else (0.0, 0.0)
        self.store.set(f"basis:{key}", [cost + fill.qty * fill.price * fx, fees + fill.fee_krw])

    def entry_basis(self, pos: Position, fx: float) -> tuple[float, float]:
        basis = self.store.get(f"basis:{pos.key}")
        if basis is not None:
            return tuple(basis)
        buys = self.store.position_buys(pos.key, pos.opened_at, self.ex.mode)
        qty = sum(t["qty"] for t in buys)
        if not qty:
            return pos.qty * pos.avg_price * fx, 0.0
        cost = sum(t["value_krw"] for t in buys)
        fees = sum(t["fee_krw"] or 0 for t in buys)
        return cost * pos.qty / qty, fees * pos.qty / qty

    def allocate_entry_basis(self, pos: Position, qty: float, fx: float) -> tuple[float, float]:
        cost, fees = self.entry_basis(pos, fx)
        share = min(1.0, qty / pos.qty)
        self.store.set(f"basis:{pos.key}", [cost * (1 - share), fees * (1 - share)])
        return cost * share, fees * share

    def history(self, s: SymbolCfg, bars: int):
        """Long history for re-tests (closed candles only)."""
        if self.data.demo:
            from .demo import DemoData
            return DemoData(bar_seconds=60, history=bars + 1).candles(s.key, bars + 1).iloc[:-1]
        if s.market == "upbit":
            return self.data.upbit.candles(s.symbol, s.interval, bars + 1).iloc[:-1]
        if s.market == "binance":
            return self.data.binance.candles(s.symbol, s.interval, bars + 1).iloc[:-1]
        if s.market == "coinbase":
            return self.data.coinbase.candles(s.symbol, s.interval, bars + 1).iloc[:-1]
        if s.market == "etrade":
            df = self.data.yahoo.daily(s.symbol, bars + 1)
            today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d")
            return df.iloc[:-1] if len(df) and str(df.index[-1]) == today else df.tail(bars)
        if s.market == "kis_kr":
            return self.data.kis.kr_daily(s.symbol, bars)
        return self.data.kis.us_daily(s.symbol, s.exchange, bars)

    def paused_reason(self, s: SymbolCfg) -> str | None:
        """Why a symbol can't be traded at all right now (missing keys / login) — not an error."""
        if s.market.startswith("kis") and getattr(self.data, "kis", True) is None:
            return "KIS keys not set"            # stock symbols wait until KIS keys are added to .env
        if s.market == "etrade" and self.cfg.is_live and not getattr(self.ex, "_etrade_ready", lambda: True)():
            return "E*TRADE login needed today"
        return None

    def day_trades(self, days: int = 5) -> int:
        """US stock 'day trades' (bought and sold the same New York day) in the last `days` weekdays."""
        ny = ZoneInfo("America/New_York")
        from datetime import timedelta
        d, back = datetime.now(ny).date(), 0
        while back < days - 1:
            d -= timedelta(days=1)
            back += d.weekday() < 5
        start = datetime.combine(d, datetime.min.time(), ny).astimezone(timezone.utc).isoformat()
        sides: dict[tuple[str, str], set] = {}
        for t in self.store.trades_since(start):
            if is_us_stock(t["market"]):
                day = datetime.fromisoformat(t["ts"]).astimezone(ny).date().isoformat()
                sides.setdefault((t["key"], day), set()).add(t["side"])
        return sum(1 for v in sides.values() if {"BUY", "SELL"} <= v)

    def _etrade_reminder(self) -> None:
        """Live mode: once per US trading day, remind the owner to log in to E*TRADE before the open."""
        et = getattr(self.data, "etrade", None)
        if not (self.cfg.is_live and et and et.configured and not et.connected):
            return
        if not any(s.market == "etrade" for s in self.cfg.symbols):
            return
        ny = datetime.now(ZoneInfo("America/New_York"))
        if not (8 <= ny.hour < 16) or not self.data.calendar.is_trading_day("etrade", ny.date()):
            return
        if self.store.get("etrade_reminded") == ny.date().isoformat():
            return
        self.store.set("etrade_reminded", ny.date().isoformat())
        self.store.event("E*TRADE login needed today — stock trading is paused until you log in", "warn")
        self.notify("🔑 E*TRADE login needed today: open the app → Settings → E*TRADE → Log in. "
                    "Stock trades are paused until then.")

    # ── main loop body ──
    def tick(self) -> None:
        ok = True
        with self.lock:
            self.orders.recover()
            for s in self.cfg.symbols:
                if self.paused_reason(s):
                    continue
                try:
                    self._process(s)
                except Exception as e:
                    ok = False
                    self.last_error = f"{s.key}: {type(e).__name__}: {e}"
                    self.store.event(self.last_error, "error")
                    log.error(traceback.format_exc())
                    if self.cfg.alerts.errors:
                        self.notify(f"⚠️ {s.symbol}: {type(e).__name__}: {e}", key=f"err:{s.key}")
            try:   # trade coach autopilot (off unless switched on per coin on the Trade tab; paper only)
                from . import coach
                coach.autopilot(self)
                coach.keep_learning(self)   # a new study round every few hours: fresh candles, new exit plans
            except Exception as e:
                log.warning("trade coach failed: %s", e)
            try:
                self._etrade_reminder()
            except Exception as e:
                log.warning("E*TRADE reminder failed: %s", e)
            try:
                self.longterm.tick()
            except Exception as e:
                ok = False
                self.last_error = f"long-term holdings: {e}"
            equity = None
            try:
                cash = self.ex.total_cash_krw()
                equity = self.equity_krw(cash)
                self.store.add_equity(equity, cash)
            except Exception as e:
                ok = False
                self.last_error = f"equity snapshot: {e}"
            if ok:
                self.last_error = None
            self.last_tick = now_iso()
        if equity is not None:
            self.monitor.after_tick(equity)
        if self.notifier:
            self.notifier.heartbeat(ok)

    def _process(self, s: SymbolCfg) -> None:
        pos = self.store.position(s.key)
        if not s.enabled and pos is None and not self.pending_order(s.key) and not self.pending_sell(s.key):
            return
        if not self.data.is_open(s):
            return
        price = self.data.price(s)
        self.last_prices[s.key] = price
        fx = self.data.fx(s)
        self.shadow.update(s, price)

        # 1) protective exits on every tick
        if pos:
            if price <= pos.stop:
                kind = "trailing stop" if pos.stop > pos.initial_stop > 0 else "stop-loss"
                self._sell(s, pos, price, fx, f"{kind} hit ({_fmt(price)} ≤ {_fmt(pos.stop)})")
                return
            if pos.target > 0 and price >= pos.target:
                self._sell(s, pos, price, fx, f"take-profit hit ({_fmt(price)} ≥ {_fmt(pos.target)})")
                return
            self._trail(s, pos, price)
            if s.inverse and self.data.regime(s.market)[0]:
                self._sell(s, pos, price, fx, "market turned back up — closing the inverse (falling-market) position")
                return
            if self.pending_sell(s.key):   # an exit is already resting as a limit sell
                self._check_maker_sell(s, pos, price, fx)
                return
            self._scale(s, self.store.position(s.key), price, fx)
        elif self.pending_sell(s.key):
            raise RuntimeError(f"{s.symbol}: pending maker sell has no local position; reconcile before trading")

        # resting limit buy from an earlier signal: filled, still waiting, or expired
        if not pos and self._check_maker(s, price, fx, cancel=self.paused and not self._manual_order(s.key)):
            return
        pos = pos or self.store.position(s.key)

        # 2) strategy
        strat = self.strategies[s.key]
        # slow strategies (confluence) need more history than the default history_bars
        candles, forming = self.data.candles(s, max(self.cfg.history_bars, strat.min_bars + 5))
        if strat.uses_forming_bar:
            df, bar_id = candles, str(candles.index[-1])
        else:
            df = candles.iloc[:-1] if forming else candles
            bar_id = str(df.index[-1]) if len(df) else ""
            seen_key = f"last_bar:{s.key}"
            if self.store.get(seen_key) == bar_id:
                return  # already decided on this closed candle
            self.store.set(seen_key, bar_id)

        progress = self.data.bar_progress(s, bar_id) if strat.uses_forming_bar else None
        self.shadow.strategy_exits(s, strat, df, price, progress)
        sig = strat.evaluate(df, pos, price, progress)
        if sig.filtered and self.store.get(f"filtered_bar:{s.key}") != bar_id:
            self.store.set(f"filtered_bar:{s.key}", bar_id)  # log each filtered setup once per candle
            self.store.add_signal(s.key, "BUY", sig.reason, "filtered", sig.snapshot)
            self.shadow.record(s, "filtered", sig, price, bar_id, "filtered")
        if sig.action == "SELL" and pos and self.is_manual(s.key) and not self._adopted(s.key):
            pass   # your own quick-trade position: you decide when it's sold (stop / take-profit still run),
                   # unless full control is on; coach trades always follow their own studied exit plan
        elif sig.action == "SELL" and pos:
            if self._maker_exit_on(s):
                self._place_maker_sell(s, pos, price, fx, sig.reason)
            else:
                self._sell(s, pos, price, fx, sig.reason)
        elif sig.action == "BUY" and not pos and s.enabled:
            if strat.uses_forming_bar and self.store.get(f"entered_bar:{s.key}") == bar_id:
                return  # one breakout entry per candle
            self._try_buy(s, sig, price, fx, bar_id, df)

    def fast_check(self, key: str, price: float) -> None:
        """Real-time stop / trailing check for one position (called by the stop watcher between ticks)."""
        if not self.lock.acquire(timeout=2):
            return  # the main loop is busy and will check this position itself
        try:
            pos = self.store.position(key)
            s = self.cfg.symbol(key)
            if s and not pos and self.pending_order(key):
                self.last_prices[key] = price
                self._check_maker(s, price, self.data.fx(s), cancel=self.paused and not self._manual_order(key))
                return
            if not pos or not s:
                return
            self.last_prices[key] = price
            fx = self.data.fx(s)
            if price <= pos.stop:
                kind = "trailing stop" if pos.stop > pos.initial_stop > 0 else "stop-loss"
                self._sell(s, pos, price, fx, f"{kind} hit ({_fmt(price)} ≤ {_fmt(pos.stop)}) [real-time]")
            elif pos.target > 0 and price >= pos.target:
                self._sell(s, pos, price, fx, f"take-profit hit ({_fmt(price)} ≥ {_fmt(pos.target)}) [real-time]")
            elif self.pending_sell(key):
                self._trail(s, pos, price)
                self._check_maker_sell(s, pos, price, fx)
            else:
                self._trail(s, pos, price)
        finally:
            self.lock.release()

    def _try_buy(self, s: SymbolCfg, sig, price: float, fx: float, bar_id: str, df) -> None:
        def skip(outcome: str, shadow_src: str | None = None):
            self.store.add_signal(s.key, "BUY", sig.reason, outcome, sig.snapshot)
            if shadow_src:
                self.shadow.record(s, shadow_src, sig, price, bar_id, outcome)

        if self.paused or self.store.get("killed", False):
            return skip("skipped: bot paused")
        if self.ex.mode == "live" and (self.orders.pending() or self._unknown_makers()):
            return skip("skipped: unresolved exchange order")
        block = self.data.entry_block(s)
        if block:
            return skip(f"skipped: {block}")
        if is_us_stock(s.market) and self.cfg.execution.pdt_guard and self.day_trades() >= 3:
            return skip("skipped: 3 day trades in 5 days already (US pattern-day-trader rule, under $25k)")
        strat = self.strategies.get(s.key)
        ok, why = self.data.regime(s.market) if getattr(strat, "use_regime", True) else (True, "")
        if s.inverse and ok:
            return skip(f"inverse ETF only bought in a falling market: {why}")
        if not s.inverse and not ok:
            return skip(f"blocked by market regime: {why}", "regime")
        scale, notes = 1.0, []
        for d in self.signals.check(s.market, s.symbol):
            if s.inverse and d.source == "vix":
                continue  # fear helps an inverse position — don't block it
            if d.action == "block":
                return skip(f"blocked by market conditions: {d.reason}", d.source)
            scale *= 0.5
            notes.append(f"half size: {d.reason}")
        if is_crypto(s.market) and is_crypto_weekend() and self.cfg.risk.weekend_crypto_mult < 1:
            scale *= self.cfg.risk.weekend_crypto_mult
            notes.append(f"weekend size ×{self.cfg.risk.weekend_crypto_mult:g}")
        alloc, alloc_note = self._alloc_mult(s)
        if alloc <= 0:
            return skip(f"skipped: {alloc_note}")
        if alloc != 1:
            scale *= alloc
            notes.append(alloc_note)
        rank_block = self._rank_block(s)
        if rank_block:
            return skip(f"skipped: {rank_block}", "ranking")

        cash = self.ex.total_cash_krw()
        equity = self.equity_krw(cash)
        trades_today, day_pnl = self.day_stats(equity)
        positions = self.swing_positions()
        group = self.cfg.group_of(s.key) or []
        equity, cash_cap = self.capped(equity, self.ex.cash_krw(s.market))
        swing_equity = equity * (1 - self.cfg.core.pct / 100) if self.cfg.core.enabled else equity
        plan = self.risk.plan_buy(
            market=s.market, price=price, atr=sig.atr, fx=fx, fee_rate=self.cfg.fee_rate(s.market),
            equity_krw=swing_equity, cash_krw=cash_cap, n_open=len(positions),
            trades_today=trades_today, day_pnl_pct=day_pnl,
            group_open=sum(1 for p in positions if p.key in group),
            max_per_group=self.cfg.correlation.max_per_group if group else 0,
            open_risk_krw=self.open_risk_krw(), risk_scale=scale)
        if not plan.ok:
            if "daily loss limit" in plan.reason:
                self.notify(f"🛑 Daily loss limit hit ({day_pnl:.2f}%). No new buys until tomorrow.",
                            key=f"dll:{day_start_utc()[:10]}")
            return skip(f"blocked by risk: {plan.reason}")

        if getattr(strat, "take_profit_pct", 0) > 0:
            plan.target = price * (1 + strat.take_profit_pct / 100)
        if getattr(strat, "claude_review", True):
            review = self.ai.review(
                symbol=s.symbol, market=s.market, price=price, reason=sig.reason, snapshot=sig.snapshot,
                recent_closes=list(df["close"].tail(20)), stop=plan.stop, target=plan.target,
                portfolio={"equity_krw": round(equity), "cash_krw": round(cash),
                           "open_positions": [p.symbol for p in positions], "today_pnl_pct": round(day_pnl, 2)})
        else:  # 1-minute strategy: a review per buy would drain the Claude budget (see strategies.Minute)
            review = Review("skipped", 1.0, "Claude review is off for the 1-minute strategy")
        if notes:
            sig.reason += " [" + "; ".join(notes) + "]"
        if not review.approved:
            skip(f"AI {review.decision}: {review.reason}", "ai_veto" if review.decision == "reject" else None)
            self.store.event(f"{s.symbol}: buy vetoed — {review.reason}")
            return

        if self._maker_on(s):
            return self._place_maker(s, sig, price, fx, bar_id, plan, review)
        fill = self.orders.submit(s, "buy", plan.qty, price, fx, kind="entry", bar_id=bar_id,
                                  reason=sig.reason, atr=sig.atr, snapshot=sig.snapshot,
                                  stop_dist=price - plan.stop,
                                  target_dist=plan.target - price if plan.target > 0 else 0.0,
                                  ai_decision=review.decision, ai_reason=review.reason)
        if not fill.ok:
            skip(f"order failed: {fill.message}")
            self.store.event(f"{s.symbol}: buy failed — {fill.message}", "error")
            self.notify(f"⚠️ {s.symbol} buy failed: {fill.message}", key=f"buyfail:{s.key}")
            return

    def apply_order_fill(self, intent: dict, fill) -> None:
        key = intent["key"]
        s = self.cfg.symbol(key) or self.longterm.symcfg_for(key)
        if s is None:
            raise ValueError(f"missing configuration for order position {key}")
        price, fx, reason = (intent[k] for k in ("price", "fx", "reason"))
        kind = intent["kind"]
        if kind == "entry":
            self._record_buy(s, fill, price, fx, intent["bar_id"], reason, intent["atr"], intent["snapshot"],
                             intent["stop_dist"], intent["target_dist"], intent["ai_decision"], intent["ai_reason"],
                             manual=bool(intent.get("manual")))
        elif kind == "long_buy":
            self.longterm.record_buy(key, s, fill, price, fx, reason)
        else:
            pos = self.store.position(key)
            if pos is None:
                raise ValueError(f"missing position for recovered order {key}")
            if kind == "exit":
                self._record_sell(s, pos, fill, price, fx, reason)
                if intent.get("partial") and self.store.position(key):
                    extra = self.store.get(f"pos_extra:{key}")
                    if extra:
                        self.store.set(f"pos_extra:{key}", dict(extra, partial=True))
            elif kind == "long_sell":
                self.longterm.record_sell(key, s, pos, fill, price, fx, reason)
            elif kind == "add":
                self._record_add(s, pos, fill, price, fx, reason, intent["extra"])
            elif kind == "manual_add":   # quick trade: buying more of a coin already held
                extra = self.store.get(f"pos_extra:{key}") or {"entry0": pos.avg_price, "init_qty": pos.qty,
                                                                "partial": False, "adds": 0}
                self._record_add(s, pos, fill, price, fx, reason, dict(extra, adds=extra.get("adds", 0)))
            else:
                raise ValueError(f"unknown order purpose {kind}")

    def _record_buy(self, s: SymbolCfg, fill, price: float, fx: float, bar_id: str, reason: str, atr: float,
                    snapshot: dict, stop_dist: float, target_dist: float, ai_decision: str, ai_reason: str,
                    maker: bool = False, manual: bool = False) -> None:
        stop = fill.price - stop_dist  # re-anchor to the actual fill price
        target = fill.price + target_dist if target_dist > 0 else 0.0
        opened = now_iso()
        self.add_entry_basis(s.key, fill, fx)
        self.store.save_position(Position(
            key=s.key, symbol=s.symbol, market=s.market, qty=fill.qty, avg_price=fill.price,
            stop=stop, target=target, opened_at=opened, entry_bar=bar_id, entry_reason=reason,
            initial_stop=stop, highest=fill.price, entry_atr=atr))
        self.store.set(f"entered_bar:{s.key}", bar_id)
        self.store.set(f"pos_extra:{s.key}", {"entry0": fill.price, "init_qty": fill.qty, "partial": False, "adds": 0,
                                                 "manual": manual})
        slip = (fill.price / price - 1) * 100
        self.store.add_trade(
            key=s.key, symbol=s.symbol, market=s.market, side="BUY", qty=fill.qty, price=fill.price,
            value_krw=fill.qty * fill.price * fx, fee_krw=fill.fee_krw, pnl_krw=None, reason=reason,
            ai_decision=ai_decision, ai_reason=ai_reason, mode=self.ex.mode, order_id=fill.order_id,
            expected_price=price, slippage_pct=slip, fx_usdkrw=self._usdkrw(), opened_at=opened)
        self.store.add_signal(s.key, "BUY", reason, "executed (limit order, maker fee)" if maker else "executed",
                              snapshot)
        from . import coach   # trade coach notebook: the setup this buy was made in (never raises)
        coach.on_entry(self, s, fill.price, reason, manual)
        how = " · limit order (maker fee)" if maker else ""
        self.store.event(f"BUY {s.symbol} {fill.qty:g} @ {_fmt(fill.price)}{how}")
        if self.cfg.alerts.trades:
            self.notify(f"🟢 BUY {s.symbol} ({MKT[s.market]}) {fill.qty:g} @ {_fmt(fill.price)}{how}\n"
                        f"≈ ₩{fill.qty * fill.price * fx:,.0f} · stop {_fmt(stop)}\n{reason}"
                        + (f"\n🤖 {ai_reason}" if ai_decision == "approve" else "")
                        + (" [paper]" if self.ex.mode == "paper" else ""))

    # ── maker-first buys ─────────────────────────────────────────────
    # Instead of paying the taker fee with a market order, a buy signal places a post-only LIMIT order a hair
    # below the price and waits up to maker_wait_minutes for the price to come back to it. Filled: the position
    # opens at the limit price with the (about half as big) maker fee. Not filled: the order is cancelled and that
    # trade is skipped — the honest cost of maker orders is that the trades that run away without you are missed.
    def _maker_on(self, s: SymbolCfg) -> bool:
        supported = getattr(self.ex, "maker_supported", None)
        return bool(self.cfg.execution.maker_orders and supported and supported(s))

    def pending_order(self, key: str) -> dict | None:
        return self.store.get(f"maker:{key}")

    def _manual_order(self, key: str) -> bool:
        return bool((self.pending_order(key) or {}).get("manual"))

    def _adopted(self, key: str) -> bool:
        """Full control takes over the exit of your own Trade-tab buys: the strategy's sell signals close them too.
        Coach buys keep the exit plan the coach studied (stop, target, lock-in, trail, time limit)."""
        if not self.full_control:
            return False
        o = self.store.get(f"coach:open:{key}") or {}
        return o.get("who") != "coach"

    def is_manual(self, key: str) -> bool:
        """Opened from the Trade tab: only its stop-loss / take-profit sell it, not the strategy's exit signal."""
        return bool((self.store.get(f"pos_extra:{key}") or {}).get("manual"))

    def _unknown_makers(self) -> bool:
        return any(order and not order.get("order_id") for s in self.cfg.symbols
                   for order in (self.pending_order(s.key), self.pending_sell(s.key)))

    def _submit_maker(self, s: SymbolCfg, side: str, order: dict, fx: float) -> None:
        from uuid import uuid4

        prefix = "maker" if side == "buy" else "maker_sell"
        key = f"{prefix}:{s.key}"
        place = getattr(self.ex, f"place_maker_{side}")
        if self.ex.mode == "live":
            if any((o["market"], o["symbol"]) == (s.market, s.symbol) for o in self.orders.pending()):
                raise RuntimeError("an earlier market order for this pair needs recovery")
            order.update(client_id=str(uuid4()), created_at=now_iso(), order_id=None)
            self.store.set(key, order)
            order["order_id"] = place(s, order["qty"], order["limit"], fx, client_id=order["client_id"])
        else:
            order["order_id"] = place(s, order["qty"], order["limit"], fx)
        self.store.set(key, order)

    def _identify_maker(self, s: SymbolCfg, key: str, order: dict) -> None:
        if not order.get("order_id"):
            order["order_id"] = self.ex.find_maker_order(s.symbol, order)
            if not order["order_id"]:
                raise RuntimeError(f"maker order outcome unknown ({order['client_id']})")
            self.store.set(key, order)

    def _place_maker(self, s: SymbolCfg, sig, price: float, fx: float, bar_id: str, plan, review) -> None:
        ex = self.cfg.execution
        limit = price * (1 - ex.maker_offset_pct / 100)
        now = time.time()
        order = {
            "qty": plan.qty, "limit": limit, "price": price, "placed": now,
            "expires": now + ex.maker_wait_minutes * 60, "bar_id": bar_id, "reason": sig.reason, "atr": sig.atr,
            "snapshot": sig.snapshot, "stop_dist": price - plan.stop,
            "target_dist": plan.target - price if plan.target > 0 else 0.0,
            "ai_decision": review.decision, "ai_reason": review.reason,
        }
        try:
            self._submit_maker(s, "buy", order, fx)
        except Exception as e:
            self.store.add_signal(s.key, "BUY", sig.reason, f"order submission error: {e}", sig.snapshot)
            self.notify(f"⚠️ {s.symbol} limit buy submission error: {e}", key=f"buyfail:{s.key}")
            return
        self.store.add_signal(s.key, "BUY", sig.reason,
                              f"limit order placed at {_fmt(limit)} (waits {ex.maker_wait_minutes} min)", sig.snapshot)
        self.store.event(f"{s.symbol}: limit buy {plan.qty:g} @ {_fmt(limit)} placed — "
                         f"waiting up to {ex.maker_wait_minutes} min for a maker fill")

    def _check_maker(self, s: SymbolCfg, price: float, fx: float, cancel: bool = False) -> bool:
        with self.store.atomic():
            return self._settle_maker_buy(s, price, fx, cancel)

    def _settle_maker_buy(self, s: SymbolCfg, price: float, fx: float, cancel: bool) -> bool:
        """Fill, keep or cancel a resting limit buy. Returns True while an order is still resting."""
        o = self.pending_order(s.key)
        if not o:
            return False
        self._identify_maker(s, f"maker:{s.key}", o)
        if cancel:
            state, fill = "dead", self.ex.cancel_maker_buy(s, o, fx)
        else:
            state, fill = self.ex.poll_maker_buy(s, o, price, fx)
        if state == "open" and time.time() >= o["expires"]:
            fill = self.ex.cancel_maker_buy(s, o, fx)
            state = "expired"
        if state == "open":
            return True
        self.store.set(f"maker:{s.key}", None)
        if fill and fill.ok:
            self._record_buy(s, fill, o["price"], fx, o["bar_id"], o["reason"], o["atr"], o["snapshot"],
                             o["stop_dist"], o["target_dist"], o["ai_decision"], o["ai_reason"], maker=True,
                             manual=bool(o.get("manual")))
        elif o.get("manual"):
            why = (f"quick-trade limit buy at {_fmt(o['limit'])} expired unfilled" if state == "expired"
                   else "quick-trade limit buy cancelled")
            self.store.event(f"{s.symbol}: {why}")
        else:
            why = (f"limit {_fmt(o['limit'])} not reached in {self.cfg.execution.maker_wait_minutes} min — "
                   "price ran away, trade skipped" if state == "expired" else "limit order was cancelled")
            self.store.add_signal(s.key, "BUY", o["reason"], f"missed: {why}", o["snapshot"])
            self.store.event(f"{s.symbol}: {why}")
        return False

    # ── maker exits ──────────────────────────────────────────────────
    # A strategy SELL ("trend faded", "closed below the 10-day low"…) isn't an emergency, so with
    # [execution] maker_exits it rests as a post-only LIMIT sell a hair ABOVE the price for up to
    # maker_wait_minutes. Filled: the exit pays the maker fee (~0.6%) instead of the taker fee (~1.2%).
    # Not filled: the order is cancelled and the position is sold at the market, so an exit is never skipped.
    # Stops, trailing stops and take-profits always sell at the market at once, and a stop hit while a
    # limit sell rests cancels it first.
    def _maker_exit_on(self, s: SymbolCfg) -> bool:
        supported = getattr(self.ex, "maker_supported", None)
        return bool(self.cfg.execution.maker_orders and self.cfg.execution.maker_exits and supported and supported(s)
                    and hasattr(self.ex, "place_maker_sell"))

    def pending_sell(self, key: str) -> dict | None:
        return self.store.get(f"maker_sell:{key}")

    def _place_maker_sell(self, s: SymbolCfg, pos: Position, price: float, fx: float, reason: str) -> None:
        ex = self.cfg.execution
        limit = price * (1 + ex.maker_offset_pct / 100)
        now = time.time()
        try:
            self._submit_maker(s, "sell", {"qty": pos.qty, "limit": limit, "price": price, "placed": now,
                                          "expires": now + ex.maker_wait_minutes * 60, "reason": reason}, fx)
        except Exception as e:
            self.store.event(f"{s.symbol}: limit sell submission error: {e}", "error")
            if not self.pending_sell(s.key):
                self._sell(s, pos, price, fx, reason)
            return
        self.store.event(f"{s.symbol}: limit sell {pos.qty:g} @ {_fmt(limit)} placed ({reason}) — "
                         f"waiting up to {ex.maker_wait_minutes} min for a maker fill, then market")

    def _check_maker_sell(self, s: SymbolCfg, pos: Position, price: float, fx: float) -> None:
        """Fill, keep, or give up on a resting limit sell (giving up = market sell of whatever is left)."""
        o = self.pending_sell(s.key)
        if not o:
            return
        with self.store.atomic():
            self._identify_maker(s, f"maker_sell:{s.key}", o)
            state, fill = self.ex.poll_maker_sell(s, o, price, fx)
            if state == "filled" and fill and fill.ok:
                self.store.set(f"maker_sell:{s.key}", None)
                self._record_sell(s, pos, fill, o["price"], fx, o["reason"] + " [limit sell, maker fee]")
                return
        if o.get("manual"):   # quick-trade limit sell: never turned into a market sell behind your back
            if state == "dead" or time.time() >= o["expires"]:
                self._cancel_maker_sell(s, pos, fx)
                self.store.event(f"{s.symbol}: quick-trade limit sell at {_fmt(o['limit'])} expired unfilled")
            return
        if state == "dead" or time.time() >= o["expires"]:
            mins = self.cfg.execution.maker_wait_minutes
            self._sell(s, pos, price, fx, o["reason"] + f" [limit sell not filled in {mins} min, sold at market]")

    def _cancel_maker_sell(self, s: SymbolCfg, pos: Position, fx: float) -> Position | None:
        """Cancel the resting limit sell; record any part of it that filled. Returns what's still held."""
        with self.store.atomic():
            o = self.pending_sell(s.key)
            self._identify_maker(s, f"maker_sell:{s.key}", o)
            fill = self.ex.cancel_maker_sell(s, o, fx)
            if fill and fill.ok:
                self._record_sell(s, pos, fill, o["price"], fx, o["reason"] + " [limit sell, part filled]")
            self.store.set(f"maker_sell:{s.key}", None)
            return self.store.position(s.key)

    def _alloc_mult(self, s: SymbolCfg) -> tuple[float, str]:
        """Risk multiplier from the symbol's latest monthly re-test."""
        a = self.cfg.allocation
        if not a.enabled:
            return 1.0, ""
        r = self.store.get(f"retest:{s.key}") or {}
        if "pass" not in r:
            return 1.0, ""
        if not r["pass"]:
            return a.fail_mult, (f"risk ×{a.fail_mult:g}: failed the last re-test" if a.fail_mult > 0
                                 else "failed the last walk-forward re-test (allocation 0)")
        if (r.get("profit_factor") or 0) >= a.strong_pf:
            return a.strong_mult, f"risk ×{a.strong_mult:g}: strong re-test (PF {r['profit_factor']})"
        return 1.0, ""

    def _scale(self, s: SymbolCfg, pos: Position | None, price: float, fx: float) -> None:
        """Partial profit-taking and adding to winners (pyramiding), if enabled in [risk]."""
        r = self.cfg.risk
        if pos is None or (r.partial_r <= 0 and r.pyramid_r <= 0):
            return
        key = f"pos_extra:{s.key}"
        ex = self.store.get(key) or {"entry0": pos.avg_price, "init_qty": pos.qty, "partial": False, "adds": 0}
        one_r = ex["entry0"] - (pos.initial_stop or pos.stop)
        if one_r <= 0:
            return
        from .risk import round_qty
        if r.partial_r > 0 and not ex["partial"] and price >= ex["entry0"] + r.partial_r * one_r:
            q = round_qty(pos.qty * r.partial_pct / 100, s.market)
            if 0 < q < pos.qty and q * price * fx >= r.min_order_krw:
                self._sell(s, pos, price, fx, f"partial profit: +{r.partial_r:g}R reached, selling {r.partial_pct:g}%",
                           qty=q, partial=True)
                ex = self.store.get(key) or ex
                pos = self.store.position(s.key)
                if pos is None:
                    return
        if (r.pyramid_r > 0 and ex["adds"] == 0 and price >= ex["entry0"] + r.pyramid_r * one_r
                and pos.stop >= ex["entry0"] and not self.paused):
            q = round_qty(ex["init_qty"] * r.pyramid_pct / 100, s.market)
            equity = self.equity_krw()
            room = equity * r.max_total_risk_pct / 100 - self.open_risk_krw() if r.max_total_risk_pct > 0 else float("inf")
            _, cash = self.capped(equity, self.ex.cash_krw(s.market))
            cost = q * price * fx
            if q > 0 and cost >= r.min_order_krw and cost <= cash * 0.995 and q * (price - pos.stop) * fx <= room:
                reason = f"adding to a winner: +{r.pyramid_r:g}R with the stop at break-even"
                self.orders.submit(s, "buy", q, price, fx, kind="add", reason=reason, extra=ex)
                return
        self.store.set(key, ex)

    def _record_add(self, s, pos, fill, price, fx, reason, ex) -> None:
        self.add_entry_basis(s.key, fill, fx, pos)
        pos.avg_price = (pos.qty * pos.avg_price + fill.qty * fill.price) / (pos.qty + fill.qty)
        pos.qty += fill.qty
        self.store.save_position(pos)
        if not reason.startswith(QUICK):
            ex["adds"] = 1   # the bot adds to a winner once; a quick-trade top-up doesn't use that up
        self.store.set(f"pos_extra:{s.key}", ex)
        self.store.add_trade(
            key=s.key, symbol=s.symbol, market=s.market, side="BUY", qty=fill.qty, price=fill.price,
            value_krw=fill.qty * fill.price * fx, fee_krw=fill.fee_krw, pnl_krw=None, reason=reason,
            ai_decision=None, ai_reason=None, mode=self.ex.mode, order_id=fill.order_id,
            expected_price=price, slippage_pct=(fill.price / price - 1) * 100, fx_usdkrw=self._usdkrw(),
            opened_at=pos.opened_at)
        self.store.event(f"ADD {s.symbol} {fill.qty:g} @ {_fmt(fill.price)} ({reason})")
        if self.cfg.alerts.trades:
            self.notify(f"➕ ADD {s.symbol} {fill.qty:g} @ {_fmt(fill.price)} — {reason}")

    def _rank_block(self, s: SymbolCfg) -> str | None:
        """Momentum ranking: only the strongest top_n symbols (by daily-close return) may be bought."""
        rc = self.cfg.ranking
        if not rc.enabled:
            return None
        scores = {}
        for x in self.cfg.symbols:
            if not x.enabled:
                continue
            try:
                c = self.data.daily_closes(x, rc.lookback_days + 1)
                if len(c) > rc.lookback_days // 2:
                    scores[x.key] = float(c.iloc[-1] / c.iloc[0] - 1) * 100
            except Exception:
                continue
        self.store.set("momentum_scores", {k: round(v, 2) for k, v in scores.items()})
        if s.key not in scores or len(scores) <= rc.top_n:
            return None
        top = sorted(scores, key=scores.get, reverse=True)[: rc.top_n]
        if s.key in top:
            return None
        rank = sorted(scores, key=scores.get, reverse=True).index(s.key) + 1
        return f"ranked #{rank} of {len(scores)} by {rc.lookback_days}-day strength (only top {rc.top_n} are bought)"

    def _usdkrw(self) -> float:
        return self.fxr.usd_krw() if self.fxr else self.cfg.usd_krw

    def _trail(self, s: SymbolCfg, pos: Position, price: float) -> None:
        """Raise (never lower) the stop: break-even after +1R, then trail below the highest price."""
        new_stop = trailed_stop(pos, price, self.cfg.risk, self.cfg.fee_rate(s.market))
        high = max(pos.highest or pos.avg_price, price)
        if new_stop > pos.stop or high > pos.highest:
            if new_stop > pos.stop and pos.stop < pos.avg_price <= new_stop:
                self.store.event(f"{s.symbol}: stop moved to break-even ({_fmt(new_stop)})")
                if self.cfg.alerts.stops:
                    self.notify(f"🔒 {s.symbol}: stop moved to break-even ({_fmt(new_stop)}). This trade can no longer lose money (except gaps).")
            pos.stop, pos.highest = max(pos.stop, new_stop), high
            self.store.save_position(pos)

    def _sell(self, s: SymbolCfg, pos: Position, price: float, fx: float, reason: str, qty: float | None = None, partial: bool = False) -> bool:
        if self.pending_sell(s.key):
            try:
                pos = self._cancel_maker_sell(s, pos, fx)
            except Exception as exc:
                self.store.event(f"{s.symbol}: maker cancellation unresolved: {exc}", "error")
                self.notify(f"⚠️ {s.symbol}: exit waiting on maker cancellation", key=f"maker-cancel:{s.key}")
                return False
            if pos is None:
                return True
            qty = None
        fill = self.orders.submit(s, "sell", qty if qty else pos.qty, price, fx, kind="exit", reason=reason, partial=partial)
        if not fill.ok:
            self.store.event(f"{s.symbol}: SELL failed — {fill.message}", "error")
            self.notify(f"🚨 {s.symbol} SELL FAILED: {fill.message}\nCheck the broker app now.", key=f"sellfail:{s.key}")
            return False
        return fill.ok and fill.terminal

    def _record_sell(self, s: SymbolCfg, pos: Position, fill, price: float, fx: float, reason: str) -> None:
        cost_basis, buy_fee = self.allocate_entry_basis(pos, fill.qty, fx)
        pnl = fill.qty * fill.price * fx - cost_basis - fill.fee_krw - buy_fee
        remaining = pos.qty - fill.qty
        if remaining > 1e-9:  # keep any meaningful quantity visible after a partial fill
            pos.qty = remaining
            self.store.save_position(pos)
        else:
            self.store.delete_position(s.key)
            self.store.set(f"basis:{s.key}", None)
            self.store.set(f"pos_extra:{s.key}", None)
        self.store.add_trade(
            key=s.key, symbol=s.symbol, market=s.market, side="SELL", qty=fill.qty, price=fill.price,
            value_krw=fill.qty * fill.price * fx, fee_krw=fill.fee_krw, pnl_krw=pnl, reason=reason,
            ai_decision=None, ai_reason=None, mode=self.ex.mode, order_id=fill.order_id,
            expected_price=price, slippage_pct=(1 - fill.price / price) * 100, fx_usdkrw=self._usdkrw(),
            cost_basis_krw=cost_basis, opened_at=pos.opened_at)
        from . import coach
        coach.on_exit(self, s.key, pnl, cost_basis + buy_fee, remaining <= 1e-9, reason)
        self.store.event(f"SELL {s.symbol} {fill.qty:g} @ {_fmt(fill.price)} — P&L ₩{pnl:,.0f} ({reason})")
        if self.cfg.alerts.trades:
            self.notify(f"{'✅' if pnl > 0 else '🔴'} SELL {s.symbol} {fill.qty:g} @ {_fmt(fill.price)}\n"
                        f"P&L ₩{pnl:,.0f} · {reason}" + (" [paper]" if self.ex.mode == "paper" else ""))

    # ── reports ──
    def summary_text(self) -> str:
        cash = self.ex.total_cash_krw()
        eq = self.equity_krw(cash)
        trades_today, day_pnl = self.day_stats(eq)
        sells = [t for t in self.store.trades_since(day_start_utc()) if t["side"] == "SELL"]
        realized = sum(t["pnl_krw"] or 0 for t in sells)
        sigs = [x for x in self.store.signals(500) if x["ts"] >= day_start_utc()]
        filt = sum(1 for x in sigs if x["outcome"] == "filtered")
        veto = sum(1 for x in sigs if x["outcome"].startswith("AI reject"))
        regime = sum(1 for x in sigs if "market regime" in x["outcome"])
        lines = [f"📋 TradeBot daily summary ({'PAPER' if self.ex.mode == 'paper' else 'LIVE'})",
                 f"Equity ₩{eq:,.0f} ({day_pnl:+.2f}% today)",
                 f"Buys {trades_today} · sells {len(sells)} · realized ₩{realized:,.0f}",
                 f"Blocked today: {filt} by filters, {regime} by market regime, {veto} by Claude"]
        lt = [p for p in self.store.positions() if p not in self.swing_positions()]
        pos = self.swing_positions()
        if lt:
            lines.append("Long-term: " + ", ".join(f"{p.symbol} ({p.key.split(':')[0]})" for p in lt))
        cautions = [d.reason for m in ("kis_us", "etrade", "upbit", "binance", "coinbase")
                    if any(s.market == m for s in self.cfg.symbols) for d in self.signals.check(m)]
        if cautions:
            lines.append("Caution: " + "; ".join(dict.fromkeys(cautions)))
        if pos:
            lines.append("Open: " + ", ".join(
                f"{p.symbol} {(self.last_prices.get(p.key, p.avg_price) / p.avg_price - 1) * 100:+.1f}%" for p in pos))
        sh = self.shadow.summary()["ai_veto"]
        if sh["closed"]:
            lines.append(f"Claude vetoes so far: {sh['verdict']}")
        if self.paused:
            lines.append("⏸ Auto trade is OFF (no new buys; stops still run)")
        return "\n".join(lines)

    def reconcile(self) -> list[str]:
        """Live mode: does the broker actually hold what the bot thinks it holds?"""
        problems = []
        by_market: dict[str, dict] = {}
        try:
            if self.data.upbit and self.data.upbit.access_key:
                by_market["upbit"] = {f"KRW-{a['currency']}": float(a["balance"]) + float(a["locked"])
                                      for a in self.data.upbit.accounts()}
            bn = getattr(self.data, "binance", None)
            if bn and bn.api_key:
                bal = bn.balances()
                by_market["binance"] = {p.symbol: bal.get(bn.symbol_info(p.symbol)["base"], 0.0)
                                        for p in self.store.positions() if p.market == "binance"}
            cb = getattr(self.data, "coinbase", None)
            if cb and cb.api_key and any(p.market == "coinbase" for p in self.store.positions()):
                bal = cb.balances()
                by_market["coinbase"] = {p.symbol: bal.get(cb.symbol_info(p.symbol)["base"], 0.0)
                                         for p in self.store.positions() if p.market == "coinbase"}
            et = getattr(self.data, "etrade", None)
            if et and et.connected:
                by_market["etrade"] = {k: v[0] for k, v in et.holdings().items()}
            if self.data.kis:
                by_market["kis_kr"] = {k: v[0] for k, v in self.data.kis.kr_balance()[0].items()}
                us = {}
                for exch in {s.exchange for s in self.cfg.symbols if s.market == "kis_us"}:
                    us.update({k: v[0] for k, v in self.data.kis.us_holdings(exch).items()})
                by_market["kis_us"] = us
        except Exception as e:
            return [f"couldn't read broker balances: {e}"]
        bot: dict[tuple[str, str], float] = {}
        for p in self.store.positions():  # swing + long-term holdings of the same symbol add up
            bot[(p.market, p.symbol)] = bot.get((p.market, p.symbol), 0.0) + p.qty
        for (market, symbol), qty in bot.items():
            held = by_market.get(market, {}).get(symbol)
            if held is None and market in by_market:
                problems.append(f"{symbol}: bot holds {qty:g} but the broker shows none")
            elif held is not None and held < qty * 0.99:
                problems.append(f"{symbol}: bot holds {qty:g} but the broker shows only {held:g}")
        self.store.set("reconcile_result", {"ts": now_iso(), "problems": problems})
        self.store.event("position check: " + ("OK" if not problems else "; ".join(problems)),
                         "info" if not problems else "warn")
        return problems

    # ── kill switch ──
    def kill(self) -> list[str]:
        """Sell everything at market and pause. Positions in closed markets are left with a warning."""
        msgs = []
        with self.lock:
            self.set_paused(True, "kill switch sold everything")
            self.store.set("killed", True)
            self.orders.recover()
            for s in self.cfg.symbols:
                if self.pending_order(s.key):
                    try:
                        self._check_maker(s, 0, self.data.fx(s), cancel=True)
                    except Exception as exc:
                        msgs.append(f"{s.symbol}: buy cancellation unconfirmed ({exc})")
            for order in self.orders.pending():
                msgs.append(f"{order['symbol']}: unresolved {order['side']} order {order['id']}")
            for p in self.store.positions():
                s = self.cfg.symbol(p.key)
                if s is None and self.longterm.symcfg_for(p.key):
                    lt = self.longterm.symcfg_for(p.key)
                    if not self.data.is_open(lt):
                        msgs.append(f"{p.symbol} ({p.key.split(':')[0]}): market closed — sell manually")
                    else:
                        try:
                            self.longterm._sell(p.key, lt, p.qty, "kill switch")
                            remaining = self.store.position(p.key)
                            label = f"{p.symbol} ({p.key.split(':')[0]})"
                            msgs.append(f"{label}: {remaining.qty:g} remains" if remaining else f"{label}: sold")
                        except Exception as exc:
                            msgs.append(f"{p.symbol}: sell error {exc}")
                    continue
                if s is None:
                    msgs.append(f"{p.symbol}: not in watchlist, sell manually")
                    continue
                if not self.data.is_open(s):
                    msgs.append(f"{p.symbol}: market closed — will NOT sell; sell manually or resume later")
                    continue
                try:
                    price = self.data.price(s)
                    self._sell(s, p, price, self.data.fx(s), "kill switch")
                    remaining = self.store.position(p.key)
                    msgs.append(f"{p.symbol}: {remaining.qty:g} remains" if remaining else f"{p.symbol}: sold")
                except Exception as e:
                    msgs.append(f"{p.symbol}: sell error {e}")
        self.store.event("KILL SWITCH: " + "; ".join(msgs or ["no positions"]), "warn")
        self.notify("🛑 KILL SWITCH used:\n" + "\n".join(msgs or ["no positions"]))
        return msgs


class Runner(threading.Thread):
    """Runs Engine.tick() every loop_seconds in the background."""

    def __init__(self, engine: Engine, interval: int, extras: list | None = None):
        super().__init__(daemon=True, name="engine")
        self.engine, self.interval = engine, interval
        self.extras = extras or []  # side-by-side paper accounts, ticked after the main bot
        self._halt = threading.Event()
        self._wake = threading.Event()

    def run(self) -> None:
        while not self._halt.is_set():
            self.engine.tick()
            for name, eng in self.extras:
                try:
                    eng.tick()
                except Exception as ex:  # a variant must never disturb the main bot
                    log.warning("variant %s tick failed: %s", name, ex)
            self._wake.wait(self.interval)
            self._wake.clear()

    def poke(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._halt.set()
        self._wake.set()
