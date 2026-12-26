"""Quick trade (the dashboard's Trade tab): buy or sell a watchlist coin yourself in one or two taps.

Exchange-app style: pick a coin, see its live price and chart, tap 25 / 50 / 75 / 100 % of your cash (or of what
you hold), Market or Limit, Buy or Sell. Every order goes through the engine's own order ledger, so a quick trade
lands in the journal, the scoreboard and the paper account exactly like a bot trade.

Safety rules:
- Paper account only. With trading_mode = "live" every quick-trade call is refused; turning on real-money
  manual orders is a separate, deliberate change.
- A quick buy always gets a stop-loss (default 5 % below the fill) and an optional take-profit. The bot's real-time
  stop watcher sells at those levels; the strategy's own sell signals leave your position alone.
- Limit orders rest for up to 24 h. A limit sell that doesn't fill is cancelled, never turned into a market sell.
- The kill switch still sells quick-trade positions and cancels resting quick-trade orders.
"""
from __future__ import annotations

import time
from threading import Lock

from .config import SymbolCfg, is_crypto
from .engine import QUICK, _fmt
from .execution import SLIPPAGE
from .risk import round_qty
from .usdpnl import usd_results

LIMIT_HOURS = 24
DEFAULT_STOP_PCT = 5.0
BARS_PER_DAY = {"1m": 1440, "60m": 24, "240m": 6, "day": 1}

_CACHE: dict = {}
_LOCK = Lock()
TTL = 5.0


class QuickTradeError(ValueError):
    pass


def coins(engine) -> list[SymbolCfg]:
    return [s for s in engine.cfg.symbols if is_crypto(s.market)]


def _sym(engine, key: str) -> SymbolCfg:
    s = engine.cfg.symbol(key)
    if s is None or not is_crypto(s.market):
        raise QuickTradeError("pick a coin from your watchlist")
    return s


def _guard(engine) -> None:
    if engine.ex.mode != "paper":
        raise QuickTradeError("Quick trade only places paper orders for now. Real-money manual orders are switched "
                              "off until you turn them on.")
    if engine.store.get("killed", False):
        raise QuickTradeError("the kill switch was used: turn Auto trade back on (Overview or Trade tab) first")


def _usd(engine, s: SymbolCfg) -> float:
    return engine.data.fx(s) or 1.0


def _chart(engine, s: SymbolCfg) -> dict:
    """Recent closes for the sparkline and the 24 h change (cached a few seconds; the page polls)."""
    with _LOCK:
        hit = _CACHE.get(s.key)
        if hit and time.time() - hit[0] < TTL:
            return hit[1]
    per_day = BARS_PER_DAY.get(s.interval, 24)
    n = min(per_day + 1, 300)
    out = {"closes": [], "chg24": None, "span": "24h" if per_day + 1 <= 300 else f"{n} min"}
    try:
        df, _ = engine.data.candles(s, n)
        closes = [float(c) for c in df["close"].tail(n)]
        out["closes"] = closes
        if len(closes) > 1 and closes[0] > 0:
            out["chg24"] = (closes[-1] / closes[0] - 1) * 100
    except Exception:
        pass
    with _LOCK:
        _CACHE[s.key] = (time.time(), out)
    return out


def _price(engine, s: SymbolCfg) -> float | None:
    try:
        px = float(engine.data.price(s))
        engine.last_prices[s.key] = px
        return px
    except Exception:
        return engine.last_prices.get(s.key)


def _why_quiet(engine, cs: list[SymbolCfg]) -> list[dict]:
    """No trades to list yet: say per coin what the bot's last buy decision was, in its own words."""
    last: dict[str, dict] = {}
    for sg in engine.store.signals(300):
        if sg["key"] in {c.key for c in cs} and sg["key"] not in last:
            last[sg["key"]] = sg
    out = []
    for c in cs:
        sg = last.get(c.key)
        if not c.enabled:
            why = "switched off in the watchlist"
        elif sg:
            why = f"last buy signal {sg['ts'][:16].replace('T', ' ')} UTC: {_explain(sg, c.strategy)}"
        else:
            why = "its strategy hasn't seen a buy setup yet"
        out.append({"symbol": c.symbol, "strategy": c.strategy, "why": why})
    return out


_EVENT_DAY = ("FOMC", "CPI", "jobs report", "custom event")


def _explain(sg: dict, strategy: str) -> str:
    """Turn a logged buy outcome into plain words that name the filter that said no."""
    out, reason = sg.get("outcome") or "", (sg.get("reason") or "").strip()
    if out == "filtered":
        return f"the {strategy} strategy's own entry rule said no: {reason or 'no detail logged'}"
    if out.startswith("blocked by market regime"):
        return (f"{out} (the 50-day filter: no bot buys while BTC is under its 50-day average; "
                "[regime] in config.toml)")
    if out.startswith("blocked by market conditions"):
        if any(k in out for k in _EVENT_DAY):
            return (f"{out} (news-day filter: no bot buys for that whole New York calendar day; "
                    "[signals] macro in config.toml)")
        return f"{out} ([signals] in config.toml)"
    return out


def _who(reason: str) -> str:
    """Who placed a trade: you (Trade tab), the coach (Trade tab, on autopilot) or the strategy."""
    from .coach import COACH_TAG, PRACTICE_TAG
    if not reason.startswith(QUICK):
        return "strategy"
    if COACH_TAG in reason[:24]:
        return "practice" if PRACTICE_TAG in reason else "coach"
    return "you"


def _order_view(o: dict | None, side: str) -> dict | None:
    if not o or not o.get("manual"):
        return {"side": side, "bot": True, "limit": o["limit"], "qty": o["qty"]} if o else None
    return {"side": side, "bot": False, "limit": o["limit"], "qty": o["qty"],
            "expires_in_min": max(0, round((o["expires"] - time.time()) / 60))}


def board(engine, key: str | None = None) -> dict:
    """Everything the Trade tab shows: coin list, the picked coin's price / chart / position / orders, recent fills."""
    cs = coins(engine)
    if not cs:
        return {"coins": [], "mode": engine.ex.mode}
    s = engine.cfg.symbol(key) if key else None
    if s is None or not is_crypto(s.market):
        s = next((c for c in cs if engine.store.position(c.key)), cs[0])
    fx = _usd(engine, s)
    price = _price(engine, s)
    chart = _chart(engine, s)
    pos = engine.store.position(s.key)
    taker = engine.cfg.fee_rate(s.market)
    maker = engine.cfg.maker_fee_rate(s.market)
    cash_usd = engine.ex.cash_krw(s.market) / fx
    position = None
    if pos:
        px = price or pos.avg_price
        position = {"qty": pos.qty, "avg": pos.avg_price, "value_usd": pos.qty * px,
                    "pnl_usd": pos.qty * (px - pos.avg_price), "pnl_pct": (px / pos.avg_price - 1) * 100,
                    "stop": pos.stop, "target": pos.target, "manual": engine.is_manual(s.key),
                    "who": ("practice" if (engine.store.get(f"coach:open:{s.key}") or {}).get("practice") else
                            (engine.store.get(f"coach:open:{s.key}") or {}).get("who"))
                    or ("you" if engine.is_manual(s.key) else "strategy")}
    orders = [o for o in (_order_view(engine.pending_order(s.key), "buy"),
                          _order_view(engine.pending_sell(s.key), "sell")) if o]
    fills = []
    keys = {c.key for c in cs}
    results = usd_results(engine.store.all_trades())   # in dollars, without the exchange rate's move
    for t in engine.store.trades(300):
        if t.get("key") in keys or (t.get("reason") or "").startswith(QUICK):
            fx_t = (t["value_krw"] / (t["qty"] * t["price"])) if t["qty"] and t["price"] else fx
            fills.append({"ts": t["ts"], "symbol": t["symbol"], "side": t["side"], "qty": t["qty"],
                          "price": t["price"], "usd": t["qty"] * t["price"], "fee_usd": t["fee_krw"] / fx_t,
                          "pnl_usd": (results[t["id"]]["net"] if t["id"] in results else
                                      None if t["pnl_krw"] is None else t["pnl_krw"] / fx_t), "mode": t["mode"],
                          "reason": t["reason"], "who": _who(t.get("reason") or "")})
            if len(fills) >= 20:
                break
    held = {p.key for p in engine.store.positions()}
    return {
        "mode": engine.ex.mode, "enabled": engine.ex.mode == "paper", "killed": bool(engine.store.get("killed")),
        "coins": [{"key": c.key, "symbol": c.symbol, "price": engine.last_prices.get(c.key),
                   "held": c.key in held} for c in cs],
        "key": s.key, "symbol": s.symbol, "base": s.symbol.split("-")[0], "price": price,
        "chart": chart, "cash_usd": cash_usd, "position": position, "orders": orders,
        "fees": {"taker_pct": taker * 100, "maker_pct": None if maker is None else maker * 100},
        "limit_ok": bool(getattr(engine.ex, "maker_supported", lambda _s: False)(s)),
        "min_usd": engine.cfg.risk.min_order_krw / fx, "presets": [25, 50, 75, 100],
        "default_stop_pct": DEFAULT_STOP_PCT, "limit_hours": LIMIT_HOURS, "fills": fills,
        "quiet": [] if fills else _why_quiet(engine, cs),
    }


def buy(engine, key: str, usd: float, kind: str = "market", limit: float | None = None,
        stop_pct: float = DEFAULT_STOP_PCT, take_pct: float = 0.0, reason: str | None = None,
        expires_s: float | None = None) -> dict:
    _guard(engine)
    s = _sym(engine, key)
    if not (0.5 <= stop_pct <= 50):
        raise QuickTradeError("stop-loss must be between 0.5% and 50% below the buy price")
    if not (0 <= take_pct <= 500):
        raise QuickTradeError("take-profit must be between 0% (off) and 500%")
    with engine.lock:
        price = _price(engine, s)
        if not price:
            raise QuickTradeError(f"no live price for {s.symbol} yet, try again in a few seconds")
        fx = _usd(engine, s)
        cash_usd = engine.ex.cash_krw(s.market) / fx
        if not usd or usd <= 0:
            raise QuickTradeError("enter an amount")
        if usd > cash_usd * 1.0001:
            raise QuickTradeError(f"you have ${cash_usd:,.2f} of paper cash")
        usd = min(usd, cash_usd)
        if usd * fx < engine.cfg.risk.min_order_krw:
            raise QuickTradeError(f"the smallest order is ${engine.cfg.risk.min_order_krw / fx:,.2f}")
        pos = engine.store.position(s.key)
        if engine.pending_order(s.key):
            raise QuickTradeError(f"a limit buy for {s.symbol} is already waiting: cancel it first")
        reason = reason or f"{QUICK}: {kind} buy ${usd:,.2f}"
        if kind == "limit":
            if not limit or limit <= 0:
                raise QuickTradeError("enter a limit price")
            if limit >= price:
                raise QuickTradeError(f"a limit buy must be below the price now ({_fmt(price)}); "
                                      "use Market to buy right away")
            if pos:
                raise QuickTradeError("limit buys are for coins you don't hold yet; use Market to add to it")
            if not getattr(engine.ex, "maker_supported", lambda _s: False)(s):
                raise QuickTradeError("limit orders aren't set up for this exchange")
            fee = engine.cfg.maker_fee_rate(s.market) or engine.cfg.fee_rate(s.market)
            qty = round_qty(usd / (limit * (1 + fee)), s.market)
            now = time.time()
            order = {"qty": qty, "limit": limit, "price": limit, "placed": now,
                     "expires": now + (expires_s or LIMIT_HOURS * 3600),
                     "bar_id": "", "reason": reason + f" at {_fmt(limit)}", "atr": 0.0, "snapshot": {},
                     "stop_dist": limit * stop_pct / 100, "target_dist": limit * take_pct / 100,
                     "ai_decision": "manual", "ai_reason": "", "manual": True}
            engine._submit_maker(s, "buy", order, fx)
            engine.store.event(f"{s.symbol}: quick-trade limit buy {qty:g} @ {_fmt(limit)} placed "
                               f"(rests up to {round((order['expires'] - now) / 60)} min)")
            return {"ok": True, "message": f"Limit buy placed: {qty:g} {s.symbol} at {_fmt(limit)}"}
        if kind != "market":
            raise QuickTradeError("order type must be market or limit")
        qty = round_qty(usd / (price * (1 + SLIPPAGE) * (1 + engine.cfg.fee_rate(s.market))), s.market)
        if qty <= 0:
            raise QuickTradeError("amount too small")
        if pos:
            fill = engine.orders.submit(s, "buy", qty, price, fx, kind="manual_add", reason=reason)
        else:
            fill = engine.orders.submit(s, "buy", qty, price, fx, kind="entry", bar_id="", reason=reason, atr=0.0,
                                        snapshot={}, stop_dist=price * stop_pct / 100,
                                        target_dist=price * take_pct / 100, ai_decision="manual", ai_reason="",
                                        manual=True)
        if not fill.ok:
            raise QuickTradeError(f"buy failed: {fill.message}")
        return {"ok": True, "message": f"Bought {fill.qty:g} {s.symbol} at {_fmt(fill.price)}"}


def sell(engine, key: str, pct: float, kind: str = "market", limit: float | None = None,
         reason: str | None = None) -> dict:
    _guard(engine)
    s = _sym(engine, key)
    if not (0 < pct <= 100):
        raise QuickTradeError("pick how much to sell (1–100%)")
    with engine.lock:
        pos = engine.store.position(s.key)
        if not pos:
            raise QuickTradeError(f"you don't hold any {s.symbol}")
        price = _price(engine, s)
        if not price:
            raise QuickTradeError(f"no live price for {s.symbol} yet, try again in a few seconds")
        fx = _usd(engine, s)
        qty = pos.qty if pct >= 100 else round_qty(pos.qty * pct / 100, s.market)
        if pct < 100 and (pos.qty - qty) * price * fx < engine.cfg.risk.min_order_krw:
            qty = pos.qty   # don't leave dust that is too small to ever sell
        if qty <= 0 or (qty < pos.qty and qty * price * fx < engine.cfg.risk.min_order_krw):
            raise QuickTradeError(f"the smallest order is ${engine.cfg.risk.min_order_krw / fx:,.2f}")
        reason = reason or f"{QUICK}: {kind} sell {pct:g}%"
        if kind == "limit":
            if not limit or limit <= 0:
                raise QuickTradeError("enter a limit price")
            if limit <= price:
                raise QuickTradeError(f"a limit sell must be above the price now ({_fmt(price)}); "
                                      "use Market to sell right away")
            if engine.pending_sell(s.key):
                raise QuickTradeError(f"a sell order for {s.symbol} is already waiting: cancel it first")
            if not getattr(engine.ex, "maker_supported", lambda _s: False)(s):
                raise QuickTradeError("limit orders aren't set up for this exchange")
            now = time.time()
            engine._submit_maker(s, "sell", {"qty": qty, "limit": limit, "price": limit, "placed": now,
                                             "expires": now + LIMIT_HOURS * 3600,
                                             "reason": reason + f" at {_fmt(limit)}", "manual": True}, fx)
            engine.store.event(f"{s.symbol}: quick-trade limit sell {qty:g} @ {_fmt(limit)} placed "
                               f"(rests up to {LIMIT_HOURS} h)")
            return {"ok": True, "message": f"Limit sell placed: {qty:g} {s.symbol} at {_fmt(limit)}"}
        if kind != "market":
            raise QuickTradeError("order type must be market or limit")
        ok = engine._sell(s, pos, price, fx, reason, qty=None if qty >= pos.qty else qty)
        if not ok:
            raise QuickTradeError("sell failed, check Events on the Insights tab")
        return {"ok": True, "message": f"Sold {qty:g} {s.symbol} at about {_fmt(price)}"}


def cancel(engine, key: str, side: str) -> dict:
    s = _sym(engine, key)
    with engine.lock:
        if side == "buy":
            o = engine.pending_order(s.key)
            if not o:
                raise QuickTradeError("no limit buy is waiting")
            if not o.get("manual"):
                raise QuickTradeError("that limit buy was placed by the bot; it cancels itself if not filled")
            engine._check_maker(s, _price(engine, s) or o["limit"], _usd(engine, s), cancel=True)
        elif side == "sell":
            o, pos = engine.pending_sell(s.key), engine.store.position(s.key)
            if not o or not pos:
                raise QuickTradeError("no limit sell is waiting")
            if not o.get("manual"):
                raise QuickTradeError("that limit sell was placed by the bot")
            engine._cancel_maker_sell(s, pos, _usd(engine, s))
            engine.store.event(f"{s.symbol}: quick-trade limit sell cancelled")
        else:
            raise QuickTradeError("side must be buy or sell")
    return {"ok": True, "message": "Order cancelled"}
