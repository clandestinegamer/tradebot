"""Strategy showdown: replay every strategy on your own coins, with and without Coinbase's fees.

The question behind it is always "which strategy should my coins use, and can any of them win 90% of the
time?". This answers it with the bot's own backtester (the same entry, exit and stop rules the live bot uses):
for each enabled crypto symbol it loads about six months of candles once, then runs every strategy twice,
once with the real fee on every buy and sell and once with no fee at all. The gap between the two runs is
what fees cost, and it is usually the whole story.

Results are summed over the coins (each coin trades its own slice of the account, like the live bot) and shown
in dollars on the paper account. Runs in a background thread; the result is kept for 6 hours.
It only reads candles: no orders, no Claude calls.
"""
from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import datetime, timezone

from .backtest import MakerSim, regime_by_date, run_backtest
from .config import SymbolCfg, is_crypto

# Strategies that run on the coin's own candles. "minute" needs 1-minute candles, so it is reported from its
# own study instead (docs/minute-strategy.md) rather than replayed here.
LAB_STRATEGIES = ["confluence", "trend_rsi", "auto", "dip_buy", "vol_breakout"]
BARS = 4400            # about 6 months of hourly candles
TTL = 6 * 3600         # seconds a finished showdown is reused
CURVE_POINTS = 60      # points per equity curve sent to the dashboard
KEY = "lab:showdown"

_lock = threading.Lock()
_thread: threading.Thread | None = None


def _thin(curve: list[float], n: int = CURVE_POINTS) -> list[float]:
    if len(curve) <= n:
        return [round(v, 2) for v in curve]
    step = (len(curve) - 1) / (n - 1)
    return [round(curve[round(i * step)], 2) for i in range(n)]


def _symbols(engine) -> list[SymbolCfg]:
    return [s for s in engine.cfg.symbols if s.enabled and is_crypto(s.market) and not engine.paused_reason(s)]


def _regime(engine, s: SymbolCfg, bars: int):
    cfg = engine.cfg.regime
    if not cfg.enabled:
        return None
    bench = SymbolCfg(getattr(cfg, s.market), s.market, "day", exchange=cfg.kis_us_exchange)
    days = max(bars // 24 + cfg.ma + 10, cfg.ma + 50)
    return regime_by_date(engine.history(bench, days), cfg.ma)


def _combine(runs: list[dict], account_usd: float, start_cash: float) -> dict:
    """Sum one strategy's per-coin runs into account-level numbers."""
    trades = [t for r in runs for t in r["log"]]
    wins = sum(1 for t in trades if t["pnl"] > 0)
    ret = sum(r["return_pct"] for r in runs)
    worst = min((r["max_drawdown_pct"] for r in runs), default=0.0)
    n = max((len(r["curve"]) for r in runs), default=0)
    curve = [0.0] * n
    for r in runs:      # each coin's gain in % of its own sim account, aligned at the end
        c = r["curve"]
        off = n - len(c)
        for i, v in enumerate(c):
            curve[off + i] += (v / start_cash - 1) * 100
    return {"trades": len(trades), "wins": wins,
            "win_rate": round(wins / len(trades) * 100, 1) if trades else None,
            "return_pct": round(ret, 3), "usd": round(ret / 100 * account_usd, 2),
            "worst_dip_pct": round(worst, 2),
            "curve_usd": [round(v / 100 * account_usd, 3) for v in _thin(curve)]}


def compute(engine, bars: int = BARS) -> dict:
    cfg = engine.cfg
    syms = _symbols(engine)
    usdkrw = engine._usdkrw()
    start_krw = engine.store.get("start_equity") or cfg.starting_cash_krw
    account_usd = start_krw / usdkrw if usdkrw else start_krw
    coins, per = [], {k: {"fee": [], "free": [], "maker": []} for k in LAB_STRATEGIES}
    hold, fee_pct, maker_pct = [], None, None
    for s in syms:
        s_run = replace(s, interval="60m") if s.interval == "1m" else s
        try:
            df = engine.history(s_run, bars)
            regime = _regime(engine, s_run, bars)
        except Exception as ex:
            coins.append({"symbol": s.symbol, "error": str(ex)[:160]})
            continue
        fx = engine.data.fx(s)
        fee = cfg.fee_rate(s.market)
        fee_pct = fee * 100
        mfee = cfg.maker_fee_rate(s.market) if cfg.execution.maker_orders else None
        maker = (MakerSim(mfee, cfg.execution.maker_offset_pct / 100, exits=cfg.execution.maker_exits)
                 if mfee is not None else None)
        if maker:
            maker_pct = mfee * 100
        coin = {"symbol": s.symbol, "market": s.market, "interval": s_run.interval, "strategy": s.strategy,
                "bars": len(df), "from": str(df.index[0])[:10] if len(df) else None,
                "to": str(df.index[-1])[:10] if len(df) else None, "results": {}}
        for name in LAB_STRATEGIES:
            runs = [("fee", fee, None), ("free", 0.0, None)] + ([("maker", fee, maker)] if maker else [])
            for tag, rate, mk in runs:
                r = run_backtest(df, name, s.market, cfg.risk, rate, fx, cfg.starting_cash_krw,
                                 None, regime, keep_curve=True, maker=mk)
                per[name][tag].append(r)
                if tag == "fee":
                    coin["results"][name] = {"trades": r["trades"], "win_rate": round(r["win_rate"], 1),
                                             "return_pct": round(r["return_pct"], 3)}
            if name == LAB_STRATEGIES[0]:
                hold.append(per[name]["fee"][-1]["hold_same_size_pct"])
        coins.append(coin)

    in_use: dict[str, list[str]] = {}
    for s in syms:
        in_use.setdefault(s.strategy, []).append(s.symbol)
    rows = []
    for name in LAB_STRATEGIES:
        if not per[name]["fee"]:
            continue
        a = _combine(per[name]["fee"], account_usd, cfg.starting_cash_krw)
        b = _combine(per[name]["free"], account_usd, cfg.starting_cash_krw)
        row = {"strategy": name, "after_fees": a, "no_fees": b,
               "fees_cost_usd": round(b["usd"] - a["usd"], 2), "in_use": in_use.get(name, [])}
        if per[name]["maker"]:   # same rules, buys as resting limit orders (maker fee; unfilled = missed)
            m = _combine(per[name]["maker"], account_usd, cfg.starting_cash_krw)
            m["missed"] = sum(r.get("maker_missed", 0) for r in per[name]["maker"])
            row["limit_orders"] = m
        rows.append(row)
    rows.sort(key=lambda r: r["after_fees"]["usd"], reverse=True)
    hold_pct = sum(hold)
    ok = [c for c in coins if "results" in c]
    return {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "account_usd": round(account_usd, 2), "fee_pct": fee_pct, "maker_fee_pct": maker_pct, "bars": bars,
        "maker_orders": bool(cfg.execution.maker_orders),
        "maker_exits": bool(cfg.execution.maker_orders and cfg.execution.maker_exits),
        "regime": bool(cfg.regime.enabled),
        "from": min((c["from"] for c in ok if c["from"]), default=None),
        "to": max((c["to"] for c in ok if c["to"]), default=None),
        "coins": coins, "strategies": rows,
        "hold": {"return_pct": round(float(hold_pct), 3), "usd": round(float(hold_pct) / 100 * account_usd, 2)},
        "in_use": in_use,
        "minute_note": "60-second check needs 1-minute candles, so it isn't replayed here. In its own test "
                       "(BTC, Jan 2025 to Dec 2026) it lost about 19% a year after Coinbase fees.",
    }


def _run(engine) -> None:
    try:
        res = compute(engine)
    except Exception as ex:  # keep the last good result, report the error next to it
        res = {**(engine.store.get(KEY) or {}), "error": str(ex)[:200],
               "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    engine.store.set(KEY, {**res, "epoch": time.time()})


def start(engine) -> bool:
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return False
        _thread = threading.Thread(target=_run, args=(engine,), daemon=True, name="lab")
        _thread.start()
        return True


def running() -> bool:
    return bool(_thread and _thread.is_alive())


def showdown(engine) -> dict:
    """Last finished showdown; starts a fresh one in the background when there is none or it is stale."""
    res = engine.store.get(KEY)
    if not res or time.time() - res.get("epoch", 0) > TTL:
        start(engine)
    return {**(res or {}), "running": running()}
