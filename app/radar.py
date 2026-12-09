"""Trade radar: for every coin on the watchlist, how close the bot is to buying it, and what stands in the way.

The bot can go hours or days without a trade. That is by design (slow rules, high Coinbase fees), but from the
outside it looks broken. The radar replays each strategy's buy rules on the latest closed candles and reports
every rule as a check that passes or not, with the price that would trigger a buy where there is one, plus the
gates the engine applies on top (pause, 50-day market regime, market-condition filters).

It only reads: same candles and caches the engine uses, no orders, no extra Claude calls.
"""
from __future__ import annotations

import math
import re
import time
from threading import Lock

from .strategies import AutoSwitch, Confluence, DipBuy, Minute, TrendRSI, VolBreakout, _num

_CACHE: dict = {}
_LOCK = Lock()
TTL = 20.0  # seconds; the dashboard polls every 10 s


def _ok(v) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def _chk(label: str, ok: bool, now: str = "", need: str = "", hint: str = "") -> dict:
    return {"label": label, "ok": bool(ok), "now": now, "need": need, "hint": hint}


def _f(v: float, d: int = 0) -> str:
    return "—" if not _ok(v) else f"{v:,.{d}f}"


def _px(v: float) -> str:
    if not _ok(v):
        return "—"
    return f"{v:,.2f}" if v >= 1 else f"{v:,.5f}"


def _gap(level: float, price: float) -> float | None:
    """How far the price must move (in %) to reach `level`. Positive = must rise."""
    if not (_ok(level) and _ok(price)) or price <= 0:
        return None
    return round((level / price - 1) * 100, 2)


# ── per-strategy buy checklists ───────────────────────────────────────────────────────────────────────

def _confluence(st: Confluence, p, price: float) -> tuple[list, float | None]:
    r = p.row(len(p) - 1)
    up = set(st.votes(r))
    checks = [
        _chk("Up over the last week", "7d momentum" in up, f"{_num(r['mom_s']) * 100:+.1f}%", "above 0%"),
        _chk("Up over the last month", "30d momentum" in up, f"{_num(r['mom_l']) * 100:+.1f}%", "above 0%"),
        _chk("Above its trend line", "above trend line" in up, _px(r["close"]), f"above {_px(r['ema_slow'])}",
             f"{st.trend_ema}-candle average"),
        _chk("Short trend above long trend", "EMAs stacked" in up, _px(r["ema_fast"]), f"above {_px(r['ema_slow'])}"),
        _chk("More buying than selling", "buying volume" in up, "buyers" if r["flow"] > 0 else "sellers",
             "buyers", "volume on up candles vs down candles, last week"),
    ]
    hh = _num(r["hh"])
    checks.append(_chk("Breaks its 1-week high", r["close"] > hh, _px(r["close"]), f"close above {_px(hh)}",
                       "the trigger: a fresh breakout"))
    return checks, hh


def _minute(st: Minute, p, price: float) -> tuple[list, float | None]:
    r = p.row(len(p) - 1)
    hh = _num(r["hh"])
    span = f"{st.breakout // 60}-hour" if st.breakout % 60 == 0 else f"{st.breakout}-minute"
    stack = r["ema_fast"] > r["ema_slow"] > _num(r["long_ma"])
    checks = [
        _chk("Last 4 hours trending up", stack, "rising" if stack else "not rising", "20 > 60 > 240-min averages"),
        _chk("Not overbought", r["rsi"] < st.rsi_max, f"RSI {_f(r['rsi'])}", f"under {st.rsi_max:g}"),
        _chk(f"Breaks its {span} high", r["close"] > hh, _px(r["close"]), f"close above {_px(hh)}", "the trigger"),
    ]
    return checks, hh


def _trend(st: TrendRSI, p, price: float) -> tuple[list, float | None]:
    i = len(p) - 1
    r, prev = p.row(i), p.row(i - 1)
    uptrend = r["ema_fast"] > r["ema_slow"] and r["close"] > r["ema_slow"]
    checks = [_chk("In an uptrend", uptrend, _px(r["ema_fast"]), f"above {_px(r['ema_slow'])}", "fast vs slow average")]
    level = None
    if st.long_ma:
        level = _num(r["long_ma"])
        checks.append(_chk("Above its long-term average", r["close"] > level, _px(r["close"]), f"above {_px(level)}",
                           f"{st.long_ma}-candle average"))
    if st.adx_min:
        checks.append(_chk("Trend is strong", _num(r["adx"]) >= st.adx_min, f"ADX {_f(r['adx'])}", f"{st.adx_min:g}+"))
    checks.append(_chk("Not overbought", r["rsi"] < st.rsi_max, f"RSI {_f(r['rsi'])}", f"under {st.rsi_max:g}"))
    cross = prev["ema_fast"] <= prev["ema_slow"] and r["ema_fast"] > r["ema_slow"]
    bounce = prev["rsi"] < 40 <= r["rsi"]
    checks.append(_chk("Fresh trigger", cross or bounce, "averages crossed" if cross else "RSI bounced" if bounce else "waiting",
                       "averages cross up, or RSI bounces back over 40"))
    return checks, level


def _dip(st: DipBuy, p, price: float) -> tuple[list, float | None]:
    r = p.row(len(p) - 1)
    level = _num(r["long_ma"]) if st.long_ma else None
    checks = []
    if st.long_ma:
        checks.append(_chk("Still above its long-term average", r["close"] > level, _px(r["close"]), f"above {_px(level)}",
                           "so it is a dip, not a collapse"))
    checks.append(_chk("Sharp short drop", _num(r["rsi_fast"]) < st.rsi_entry, f"RSI({st.rsi_len}) {_f(r['rsi_fast'])}",
                       f"under {st.rsi_entry:g}", "the trigger"))
    return checks, level


def _breakout(st: VolBreakout, p, price: float) -> tuple[list, float | None]:
    i = len(p) - 1
    today, yday = p.row(i), p.row(i - 1)
    trig = float(today["open"]) + st.k * float(yday["high"] - yday["low"])
    checks = [
        _chk("Closed above its average last candle", yday["close"] > yday["ema_fast"], _px(yday["close"]),
             f"above {_px(yday['ema_fast'])}"),
        _chk("Jumps past today's range", price >= trig, _px(price), f"reach {_px(trig)}", "the trigger"),
    ]
    return checks, trig


def _auto(st: AutoSwitch, p, price: float) -> tuple[list, float | None, str]:
    adx_now = _num(p.trend.row(len(p) - 1)["adx"])
    if _ok(adx_now) and adx_now >= st.adx_switch:
        c, lvl = _trend(st.trend, p.trend, price)
        return c, lvl, f"trend mode (ADX {adx_now:.0f})"
    c, lvl = _dip(st.dip, p.dip, price)
    return c, lvl, f"dip mode (ADX {_f(adx_now)})"


def _checklist(strat, df, price: float) -> tuple[list, float | None, str]:
    p = strat.prepare(df)
    if isinstance(strat, Confluence):
        return (*_confluence(strat, p, price), "")
    if isinstance(strat, Minute):
        return (*_minute(strat, p, price), "")
    if isinstance(strat, TrendRSI):
        return (*_trend(strat, p, price), "")
    if isinstance(strat, DipBuy):
        return (*_dip(strat, p, price), "")
    if isinstance(strat, VolBreakout):
        return (*_breakout(strat, p, price), "")
    if isinstance(strat, AutoSwitch):
        return _auto(strat, p, price)
    return [], None, ""


# ── gates the engine applies after a strategy says BUY ───────────────────────────────────────────────

_REGIME_NUMS = re.compile(r"\(([\d,.]+) vs ([\d,.]+)\)")


def _regime_gate(engine, s, strat) -> dict | None:
    if not getattr(strat, "use_regime", True) or s.inverse:
        return None
    ok, why = engine.data.regime(s.market)
    g = {"label": "Market regime", "ok": bool(ok), "detail": why, "gap_pct": None}
    m = _REGIME_NUMS.search(why or "")
    if m and not ok:
        close, avg = (float(x.replace(",", "")) for x in m.groups())
        g["gap_pct"] = _gap(avg, close)
        bench = getattr(engine.cfg.regime, s.market, "the benchmark")
        g["detail"] = (f"{bench} must climb back above its {engine.cfg.regime.ma}-day average: "
                       f"{_px(close)} now, needs {_px(avg)}")
    return g


def _gates(engine, s, strat) -> list[dict]:
    gates = []
    if engine.paused or engine.store.get("killed", False):
        gates.append({"label": "Auto trade is off", "ok": False, "detail": "Turn Auto trade on (Overview or Trade tab) to trade again.",
                      "gap_pct": None})
    try:
        g = _regime_gate(engine, s, strat)
        if g:
            gates.append(g)
    except Exception as ex:  # noqa: BLE001 — a data hiccup should not break the page
        gates.append({"label": "Market regime", "ok": True, "detail": f"couldn't check: {ex}", "gap_pct": None})
    try:
        blocks = [d for d in engine.signals.check(s.market, s.symbol) if d.action == "block"]
    except Exception:  # noqa: BLE001
        blocks = []
    gates.append({"label": "Market conditions", "ok": not blocks,
                  "detail": "; ".join(d.reason for d in blocks) or "no filter is blocking buys", "gap_pct": None})
    return gates


# ── public ────────────────────────────────────────────────────────────────────────────────────────────

def symbol_radar(engine, s) -> dict:
    out = {"key": s.key, "symbol": s.symbol, "market": s.market, "strategy": s.strategy, "interval": s.interval,
           "enabled": s.enabled, "price": engine.last_prices.get(s.key), "checks": [], "gates": [],
           "trigger": None, "trigger_gap_pct": None, "mode": "", "status": "watching", "score": 0.0, "say": ""}
    pos = engine.store.position(s.key)
    if not s.enabled and not pos:
        out.update(status="off", say="Turned off in the watchlist.")
        return out
    strat = engine.strategies.get(s.key)
    try:
        candles, forming = engine.data.candles(s, max(engine.cfg.history_bars, strat.min_bars + 5))
        df = candles if strat.uses_forming_bar or not forming else candles.iloc[:-1]
        price = out["price"] or engine.data.price(s)
        out["price"] = price
    except Exception as ex:  # noqa: BLE001
        out.update(status="error", say=f"Couldn't load prices: {ex}")
        return out

    if pos:
        stop_gap = _gap(pos.stop, price)
        tgt = _gap(pos.target, price) if pos.target > 0 else None
        out.update(status="holding", score=1.0, trigger=pos.stop, trigger_gap_pct=stop_gap,
                   say=f"Holding since {_px(pos.avg_price)} ({(price / pos.avg_price - 1) * 100:+.1f}%). "
                       f"Stop at {_px(pos.stop)}" + (f" ({stop_gap:+.1f}%)" if stop_gap is not None else "")
                       + (f", target {_px(pos.target)} ({tgt:+.1f}%)" if tgt is not None else "") + ".")
        sell = engine.pending_sell(s.key) if hasattr(engine, "pending_sell") else None
        if sell:
            mins = max(0, round((sell["expires"] - time.time()) / 60))
            out["sell_order"] = {"limit": sell["limit"], "minutes_left": mins}
            out["say"] += (f" Selling: limit sell waiting at {_px(sell['limit'])} for {mins} more min "
                           "(maker fee); if it doesn't fill, it sells at the market.")
        return out

    order = engine.pending_order(s.key) if hasattr(engine, "pending_order") else None
    if order:
        mins = max(0, round((order["expires"] - time.time()) / 60))
        gap = _gap(order["limit"], price)
        out.update(status="ready", score=1.0, trigger=order["limit"], trigger_gap_pct=gap,
                   order={"limit": order["limit"], "minutes_left": mins},
                   say=f"Limit buy waiting at {_px(order['limit'])}"
                       + (f" ({gap:+.2f}%)" if gap is not None else "")
                       + f" for {mins} more min. It fills at the lower maker fee if the price dips to it; "
                         "if not, the order is cancelled and this trade is skipped.")
        return out

    if len(df) < strat.min_bars:
        out.update(status="warming", score=len(df) / strat.min_bars,
                   say=f"Collecting history: {len(df)} of {strat.min_bars} candles.")
        return out

    checks, level, mode = _checklist(strat, df, price)
    gates = _gates(engine, s, strat)
    n_ok = sum(c["ok"] for c in checks)
    out.update(checks=checks, gates=gates, mode=mode, score=round(n_ok / len(checks), 3) if checks else 0.0)
    if _ok(level):
        out["trigger"], out["trigger_gap_pct"] = level, _gap(level, price)

    blocked = [g for g in gates if not g["ok"]]
    missing = [c["label"].lower() for c in checks if not c["ok"]]
    if not missing and not blocked:
        out.update(status="ready", say="Every rule passes: it buys at the next check.")
    elif not missing:
        out.update(status="blocked", say=f"The rules say buy, but {blocked[0]['label'].lower()} blocks it.")
    else:
        out["status"] = "blocked" if blocked else "watching"
        wait = ", ".join(missing[:2]) + (f" and {len(missing) - 2} more" if len(missing) > 2 else "")
        say = f"{n_ok} of {len(checks)} rules pass. Waiting for: {wait}."
        g = out["trigger_gap_pct"]
        if g is not None and g > 0 and any("high" in c["label"] or "range" in c["label"] for c in checks if not c["ok"]):
            say += f" Breakout price {_px(level)} is {g:.1f}% above now."
        out["say"] = say
    return out


def radar(engine) -> dict:
    with _LOCK:
        hit = _CACHE.get("r")
        if hit and time.time() - hit[0] < TTL:
            return hit[1]
    rows = []
    for s in engine.cfg.symbols:
        try:
            rows.append(symbol_radar(engine, s))
        except Exception as ex:  # noqa: BLE001
            rows.append({"key": s.key, "symbol": s.symbol, "market": s.market, "strategy": s.strategy,
                         "interval": s.interval, "enabled": s.enabled, "status": "error", "score": 0.0,
                         "checks": [], "gates": [], "say": f"radar error: {ex}"})
    live = [r for r in rows if r["status"] not in ("off", "error", "holding")]
    closest = max(live, key=lambda r: (r["status"] != "blocked", r["score"]), default=None)
    common = None  # one gate blocking every coin (the usual reason nothing trades)
    if live:
        shared = None
        for r in live:
            names = {g["label"] for g in r.get("gates", []) if not g["ok"]}
            shared = names if shared is None else shared & names
        if shared:
            label = sorted(shared)[0]
            hits = [g for r in live for g in r["gates"] if g["label"] == label]
            common = dict(hits[0])
            if len({g["detail"] for g in hits}) > 1:  # e.g. crypto and stocks each below their own benchmark
                common.update(detail="it blocks every market on the watchlist", gap_pct=None)
    res = {"symbols": rows, "closest": closest["key"] if closest else None, "common_block": common,
           "ts": time.time()}
    with _LOCK:
        _CACHE["r"] = (time.time(), res)
    return res


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
