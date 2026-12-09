"""Trade coach: the bot studies trades (yours, its own, and years of replayed history), learns which setups
pay after Coinbase's fees, and can trade a coin for you from the Trade tab with what it learned.

Three parts:

1. A notebook. Every crypto buy (a tap on the Trade tab, the strategy, or the coach itself) is saved with the
   setup it was bought in: trend, RSI, 24 h move, where the price sat in its 7-day range. When the position is
   fully sold the profit after both fees is added. That is the bot's own record of what worked.

2. A study. Your handful of paper trades is far too few to learn from, so the coach also replays about six
   months of hourly candles for your watchlist coins. For each setup it "buys" every time the setup shows up,
   the way the Trade tab would (market order, the real fee on both sides, never two at once), and sells it
   three different ways (STYLES): a quick flip (+3 % target, 15 % stop: the high-win-rate way), a swing
   (+10 % / 5 %) and a runner (+25 % / 10 %). It learns on the older two thirds and then checks on the
   newest third it hasn't seen. A setup only counts as learned when it made money after fees in both halves
   with enough trades in each (MIN_LEARN / MIN_CHECK). Anything else is shown, but the coach won't trade it.
   Your own trades can veto a setup (10+ real trades losing money after fees), never unlock one.

3. Autopilot. Per coin, off by default, paper only. Once per closed hourly candle the coach looks at the coin;
   if a learned setup is showing it buys through the Trade tab's own order path (quicktrade.buy) with the
   learned style's stop and take-profit and a preset share of your cash, so the trade appears, and can be closed, on the
   Trade tab like one of yours. It sells after the style's time limit if neither level was hit. The strategy leaves it alone.

4. Keeps learning. Every 4 hours (from the engine's own loop) a new round runs on the newest candles: the
   three styles again, plus a fresh batch of exit plans from a wide grid (targets 1.5-25 %, stops 3-40 %,
   1 to 30 days), plus the best plans so far re-tested. The Trade tab tracks the road to 90 %: the best win
   rate among combinations that pass the after-fee walk-forward test, next to the best win rate of any kind.
   The test is never loosened to get there.

About win rate: the study shows each setup's win rate next to the break-even win rate its stop/target/fees
need. A 90 % win rate is only possible with a target much closer than the stop, and then one stop wipes out
many wins: what matters is profit after fees, so that's what a setup is judged on.
"""
from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .config import is_crypto
from .indicators import rsi, sma

STOP_PCT = 5.0          # the Trade tab's default stop-loss (the "swing" style)
TAKE_PCT = 10.0
MAX_HOLD_H = 168        # sell after 7 days if neither level was hit
# Ways of trading the coach studies. Each is an exit plan used after a buy. "flip" is the high-win-rate style:
# a small target with a wide stop wins most trades, but one stop costs as much as five wins, so its profit
# after fees is what decides it, not its win rate.
STYLES = {
    "flip":   {"label": "Quick flip", "stop_pct": 15.0, "take_pct": 3.0, "max_hold_h": 168,
               "blurb": "small +3% target, wide 15% stop: wins most trades"},
    "swing":  {"label": "Swing", "stop_pct": STOP_PCT, "take_pct": TAKE_PCT, "max_hold_h": MAX_HOLD_H,
               "blurb": "+10% target, 5% stop (the Trade tab's default stop)"},
    "runner": {"label": "Runner", "stop_pct": 10.0, "take_pct": 25.0, "max_hold_h": 336,
               "blurb": "+25% target, 10% stop, up to 14 days: few big wins"},
}
BARS = 4400             # about 6 months of hourly candles, like the Lab
MIN_LEARN = 30          # trades a setup needs in the older two thirds…
MIN_CHECK = 12          # …and in the unseen newest third before the coach trades it
VETO_N = 10             # real trades on a setup that can veto it if they lost money
TTL = 4 * 3600         # a new study round (fresh candles, new exit plans) every 4 h
KEY = "coach:study"
LOG = "coach:log"       # closed trades with their setup (newest last, capped)
LOG_MAX = 400
AUTO = "coach:auto"     # {coin key: {"on": bool, "preset": 25}}
PRESETS = (10, 25, 50)
WHO_LABEL = {"you": "You", "coach": "Bot (Trade tab)", "strategy": "Bot (strategy)"}
COACH_TAG = "(bot)"     # in the order reason: "Quick trade (bot): …"

# Building blocks: each is one plain-English fact about the hourly chart at the moment of a buy.
TAGS = {
    "up": "Uptrend (price above its 7-day average, which is rising)",
    "down": "Downtrend (price under its 7-day average, which is falling)",
    "oversold": "RSI under 30 (sold hard)",
    "overbought": "RSI over 70 (bought hard)",
    "drop": "Fell 5%+ in 24 h",
    "pump": "Rose 5%+ in 24 h",
    "dip": "Down 2%+ in 24 h",
    "low": "Near its 7-day low",
    "high": "At its 7-day high (breakout)",
}
# Setups the coach studies: a set of tags that must all be true. "any" is the baseline: buying at a random hour.
SETUPS = [
    ("any", "Any hour (baseline)", ()),
    ("up", "Uptrend", ("up",)),
    ("down", "Downtrend", ("down",)),
    ("oversold", "Oversold", ("oversold",)),
    ("overbought", "Overbought", ("overbought",)),
    ("drop", "After a 5% drop", ("drop",)),
    ("pump", "After a 5% jump", ("pump",)),
    ("low", "Near the week's low", ("low",)),
    ("high", "Breakout to a 7-day high", ("high",)),
    ("up_dip", "Dip in an uptrend", ("up", "dip")),
    ("up_high", "Breakout in an uptrend", ("up", "high")),
    ("down_oversold", "Oversold in a downtrend", ("down", "oversold")),
    ("down_drop", "Falling knife (drop in a downtrend)", ("down", "drop")),
]
SETUP_LABEL = {sid: label for sid, label, _ in SETUPS}

# Keep learning: besides the three named styles, every study round also tries a fresh batch of exit plans from
# this grid (target × stop × time limit) and re-tests the best ones so far on the newest candles. Results pile up
# in EXPLORED, so the coach keeps widening what it has tried, round after round, without ever loosening the
# test: a plan still has to pay after fees on the older months and again on the unseen newest third.
GRID_TAKE = (1.5, 2, 3, 5, 8, 10, 15, 25)
GRID_STOP = (3, 5, 8, 10, 15, 20, 30, 40)
GRID_HOLD = (24, 72, 168, 336, 720)
ROUND_PLANS = 40        # new exit plans tried per round
RETEST = 8              # best plans so far re-tested on fresh candles each round
GOAL_WIN = 90.0
EXPLORED = "coach:explored"
PROGRESS = "coach:progress"


def _gid(take, stop, hold) -> str:
    return f"g{take:g}-{stop:g}-{hold}"


GRID = {_gid(tk, sp, h): {"label": f"+{tk:g}% / -{sp:g}% / {h // 24 if h >= 48 else h}{'d' if h >= 48 else 'h'}",
                          "take_pct": float(tk), "stop_pct": float(sp), "max_hold_h": h,
                          "blurb": f"+{tk:g}% target, {sp:g}% stop"}
        for tk in GRID_TAKE for sp in GRID_STOP for h in GRID_HOLD}


def plan(pid: str | None) -> dict:
    return STYLES.get(pid or "") or GRID.get(pid or "") or STYLES["swing"]

_lock = threading.Lock()
_thread: threading.Thread | None = None


# ── features ────────────────────────────────────────────────────────
def frame(df: pd.DataFrame) -> pd.DataFrame:
    """Per-bar tag columns for an hourly candle frame (open/high/low/close)."""
    c = df["close"].astype(float)
    ma7d, ma2d = sma(c, 168), sma(c, 48)
    r = rsi(c, 14)
    chg = c / c.shift(24) - 1
    lo, hi = df["low"].astype(float).rolling(168).min(), df["high"].astype(float).rolling(168).max()
    pos = (c - lo) / (hi - lo).replace(0, np.nan)
    out = pd.DataFrame(index=df.index)
    out["up"] = (c > ma7d) & (ma2d > ma7d)
    out["down"] = (c < ma7d) & (ma2d < ma7d)
    out["oversold"] = r < 30
    out["overbought"] = r > 70
    out["drop"] = chg <= -0.05
    out["pump"] = chg >= 0.05
    out["dip"] = chg <= -0.02
    out["low"] = pos <= 0.15
    out["high"] = c >= hi.shift(1)
    out["ready"] = ma7d.notna() & lo.notna() & r.notna() & chg.notna()
    out["rsi"], out["chg24"], out["range_pos"] = r, chg * 100, pos * 100
    return out


def describe(df: pd.DataFrame) -> dict:
    """The setup at the last candle in df: tags that are true, the numbers behind them, matching setups."""
    f = frame(df)
    if not len(f) or not bool(f["ready"].iloc[-1]):
        return {"tags": [], "setups": [], "ready": False}
    row = f.iloc[-1]
    tags = [t for t in TAGS if bool(row[t])]
    setups = [sid for sid, _, need in SETUPS if sid != "any" and all(t in tags for t in need)]
    num = lambda v: None if pd.isna(v) else round(float(v), 1)
    return {"ready": True, "tags": tags, "setups": setups, "rsi": num(row["rsi"]), "chg24": num(row["chg24"]),
            "range_pos": num(row["range_pos"]), "price": float(df["close"].iloc[-1])}


def _hourly(s):
    return s if s.interval == "60m" else replace(s, interval="60m")


def setup_now(engine, s) -> dict:
    """What the coach sees on the coin's hourly chart right now (last closed candle)."""
    try:
        df, forming = engine.data.candles(_hourly(s), 200)
        df = df.iloc[:-1] if forming else df
        return describe(df)
    except Exception as ex:
        return {"tags": [], "setups": [], "ready": False, "error": str(ex)[:120]}


# ── replay ──────────────────────────────────────────────────────────
def simulate(df: pd.DataFrame, mask: np.ndarray, fee: float, stop_pct: float = STOP_PCT,
             take_pct: float = TAKE_PCT, max_hold: int = MAX_HOLD_H) -> list[tuple[int, float]]:
    """Buy at the close of every bar where mask is true (one trade at a time). Returns (entry bar, net %)."""
    op, hi, lo, cl = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    out, i, n = [], 0, len(cl)
    while i < n - 1:
        if not mask[i]:
            i += 1
            continue
        entry = cl[i] * (1 + fee)                  # paid incl. the buy fee
        stop, take = cl[i] * (1 - stop_pct / 100), cl[i] * (1 + take_pct / 100) if take_pct > 0 else np.inf
        j, exit_px = i + 1, None
        while j < n:
            if lo[j] <= stop:                      # both in one candle: assume the stop came first
                exit_px = min(stop, op[j])           # a gap down fills below the stop
                break
            if hi[j] >= take:
                exit_px = take
                break
            if j - i >= max_hold:
                exit_px = cl[j]
                break
            j += 1
        if exit_px is None:                        # still open at the end of the data: not counted
            break
        out.append((i, (exit_px * (1 - fee) / entry - 1) * 100))
        i = j + 1
    return out


def _stats(pcts: list[float]) -> dict:
    n = len(pcts)
    wins = sum(1 for p in pcts if p > 0)
    return {"n": n, "wins": wins, "win_rate": round(wins / n * 100, 1) if n else None,
            "avg_pct": round(float(np.mean(pcts)), 2) if n else None,
            "total_pct": round(float(np.sum(pcts)), 1) if n else 0.0}


def break_even_win_rate(fee: float, stop_pct: float = STOP_PCT, take_pct: float = TAKE_PCT) -> float:
    win = (1 + take_pct / 100) * (1 - fee) / (1 + fee) - 1
    loss = (1 - stop_pct / 100) * (1 - fee) / (1 + fee) - 1
    return round(-loss / (win - loss) * 100, 1)


def study_frames(frames: dict[str, pd.DataFrame], fee: float, extra: list[str] | None = None) -> dict:
    """The walk-forward study on {symbol: hourly candles}: every setup × every named style, plus the grid exit
    plans in extra (reported separately under "grid"). No engine, no network."""
    plans = {**STYLES, **{g: GRID[g] for g in (extra or []) if g in GRID}}
    per = {(sid, st): {"learn": [], "check": [], "coins": {}} for sid, _, _ in SETUPS for st in plans}
    spans = []
    for sym, df in frames.items():
        if len(df) < 400:
            continue
        f = frame(df)
        cut = int(len(df) * 2 / 3)
        spans.append((str(df.index[0])[:10], str(df.index[cut])[:10], str(df.index[-1])[:10]))
        ready = f["ready"].to_numpy(bool)
        for sid, _, need in SETUPS:
            mask = ready.copy()
            for t in need:
                mask &= f[t].to_numpy(bool)
            for st, sc in plans.items():
                trades = simulate(df, mask, fee, sc["stop_pct"], sc["take_pct"], sc["max_hold_h"])
                cell = per[(sid, st)]
                cell["learn"] += [p for i, p in trades if i < cut]
                cell["check"] += [p for i, p in trades if i >= cut]
                cell["coins"][sym] = _stats([p for _, p in trades])
    rows = []
    for (sid, st), cell in per.items():
        label, need = SETUP_LABEL[sid], next(n for i, _, n in SETUPS if i == sid)
        learn, check = _stats(cell["learn"]), _stats(cell["check"])
        both = _stats(cell["learn"] + cell["check"])
        enough = learn["n"] >= MIN_LEARN and check["n"] >= MIN_CHECK
        passes = sid != "any" and enough and learn["avg_pct"] > 0 and check["avg_pct"] > 0
        if sid == "any":
            why = "What a buy at a random hour did. A setup has to beat this to be worth anything."
        elif not enough:
            why = f"Too few trades to trust (needs {MIN_LEARN} + {MIN_CHECK})."
        elif passes:
            why = "Made money after fees on the older data and again on the newest third it hadn't seen."
        elif learn["avg_pct"] > 0:
            why = "Looked good on the older data, then lost money on the newest third: likely luck."
        else:
            why = "Lost money after fees."
        rows.append({"id": f"{sid}:{st}", "setup": sid, "style": st, "label": label, "tags": list(need),
                     "learn": learn, "check": check, "all": both, "passes": passes, "why": why,
                     "coins": cell["coins"] if st in STYLES else {}})
    grid = [r for r in rows if r["style"] not in STYLES]
    rows = [r for r in rows if r["style"] in STYLES]
    styles = {st: {**sc, "break_even_win_rate": break_even_win_rate(fee, sc["stop_pct"], sc["take_pct"])}
              for st, sc in STYLES.items()}
    sized = [r for r in rows if r["all"]["n"] >= MIN_LEARN + MIN_CHECK]
    top = max(sized, key=lambda r: r["all"]["win_rate"] or 0, default=None)
    return {
        "setups": rows, "learned": [r["id"] for r in rows + grid if r["passes"]], "styles": styles,
        "grid": grid, "grid_learned": [r for r in grid if r["passes"]],
        "fee_pct": round(fee * 100, 3), "break_even_win_rate": styles["swing"]["break_even_win_rate"],
        "best_win_rate": None if top is None else {"id": top["id"], "label": top["label"], "style": top["style"],
                                                    "win_rate": top["all"]["win_rate"], "avg_pct": top["all"]["avg_pct"],
                                                    "n": top["all"]["n"]},
        "rules": {"min_learn": MIN_LEARN, "min_check": MIN_CHECK},
        "from": min((a for a, _, _ in spans), default=None), "split": max((b for _, b, _ in spans), default=None),
        "to": max((c for _, _, c in spans), default=None), "coins": list(frames),
    }


def next_plans(explored: dict) -> list[str]:
    """This round's grid plans: the best so far (re-tested on fresh candles) plus ones never tried, oldest first."""
    best = [pid for pid, _ in sorted(explored.items(), key=lambda kv: _plan_score(kv[1]), reverse=True)[:RETEST]]
    fresh = [g for g in GRID if g not in explored]
    if len(fresh) < ROUND_PLANS:   # everything tried: re-test the ones checked longest ago
        fresh += sorted((g for g in explored if g not in best), key=lambda g: explored[g].get("ts", 0))
    return best + [g for g in fresh if g not in best][:ROUND_PLANS]


def _plan_score(e: dict) -> tuple:
    cells = e.get("cells", [])
    paying = max((c["win"] for c in cells if c["passes"]), default=0)
    return (paying, max((c["win"] for c in cells), default=0))


def _compact(r: dict) -> dict:
    return {"setup": r["setup"], "n": r["all"]["n"], "win": r["all"]["win_rate"] or 0, "avg": r["all"]["avg_pct"],
            "check_win": r["check"]["win_rate"], "check_avg": r["check"]["avg_pct"], "passes": r["passes"]}


def merge_round(explored: dict, res: dict, now: float | None = None) -> dict:
    """Fold one round's rows (named styles and grid plans) into what the coach has explored so far."""
    now = now or time.time()
    out = dict(explored)
    for pid in {r["style"] for r in res["setups"] + res.get("grid", [])}:
        cells = [_compact(r) for r in res["setups"] + res.get("grid", [])
                 if r["style"] == pid and r["setup"] != "any" and r["all"]["n"] >= MIN_LEARN + MIN_CHECK]
        out[pid] = {"ts": now, "cells": cells, "rounds": (explored.get(pid) or {}).get("rounds", 0) + 1}
    return out


def leaderboard(explored: dict, fee: float) -> dict:
    """Where the coach stands on the 90% goal, over every setup × exit plan it has tried."""
    cells = [{**c, "plan": pid} for pid, e in explored.items() for c in e.get("cells", [])]
    named = lambda c: {**c, "label": SETUP_LABEL.get(c["setup"], c["setup"]), "plan_label": plan(c["plan"])["label"],
                       "break_even": break_even_win_rate(fee, plan(c["plan"])["stop_pct"], plan(c["plan"])["take_pct"])}
    by_win = sorted(cells, key=lambda c: c["win"], reverse=True)
    paying = [c for c in by_win if c["passes"]]
    return {
        "goal": GOAL_WIN, "plans_tried": len(explored), "plans_total": len(GRID) + len(STYLES),
        "setups": len(SETUPS) - 1, "combos_tried": len(cells),
        "best_paying": named(paying[0]) if paying else None,
        "best_any": named(by_win[0]) if by_win else None,
        "top_paying": [named(c) for c in paying[:5]],
        "top_any": [named(c) for c in by_win[:3]],
        "reached": bool(paying and paying[0]["win"] >= GOAL_WIN),
    }


def compute(engine, bars: int = BARS) -> dict:
    frames, errors, fee = {}, {}, None
    for s in engine.cfg.symbols:
        if not is_crypto(s.market):
            continue
        try:
            frames[s.symbol] = engine.history(_hourly(s), bars)
            fee = engine.cfg.fee_rate(s.market)
        except Exception as ex:
            errors[s.symbol] = str(ex)[:160]
    fee = fee if fee is not None else 0.012
    explored = engine.store.get(EXPLORED) or {}
    res = study_frames(frames, fee, next_plans(explored))
    if frames:
        explored = merge_round(explored, res)
        engine.store.set(EXPLORED, explored)
    board = leaderboard(explored, fee)
    real = [t for t in (engine.store.get(LOG) or [])]
    rnd = len(engine.store.get(PROGRESS) or []) + 1
    point = {"ts": time.time(), "round": rnd, "best_paying": (board["best_paying"] or {}).get("win"),
             "best_any": (board["best_any"] or {}).get("win"), "plans": board["plans_tried"],
             "real_n": len(real), "real_win": _record(real)["win_rate"]}
    if frames:
        engine.store.set(PROGRESS, ((engine.store.get(PROGRESS) or []) + [point])[-120:])
    res.pop("grid", None)
    return {**res, "board": board, "round": rnd, "errors": errors,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def _run(engine) -> None:
    try:
        res = compute(engine)
    except Exception as ex:
        res = {**(engine.store.get(KEY) or {}), "error": str(ex)[:200]}
    engine.store.set(KEY, {**res, "epoch": time.time()})


def start(engine) -> bool:
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return False
        _thread = threading.Thread(target=_run, args=(engine,), daemon=True, name="coach")
        _thread.start()
        return True


def running() -> bool:
    return bool(_thread and _thread.is_alive())


def keep_learning(engine) -> None:
    """Called every engine tick: start a new study round once the last one is TTL old (new candles, new plans)."""
    if any(is_crypto(s.market) for s in engine.cfg.symbols):
        study(engine)


def study(engine, refresh: bool = True) -> dict | None:
    res = engine.store.get(KEY)
    if refresh and (not res or time.time() - res.get("epoch", 0) > TTL):
        start(engine)
    return res


# ── notebook: every crypto buy with its setup, outcome after fees on close ─────
def who_from(reason: str, manual: bool) -> str:
    if COACH_TAG in (reason or "")[:24]:
        return "coach"
    return "you" if manual else "strategy"


def _style_of(reason: str) -> str | None:
    for st, sc in {**STYLES, **GRID}.items():
        if f"[{sc['label']}]" in (reason or ""):
            return st
    return None


def on_entry(engine, s, price: float, reason: str, manual: bool) -> None:
    """Called when a crypto position opens. Never raises: the notebook must not get in the way of a trade."""
    try:
        if not is_crypto(s.market):
            return
        seen = setup_now(engine, s)
        engine.store.set(f"coach:open:{s.key}", {
            "key": s.key, "symbol": s.symbol, "who": who_from(reason, manual), "opened": time.time(),
            "price": price, "reason": (reason or "")[:120], "tags": seen.get("tags", []),
            "setups": seen.get("setups", []), "rsi": seen.get("rsi"), "chg24": seen.get("chg24"),
            "style": _style_of(reason), "pnl_krw": 0.0, "cost_krw": 0.0, "fx": engine.data.fx(s) or 1.0})
    except Exception:
        pass


def on_exit(engine, key: str, pnl_krw: float, cost_krw: float, closed: bool, reason: str) -> None:
    try:
        o = engine.store.get(f"coach:open:{key}")
        if not o:
            return
        o["pnl_krw"] += pnl_krw
        o["cost_krw"] += cost_krw
        if not closed:
            engine.store.set(f"coach:open:{key}", o)
            return
        fx = o.get("fx") or 1.0
        rec = {k: o.get(k) for k in ("key", "symbol", "who", "price", "reason", "tags", "setups", "rsi", "chg24",
                                     "style")}
        rec.update(opened=o["opened"], closed=time.time(), held_h=round((time.time() - o["opened"]) / 3600, 1),
                   pnl_usd=round(o["pnl_krw"] / fx, 4),
                   pnl_pct=round(o["pnl_krw"] / o["cost_krw"] * 100, 2) if o["cost_krw"] else None,
                   exit=(reason or "")[:120])
        log = (engine.store.get(LOG) or [])[-(LOG_MAX - 1):]
        engine.store.set(LOG, log + [rec])
        engine.store.set(f"coach:open:{key}", None)
    except Exception:
        pass


def _record(trades: list[dict]) -> dict:
    wins = sum(1 for t in trades if (t.get("pnl_usd") or 0) > 0)
    return {"n": len(trades), "wins": wins, "win_rate": round(wins / len(trades) * 100, 1) if trades else None,
            "usd": round(sum(t.get("pnl_usd") or 0 for t in trades), 2)}


def records(engine) -> dict:
    """Real (paper) trades, grouped by who placed them and by setup."""
    log = engine.store.get(LOG) or []
    by_who = {w: _record([t for t in log if t["who"] == w]) for w in WHO_LABEL}
    by_setup: dict[str, dict] = {}
    for sid, _, _ in SETUPS[1:]:
        ts = [t for t in log if sid in (t.get("setups") or [])]
        if ts:
            by_setup[sid] = {w: _record([t for t in ts if t["who"] == w]) for w in WHO_LABEL
                             if any(t["who"] == w for t in ts)} | {"all": _record(ts)}
    return {"by_who": by_who, "by_setup": by_setup, "recent": list(reversed(log[-8:])), "total": len(log)}


def vetoed(engine, sid: str) -> bool:
    ts = [t for t in (engine.store.get(LOG) or []) if sid in (t.get("setups") or [])]
    return len(ts) >= VETO_N and sum(t.get("pnl_usd") or 0 for t in ts) < 0


# ── autopilot: the coach trades a coin through the Trade tab ─────────
def auto_cfg(engine, key: str) -> dict:
    return {"on": False, "preset": 25, **((engine.store.get(AUTO) or {}).get(key) or {})}


def set_auto(engine, key: str, on: bool, preset: int = 25) -> dict:
    s = engine.cfg.symbol(key)
    if s is None or not is_crypto(s.market):
        raise ValueError("pick a coin from your watchlist")
    if on and engine.ex.mode != "paper":
        raise ValueError("The coach only trades the paper account.")
    if preset not in PRESETS:
        raise ValueError(f"preset must be one of {PRESETS}")
    allc = engine.store.get(AUTO) or {}
    allc[key] = {"on": bool(on), "preset": int(preset), "since": time.time() if on else None}
    engine.store.set(AUTO, allc)
    engine.store.event(f"{s.symbol}: trade coach {'on' if on else 'off'}"
                       + (f" ({preset}% of cash per buy, paper)" if on else ""))
    return allc[key]


def _holding_by_coach(engine, key: str) -> dict | None:
    o = engine.store.get(f"coach:open:{key}")
    return o if o and o.get("who") == "coach" else None


def autopilot(engine) -> None:
    """Once per closed hourly candle, for each coin the coach is switched on for. Called from Engine.tick."""
    on = {k: v for k, v in (engine.store.get(AUTO) or {}).items() if v.get("on")}
    if not on:
        return
    from . import quicktrade as qt
    for key, ac in on.items():
        s = engine.cfg.symbol(key)
        if s is None or not is_crypto(s.market):
            continue
        try:
            _auto_one(engine, s, ac, qt)
        except qt.QuickTradeError as ex:
            engine.store.set(f"coach:last:{key}", {"ts": time.time(), "did": "skipped", "why": str(ex)})
        except Exception as ex:
            engine.store.event(f"{s.symbol}: trade coach error: {ex}", "error")


def _auto_one(engine, s, ac: dict, qt) -> None:
    key = s.key
    pos = engine.store.position(key)
    mine = _holding_by_coach(engine, key)
    hold_h = plan((mine or {}).get("style"))["max_hold_h"]
    if pos and mine and time.time() - mine["opened"] >= hold_h * 3600 and engine.ex.mode == "paper":
        qt.sell(engine, key, 100, reason=f"{qt.QUICK} {COACH_TAG}: held {hold_h // 24} days, time exit")
        engine.store.set(f"coach:last:{key}", {"ts": time.time(), "did": "sold", "why": f"{hold_h // 24}-day time limit"})
        return
    seen = setup_now(engine, s)
    bar = int(time.time() // 3600)
    if engine.store.get(f"coach:bar:{key}") == bar:
        return
    engine.store.set(f"coach:bar:{key}", bar)
    note = lambda did, why: engine.store.set(f"coach:last:{key}", {
        "ts": time.time(), "did": did, "why": why, "tags": seen.get("tags", []), "setups": seen.get("setups", [])})
    if engine.ex.mode != "paper":
        return note("off", "live mode: the coach only trades paper")
    if engine.paused or engine.store.get("killed", False):
        return note("waiting", "the bot is paused")
    if pos or engine.pending_order(key):
        return note("holding" if mine else "waiting",
                    "holding its trade" if mine else "you or the strategy already hold this coin")
    st = study(engine)
    if not st or "learned" not in st:
        return note("waiting", "still studying the chart history")
    if not seen.get("ready"):
        return note("waiting", seen.get("error") or "not enough candles yet")
    rows = {r["id"]: r for r in st["setups"] + st.get("grid_learned", [])}
    ok = sorted((r for r in rows.values() if r["setup"] in seen["setups"] and r["id"] in st.get("learned", [])
                 and not vetoed(engine, r["setup"])),
                key=lambda r: r["check"]["avg_pct"], reverse=True)
    if not ok:
        shown = ", ".join(SETUP_LABEL[x] for x in seen["setups"]) or "no setup"
        return note("waited", f"saw {shown}; none has paid after fees")
    fx = engine.data.fx(s) or 1.0
    cash = engine.ex.cash_krw(s.market) / fx
    usd = round(cash * ac.get("preset", 25) / 100, 2)
    best = ok[0]
    sid, sc = best["setup"], plan(best["style"])
    r = qt.buy(engine, key, usd, "market", None, sc["stop_pct"], sc["take_pct"],
               reason=f"{qt.QUICK} {COACH_TAG}: {SETUP_LABEL[sid]} [{sc['label']}]")
    note("bought", f"{SETUP_LABEL[sid]}, {sc['label']}: {r['message']}")
    engine.notify(f"🤖 Trade coach bought {s.symbol} (paper): {SETUP_LABEL[sid]}, {sc['label']}. "
                  f"Stop -{sc['stop_pct']:g}%, target +{sc['take_pct']:g}%.")


# ── what the Trade tab shows ─────────────────────────────────────────
def view(engine, key: str | None = None) -> dict:
    st = study(engine) or {}
    rows = {r["id"]: r for r in st.get("setups", [])}
    out = {"study": st or None, "running": running(), "records": records(engine),
           "rules": {"ttl_h": TTL / 3600, "goal": GOAL_WIN, "presets": list(PRESETS), "min_learn": MIN_LEARN, "min_check": MIN_CHECK, "veto_n": VETO_N},
           "styles": STYLES, "progress": engine.store.get(PROGRESS) or [],
           "tags": TAGS, "mode": engine.ex.mode}
    s = engine.cfg.symbol(key) if key else None
    if s is not None and is_crypto(s.market):
        seen = setup_now(engine, s)
        matches = []
        for sid in seen.get("setups", []):
            cells = [rows[f"{sid}:{sty}"] for sty in STYLES if f"{sid}:{sty}" in rows]
            cells += [r for r in st.get("grid_learned", []) if r["setup"] == sid]
            cells.sort(key=lambda r: (r["passes"], r["check"]["avg_pct"] if r["check"]["n"] else -99), reverse=True)
            for c in cells[:1] or [{}]:
                matches.append({"id": sid, "label": SETUP_LABEL[sid], "style": c.get("style"),
                                "style_label": plan(c.get("style"))["label"] if c else None,
                                "passes": bool(c.get("passes")), "vetoed": vetoed(engine, sid),
                                "all": c.get("all"), "check": c.get("check"),
                                "styles": {r["style"]: {"win_rate": r["all"]["win_rate"], "avg_pct": r["all"]["avg_pct"],
                                                        "n": r["all"]["n"], "passes": r["passes"]} for r in cells if r["style"] in STYLES}})
        good = [m for m in matches if m["passes"] and not m["vetoed"]]
        if not st:
            verdict, tone = "Studying the chart history. Back in a minute.", "wait"
        elif good:
            verdict, tone = (f"{good[0]['label']}, traded as a {plan(good[0]['style'])['label']}: this has paid "
                             "after fees, before and after the split.", "go")
        elif matches:
            verdict, tone = "Nothing here has paid after fees. The coach would wait.", "no"
        else:
            verdict, tone = "No clear setup right now. The coach would wait.", "no"
        out["coin"] = {"key": s.key, "symbol": s.symbol, "now": seen, "matches": matches, "verdict": verdict,
                       "tone": tone, "auto": auto_cfg(engine, s.key),
                       "last": engine.store.get(f"coach:last:{s.key}"),
                       "holding": bool(_holding_by_coach(engine, s.key))}
    return out
