"""Trade coach: the bot studies trades (yours, its own, and years of replayed history), learns which setups
pay after Coinbase's fees, and can trade a coin for you from the Trade tab with what it learned.

Three parts:

1. A notebook. Every crypto buy (a tap on the Trade tab, the strategy, or the coach itself) is saved with the
   setup it was bought in: trend, RSI, 24 h move, where the price sat in its 7-day range. When the position is
   fully sold the profit after both fees is added. That is the bot's own record of what worked.

2. A study. Your handful of paper trades is far too few to learn from, so the coach also replays about six
   months of hourly candles for your watchlist coins. For each setup it "buys" every time the setup shows up,
   the way the Trade tab would (market order, the real fee on both sides, never two at once), and sells it
   four different ways (STYLES): a quick flip (+3 % target, 15 % stop: the high-win-rate way), a swing
   (+10 % / 5 %), a runner (+25 % / 10 %) and a patient plan (+20 % / 20 %, up to 30 days). It learns on the older two thirds and then checks on the
   newest third it hasn't seen. A setup only counts as learned when it made money after fees in both halves
   with enough trades in each (MIN_LEARN / MIN_CHECK). Anything else is shown, but the coach won't trade it.
   Your own trades can veto a setup (10+ real trades losing money after fees), never unlock one.

3. Autopilot. Per coin, off by default, paper only. Once per closed hourly candle the coach looks at the coin;
   if a learned setup is showing it buys through the Trade tab's own order path (quicktrade.buy) with the
   learned style's stop and take-profit and a preset share of your cash, so the trade appears, and can be closed, on the
   Trade tab like one of yours. It sells after the style's time limit if neither level was hit. The strategy leaves it alone.

4. Keeps learning. Every 4 hours (from the engine's own loop) a new round runs on the newest candles: the
   named styles again, plus a fresh batch of exit plans from a wide grid (targets 1.5-25 %, stops 3-40 %,
   1 to 30 days), plus the best plans so far re-tested. The Trade tab tracks the road to 90 %: the best win
   rate among combinations that pass the after-fee walk-forward test, next to the best win rate of any kind.
   The test is never loosened to get there.

5. Timed entries (per coin, optional). Buying the moment an hourly candle closes means paying the market
   (taker) fee at whatever price that candle ended on. With timed entries on, a learned buy signal only arms
   the coin; a 45-second loop (FastLoop) then watches the 1-minute chart for up to an hour and, on a short dip,
   places a post-only limit buy just under the price at the maker fee. Unfilled after 5 minutes it is pulled
   and placed again on the next dip; no fill within the hour means the signal is skipped. Exits are the
   learned plan's own (swing target and stop, held hours to days), never a 60-second timer. The study tests
   every plan this way too ("<plan>@t": limit 0.3 % under the signal close, maker fee, filled only if the next
   hour trades down to it), and timed entries only trade plans that passed that way.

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
from .strategies import Confluence
from .usdpnl import usd_results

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
    # lock_pct: this style's own lock-in level, used instead of risk.lock_profit_pct (3 %). Locking a slow trade at
    # +3 % turns most winners into break-evens; see docs/trend-breakout.md.
    "patient": {"label": "Patient", "stop_pct": 20.0, "take_pct": 20.0, "max_hold_h": 720, "lock_pct": 6.0,
                "blurb": "+20% target, 20% stop, up to 30 days, stop to break-even once up 6%"},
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
    "breakout": "New 7-day high with all 5 slow trend signals up",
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
    ("breakout", "Slow-trend breakout", ("breakout",)),
]
# What practice mode trades on "Best available": the one setup and sell plan that held up over years of replayed
# candles (docs/trend-breakout.md), instead of whichever setup did least badly over the last two months.
BEST_SETUP, BEST_STYLE = "breakout", "patient"
TREND_BARS = 1500       # closed hourly candles the breakout check loads (30-day momentum, settled 20-day EMA)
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


# Timed entries: every exit plan is also studied with the 45-second entry timing ("<plan>@t"): a maker limit buy
# just under a short dip after the signal, instead of a market buy. Same exits, same after-fee test.
TIMED = "@t"
FAST_SECONDS = 45       # how often the coach checks coins it is timing an entry for
DIP_PCT = 0.3           # study: the limit rests this far under the signal close for the next hour
ARM_MIN = 60            # live: after a buy signal, the coach looks for a dip for up to 60 minutes…
REPRICE_MIN = 5         # …a resting limit that hasn't filled in 5 minutes is pulled and placed again on the next dip
LIMIT_UNDER = 0.1       # live: the limit goes 0.1% under the price at the dip (post-only, maker fee)


def plan(pid: str | None) -> dict:
    pid = pid or ""
    base = pid[:-len(TIMED)] if pid.endswith(TIMED) else pid
    p = STYLES.get(base) or GRID.get(base) or STYLES["swing"]
    if pid.endswith(TIMED):
        return {**p, "label": p["label"] + " · timed entry", "timed": True, "base": base}
    return {**p, "timed": False, "base": base}


def style_lock(sc: dict, default: float) -> float:
    """The lock-in level for a sell plan: its own if it has one, else the account's. 0 in Settings turns both off."""
    return sc.get("lock_pct", default) if default > 0 else 0.0


def lock_pct(engine, key: str) -> float:
    """The lock-in level for the position held on key (engine._trail asks on every price)."""
    default = getattr(engine.cfg.risk, "lock_profit_pct", 0.0)
    o = _holding_by_coach(engine, key)
    return style_lock(plan(o["style"]), default) if o and o.get("style") else default


_lock = threading.Lock()
_thread: threading.Thread | None = None


# ── features ────────────────────────────────────────────────────────
def trend_breakout(df: pd.DataFrame) -> pd.Series:
    """True on candles where the slow-trend strategy (strategies.Confluence, default settings) would buy: a close
    above the 7-day high with all five trend signals up. False until 30 days of candles are loaded."""
    st = Confluence()
    d = pd.DataFrame(st.prepare(df).cols, index=df.index)
    votes = ((d["mom_s"] > 0).astype(int) + (d["mom_l"] > 0) + (d["close"] > d["ema_slow"])
             + (d["ema_fast"] > d["ema_slow"]) + (d["flow"] > 0))
    ready = np.arange(len(d)) + 1 >= st.min_bars
    return (votes >= st.min_votes) & (d["close"] > d["hh"]) & ready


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
    out["breakout"] = trend_breakout(df)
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


def _at(s, interval: str):
    return s if s.interval == interval else replace(s, interval=interval)


def _hourly(s):
    return _at(s, "60m")


def _breakout_now(engine, s) -> bool:
    """trend_breakout on the last closed hourly candle. Loaded once per coin and hour."""
    hour, key = int(time.time() // 3600), f"coach:trend:{s.key}"
    hit = engine.store.get(key)
    if not hit or hit["hour"] != hour:
        hit = {"hour": hour, "on": bool(trend_breakout(engine.history(_hourly(s), TREND_BARS)).iloc[-1])}
        engine.store.set(key, hit)
    return hit["on"]


def setup_now(engine, s) -> dict:
    """What the coach sees on the coin's hourly chart right now (last closed candle)."""
    try:
        df, forming = engine.data.candles(_hourly(s), 200)
        df = df.iloc[:-1] if forming else df
        seen = describe(df)
        if seen["ready"] and "breakout" not in seen["tags"] and "high" in seen["tags"] and _breakout_now(engine, s):
            seen["tags"].append("breakout")      # needs far more candles than the other tags, so it's looked up
            seen["setups"].append("breakout")    # separately, and only at a 7-day high (it can't be true elsewhere)
        return seen
    except Exception as ex:
        return {"tags": [], "setups": [], "ready": False, "error": str(ex)[:120]}


# ── replay ──────────────────────────────────────────────────────────
def simulate(df: pd.DataFrame, mask: np.ndarray, fee: float, stop_pct: float = STOP_PCT,
             take_pct: float = TAKE_PCT, max_hold: int = MAX_HOLD_H, timed: bool = False,
             buy_fee: float | None = None, dip_pct: float | None = None,
             lock_pct: float = 0.0) -> list[tuple[int, float]]:
    """Buy at the close of every bar where mask is true (one trade at a time). Returns (entry bar, net %).

    timed=True is the 45-second entry timing: instead of a market buy at the close, a limit buy rests dip_pct
    under that close during the next hour (live, the coach places it on a short dip, checking every 45 s). It
    pays buy_fee (the maker fee) and fills only if the next candle trades down to it; otherwise the setup is
    missed. Sells still pay the full fee.

    lock_pct mirrors the live lock-in (risk.lock_profit_pct): once a later candle has traded lock_pct above the
    fill, the stop moves up to break-even after fees from the next candle on (a candle that both rises and
    falls is assumed to hit the old stop first)."""
    op, hi, lo, cl = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    bfee = fee if buy_fee is None or not timed else buy_fee
    dip = DIP_PCT if dip_pct is None else dip_pct
    out, i, n = [], 0, len(cl)
    while i < n - 1:
        if not mask[i]:
            i += 1
            continue
        start, px = i + 1, cl[i]
        if timed:
            limit = cl[i] * (1 - dip / 100)
            if lo[i + 1] > limit:                  # no dip within the hour: missed
                i += 1
                continue
            px, start = min(limit, op[i + 1]), i + 2   # filled during the next hour; exits checked after it
        entry = px * (1 + bfee)                    # paid incl. the buy fee
        stop, take = px * (1 - stop_pct / 100), px * (1 + take_pct / 100) if take_pct > 0 else np.inf
        j, exit_px = start, None
        lock_at = px * (1 + lock_pct / 100) if lock_pct > 0 else np.inf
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
            if hi[j] >= lock_at:
                stop = max(stop, px * (1 + fee) / (1 - fee) * 1.002)   # engine.lock_stop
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


def break_even_win_rate(fee: float, stop_pct: float = STOP_PCT, take_pct: float = TAKE_PCT,
                        buy_fee: float | None = None) -> float | None:
    """Share of trades that must hit the target to break even. None: the target is smaller than the two fees,
    so even a trade that hits it loses money."""
    bf = fee if buy_fee is None else buy_fee
    win = (1 + take_pct / 100) * (1 - fee) / (1 + bf) - 1
    loss = (1 - stop_pct / 100) * (1 - fee) / (1 + bf) - 1
    if win <= 0:
        return None
    return round(-loss / (win - loss) * 100, 1)


def study_frames(frames: dict[str, pd.DataFrame], fee: float, extra: list[str] | None = None,
                 maker_fee: float | None = None, lock_pct: float = 0.0) -> dict:
    """The walk-forward study on {symbol: hourly candles}: every setup × every named style, plus the grid exit
    plans in extra (reported separately under "grid"), each bought two ways: a market buy at the signal, and
    (when maker_fee is given) the timed limit entry ("<plan>@t"). No engine, no network."""
    base = {**STYLES, **{g: GRID[g] for g in (extra or []) if g.removesuffix(TIMED) in GRID
                         for g in [g.removesuffix(TIMED)]}}
    plans = {**base, **({p + TIMED: base[p] for p in base} if maker_fee is not None else {})}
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
                trades = simulate(df, mask, fee, sc["stop_pct"], sc["take_pct"], sc["max_hold_h"],
                                  timed=st.endswith(TIMED), buy_fee=maker_fee, lock_pct=style_lock(sc, lock_pct))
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
                     "coins": cell["coins"] if st.removesuffix(TIMED) in STYLES else {}})
    grid = [r for r in rows if r["style"].removesuffix(TIMED) not in STYLES]
    rows = [r for r in rows if r["style"].removesuffix(TIMED) in STYLES]
    styles = {st: {**sc, "break_even_win_rate": break_even_win_rate(fee, sc["stop_pct"], sc["take_pct"]),
                   "break_even_timed": None if maker_fee is None else
                   break_even_win_rate(fee, sc["stop_pct"], sc["take_pct"], maker_fee)}
              for st, sc in STYLES.items()}
    sized = [r for r in rows if r["all"]["n"] >= MIN_LEARN + MIN_CHECK]
    top = max(sized, key=lambda r: r["all"]["win_rate"] or 0, default=None)
    return {
        "setups": rows, "learned": [r["id"] for r in rows + grid if r["passes"]], "styles": styles,
        "grid": grid, "grid_learned": [r for r in grid if r["passes"]],
        "fee_pct": round(fee * 100, 3), "break_even_win_rate": styles["swing"]["break_even_win_rate"],
        "maker_fee_pct": None if maker_fee is None else round(maker_fee * 100, 3), "dip_pct": DIP_PCT,
        "best_win_rate": None if top is None else {"id": top["id"], "label": top["label"], "style": top["style"],
                                                    "win_rate": top["all"]["win_rate"], "avg_pct": top["all"]["avg_pct"],
                                                    "n": top["all"]["n"]},
        "rules": {"min_learn": MIN_LEARN, "min_check": MIN_CHECK},
        "from": min((a for a, _, _ in spans), default=None), "split": max((b for _, b, _ in spans), default=None),
        "to": max((c for _, _, c in spans), default=None), "coins": list(frames),
    }


def next_plans(explored: dict) -> list[str]:
    """This round's grid plans: the best so far (re-tested on fresh candles) plus ones never tried, oldest first."""
    best = [pid for pid, _ in sorted(explored.items(), key=lambda kv: _plan_score(kv[1]), reverse=True)
            if pid.removesuffix(TIMED) in GRID]
    best = list(dict.fromkeys(p.removesuffix(TIMED) for p in best))[:RETEST]
    fresh = [g for g in GRID if g not in explored and g + TIMED not in explored]
    if len(fresh) < ROUND_PLANS:   # everything tried: re-test the ones checked longest ago
        fresh += sorted({g.removesuffix(TIMED) for g in explored if g.removesuffix(TIMED) in GRID} - set(best),
                        key=lambda g: (explored.get(g) or explored.get(g + TIMED) or {}).get("ts", 0))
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


def leaderboard(explored: dict, fee: float, maker_fee: float | None = None) -> dict:
    """Where the coach stands on the 90% goal, over every setup × exit plan it has tried."""
    cells = [{**c, "plan": pid} for pid, e in explored.items() for c in e.get("cells", [])]
    named = lambda c: {**c, "label": SETUP_LABEL.get(c["setup"], c["setup"]), "plan_label": plan(c["plan"])["label"],
                       "break_even": break_even_win_rate(fee, plan(c["plan"])["stop_pct"], plan(c["plan"])["take_pct"],
                                                         maker_fee if plan(c["plan"])["timed"] else None)}
    by_win = sorted(cells, key=lambda c: c["win"], reverse=True)
    paying = [c for c in by_win if c["passes"]]
    return {
        "goal": GOAL_WIN, "plans_tried": len({p.removesuffix(TIMED) for p in explored}),
        "plans_total": len(GRID) + len(STYLES),
        "setups": len(SETUPS) - 1, "combos_tried": len(cells),
        "best_paying": named(paying[0]) if paying else None,
        "best_any": named(by_win[0]) if by_win else None,
        "top_paying": [named(c) for c in paying[:5]],
        "top_any": [named(c) for c in by_win[:3]],
        "reached": bool(paying and paying[0]["win"] >= GOAL_WIN),
    }


def compute(engine, bars: int = BARS) -> dict:
    frames, errors, fee, maker = {}, {}, None, None
    for s in engine.cfg.symbols:
        if not is_crypto(s.market):
            continue
        try:
            frames[s.symbol] = engine.history(_hourly(s), bars)
            fee = engine.cfg.fee_rate(s.market)
            maker = engine.cfg.maker_fee_rate(s.market)
        except Exception as ex:
            errors[s.symbol] = str(ex)[:160]
    fee = fee if fee is not None else 0.012
    explored = engine.store.get(EXPLORED) or {}
    res = study_frames(frames, fee, next_plans(explored), maker, engine.cfg.risk.lock_profit_pct)
    if frames:
        explored = merge_round(explored, res)
        engine.store.set(EXPLORED, explored)
    board = leaderboard(explored, fee, maker)
    real = [t for t in _log(engine)]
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
    old = bool(res and "styles" in res and set(res["styles"]) != set(STYLES))   # made before a sell plan was added
    if refresh and (not res or old or time.time() - res.get("epoch", 0) > TTL):
        start(engine)
    return res


# ── notebook: every crypto buy with its setup, outcome after fees on close ─────
def who_from(reason: str, manual: bool) -> str:
    if COACH_TAG in (reason or "")[:24]:
        return "coach"
    return "you" if manual else "strategy"


def _style_of(reason: str) -> str | None:
    for pid in [p + TIMED for p in (*STYLES, *GRID)] + [*STYLES, *GRID]:
        if f"[{plan(pid)['label']}]" in (reason or ""):
            return pid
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
            "style": _style_of(reason), "practice": PRACTICE_TAG in (reason or ""),
            "chosen": next((sid for sid, lb in SETUP_LABEL.items() if f"{lb} [" in (reason or "")), None),
            "pnl_krw": 0.0, "cost_krw": 0.0, "fx": engine.data.fx(s) or 1.0})
    except Exception:
        pass


def _log(engine) -> list[dict]:
    """The notebook. The first read after this version is installed re-works old dollar results that had the
    exchange rate's move mixed in (see usdpnl)."""
    log = engine.store.get(LOG) or []
    if log and not engine.store.get("coach:log_usd"):
        trades = engine.store.all_trades()
        res = usd_results(trades)
        when = {t["id"]: datetime.fromisoformat(t["ts"]).timestamp() for t in trades if t["id"] in res}
        for rec in log:
            mine = [res[t["id"]] for t in trades if t["id"] in res and t["key"] == rec.get("key")
                    and rec["opened"] - 5 <= when[t["id"]] <= rec["closed"] + 5]
            if mine:
                net, cost = sum(m["net"] for m in mine), sum(m["cost"] for m in mine)
                rec["pnl_usd"], rec["pnl_pct"] = round(net, 4), round(net / cost * 100, 2)
        engine.store.set(LOG, log)
    engine.store.set("coach:log_usd", True)
    return log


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
        net, cost = o["pnl_krw"] / fx, o["cost_krw"] / fx
        trades = engine.store.all_trades()
        res = usd_results(trades)
        mine = [res[t["id"]] for t in trades if t["id"] in res and t["key"] == key
                and datetime.fromisoformat(t["ts"]).timestamp() >= o["opened"] - 5]
        if mine:
            net, cost = sum(m["net"] for m in mine), sum(m["cost"] for m in mine)
        rec = {k: o.get(k) for k in ("key", "symbol", "who", "price", "reason", "tags", "setups", "rsi", "chg24",
                                     "style", "practice", "chosen")}
        rec.update(opened=o["opened"], closed=time.time(), held_h=round((time.time() - o["opened"]) / 3600, 1),
                   pnl_usd=round(net, 4),
                   pnl_pct=round(net / cost * 100, 2) if cost else None,
                   exit=(reason or "")[:120])
        log = _log(engine)[-(LOG_MAX - 1):]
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
    log = _log(engine)
    by_who = {w: _record([t for t in log if t["who"] == w]) for w in WHO_LABEL}
    by_setup: dict[str, dict] = {}
    for sid, _, _ in SETUPS[1:]:
        ts = [t for t in log if sid in (t.get("setups") or [])]
        if ts:
            by_setup[sid] = {w: _record([t for t in ts if t["who"] == w]) for w in WHO_LABEL
                             if any(t["who"] == w for t in ts)} | {"all": _record(ts)}
    prac = [t for t in log if t.get("practice")]
    prac_by = {}
    for t in prac:
        sid = t.get("chosen") or "any"
        prac_by.setdefault(sid, []).append(t)
    return {"by_who": by_who, "by_setup": by_setup, "recent": list(reversed(log[-8:])), "total": len(log),
            "practice": _record(prac), "practice_by_setup": {k: _record(v) for k, v in prac_by.items()},
            "practice_recent": [{k: t.get(k) for k in ("symbol", "pnl_usd", "pnl_pct", "held_h", "exit", "closed",
                                                        "style")} for t in reversed(prac[-6:])]}


def vetoed(engine, sid: str) -> bool:
    ts = [t for t in _log(engine) if sid in (t.get("setups") or [])]
    return len(ts) >= VETO_N and sum(t.get("pnl_usd") or 0 for t in ts) < 0


# ── autopilot: the coach trades a coin through the Trade tab ─────────
def auto_cfg(engine, key: str) -> dict:
    return {"on": False, "preset": 25, "timed": False, "practice": False, "p_setup": "best", "p_style": "best",
            **((engine.store.get(AUTO) or {}).get(key) or {})}


def set_auto(engine, key: str, on: bool, preset: int = 25, timed: bool | None = None,
             practice: bool | None = None, p_setup: str | None = None, p_style: str | None = None) -> dict:
    s = engine.cfg.symbol(key)
    if s is None or not is_crypto(s.market):
        raise ValueError("pick a coin from your watchlist")
    if on and engine.ex.mode != "paper":
        raise ValueError("The coach only trades the paper account.")
    if preset not in PRESETS:
        raise ValueError(f"preset must be one of {PRESETS}")
    allc = engine.store.get(AUTO) or {}
    old = allc.get(key) or {}
    timed = bool(old.get("timed")) if timed is None else bool(timed)
    practice = bool(old.get("practice")) if practice is None else bool(practice)
    p_setup = p_setup or old.get("p_setup") or "best"
    p_style = p_style or old.get("p_style") or "best"
    if p_setup != "best" and p_setup not in SETUP_LABEL:
        raise ValueError("unknown setup")
    if p_style != "best" and p_style not in STYLES:
        raise ValueError("unknown style")
    if timed and not getattr(engine.ex, "maker_supported", lambda _s: False)(s):
        raise ValueError("timed entries need limit orders, which aren't set up for this exchange")
    allc[key] = {"on": bool(on), "preset": int(preset), "timed": timed, "practice": practice,
                 "p_setup": p_setup, "p_style": p_style,
                 "since": (old.get("since") if old.get("on") else time.time()) if on else None}
    engine.store.set(AUTO, allc)
    if not (on and timed):
        engine.store.set(f"coach:armed:{key}", None)
    how = ("timed limit entries, checked every 45 s" if timed else "market buys") + (
        f"; PRACTICE MODE: trades {'its best setup' if p_setup == 'best' else SETUP_LABEL[p_setup]} even though "
        "it hasn't paid after fees" if practice else "")
    engine.store.event(f"{s.symbol}: trade coach {'on' if on else 'off'} ({how}"
                       + (f", {preset}% of cash per buy, paper)" if on else ")"))
    return allc[key]


def _holding_by_coach(engine, key: str) -> dict | None:
    o = engine.store.get(f"coach:open:{key}")
    return o if o and o.get("who") == "coach" else None


def _coach_order(engine, key: str) -> dict | None:
    o = engine.pending_order(key)
    return o if o and o.get("manual") and COACH_TAG in (o.get("reason") or "")[:24] else None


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


def _held(hours: float) -> str:
    return f"{hours / 24:g} days" if hours >= 48 else f"{hours:g} h"


def _auto_one(engine, s, ac: dict, qt) -> None:
    key = s.key
    pos = engine.store.position(key)
    mine = _holding_by_coach(engine, key)
    hold_h = plan((mine or {}).get("style"))["max_hold_h"]
    if pos and mine and time.time() - mine["opened"] >= hold_h * 3600 and engine.ex.mode == "paper":
        qt.sell(engine, key, 100, reason=f"{qt.QUICK} {COACH_TAG}: held {_held(hold_h)}, time exit")
        engine.store.set(f"coach:last:{key}", {"ts": time.time(), "did": "sold", "why": f"{_held(hold_h)} time limit"})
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
                    "holding its trade" if mine else "an order or position is already open on this coin")
    st = study(engine)
    if not st or "learned" not in st:
        return note("waiting", "still studying the chart history")
    if not seen.get("ready"):
        return note("waiting", seen.get("error") or "not enough candles yet")
    blocked = account_block(engine, s)
    if blocked:
        return note("waiting", blocked)
    timed = bool(ac.get("timed"))
    rows = {r["id"]: r for r in st["setups"] + st.get("grid_learned", [])}
    ok = sorted((r for r in rows.values() if r["setup"] in seen["setups"] and r["id"] in st.get("learned", [])
                 and r["style"].endswith(TIMED) == timed and not vetoed(engine, r["setup"])),
                key=lambda r: r["check"]["avg_pct"], reverse=True)
    practice = False
    if not ok and ac.get("practice"):   # practice mode: trade the best setup anyway, clearly labelled
        ok = practice_pick(st, seen, ac)
        practice = bool(ok)
    if not ok:
        shown = ", ".join(SETUP_LABEL[x] for x in seen["setups"]) or "no setup"
        if ac.get("practice"):
            want = SETUP_LABEL[BEST_SETUP if ac.get("p_setup", "best") == "best" else ac["p_setup"]]
            return note("waited", f"practice: waiting for {want} (saw {shown})")
        return note("waited", f"saw {shown}; none has paid after fees")
    best = ok[0]
    sid, sc = best["setup"], plan(best["style"])
    tag = PRACTICE_TAG if practice else ""
    if timed:   # don't buy now: the 45-second check looks for a short dip in the next hour
        engine.store.set(f"coach:armed:{key}", {"setup": sid, "style": best["style"], "since": time.time(),
                                                "until": time.time() + ARM_MIN * 60, "price": seen.get("price"),
                                                "practice": practice})
        return note("armed", f"{tag}{SETUP_LABEL[sid]}: waiting up to {ARM_MIN} min for a short dip to buy with a "
                             "limit order")
    fx = engine.data.fx(s) or 1.0
    cash = engine.ex.cash_krw(s.market) / fx
    usd = buy_usd(engine, s, cash, ac, sc)
    r = qt.buy(engine, key, usd, "market", None, sc["stop_pct"], sc["take_pct"],
               reason=f"{qt.QUICK} {COACH_TAG}: {tag}{SETUP_LABEL[sid]} [{sc['label']}]")
    note("bought", f"{tag}{SETUP_LABEL[sid]}, {sc['label']}: {r['message']}")
    engine.notify(f"🤖 Trade coach bought {s.symbol} (paper{', practice' if practice else ''}): "
                  f"{SETUP_LABEL[sid]}, {sc['label']}. Stop -{sc['stop_pct']:g}%, target +{sc['take_pct']:g}%.")


def account_block(engine, s) -> str | None:
    """The account limits every strategy buy obeys ([risk], [correlation]), applied to the coach's own buys:
    daily loss, buys per day, open positions, and one position per group of coins that move together."""
    buys, day_pnl = engine.day_stats(engine.equity_krw())
    held = {p.key for p in engine.swing_positions()}
    waiting = {c.key for c in engine.cfg.symbols if engine.pending_order(c.key)}
    group = set(engine.cfg.group_of(s.key) or []) - {s.key}
    return engine.risk.check_account(len(held | waiting), buys, day_pnl, len(group & (held | waiting)),
                                     engine.cfg.correlation.max_per_group if group else 0)


def buy_usd(engine, s, cash: float, ac: dict, sc: dict) -> float:
    """Dollars for a coach buy: the preset share of cash. The patient plan's stop is four times wider, so its size
    is also cut until a full stop, fees included, costs no more than [risk] risk_per_trade_pct of the account."""
    usd = cash * ac.get("preset", 25) / 100
    if sc.get("lock_pct"):
        r = engine.cfg.risk
        risk_pct = r.risk_per_trade_pct * float(r.market_risk_mult.get(s.market, 1.0))
        equity = engine.equity_krw() / (engine.data.fx(s) or 1.0)
        usd = min(usd, equity * risk_pct / (sc["stop_pct"] + 200 * engine.cfg.fee_rate(s.market)))
    return round(usd, 2)


# ── practice mode: paper only. The coach trades its best setup even though nothing has passed the after-fee
# test yet, so you see real buys and sells on the Trade tab and the notebook fills with live results. Practice
# trades are labelled everywhere, kept in their own record, and never count as "learned". Like everything the
# coach does, they ignore the strategy's 50-day market filter (that filter is why the strategy isn't buying).
PRACTICE_TAG = "practice · "
PRACTICE_MIN_N = 20     # a setup needs at least this many replayed trades to be picked as "best"


def practice_pick(st: dict, seen: dict, ac: dict) -> list[dict]:
    """The setup × style practice mode trades now, only when that setup is showing on the chart right now. On "best"
    that is the slow-trend breakout with the patient sell plan. A pinned setup is traded with its pinned style, or
    with the style that did least badly on the unseen newest third."""
    want, style = ac.get("p_setup", "best"), ac.get("p_style", "best")
    timed = bool(ac.get("timed"))
    showing = set(seen.get("setups", [])) | {"any"}
    if want == "best":
        sty = BEST_STYLE if style == "best" else style
        if BEST_SETUP not in showing:
            return []
        rid = f"{BEST_SETUP}:{sty}{TIMED if timed else ''}"
        none = _stats([])     # breakouts are rare: a six-month study may hold none, and that is no reason to wait
        return [next((r for r in st.get("setups", []) if r["id"] == rid),
                     {"id": rid, "setup": BEST_SETUP, "style": rid.split(":")[1], "check": none, "all": none})]
    rows = [r for r in st.get("setups", []) if r["style"].endswith(TIMED) == timed
            and r["setup"] in showing and r["setup"] == want
            and (style == "best" or r["style"].removesuffix(TIMED) == style)
            and r["all"]["n"] >= PRACTICE_MIN_N and r["check"]["n"]]
    return sorted(rows, key=lambda r: r["check"]["avg_pct"], reverse=True)[:1]


def practice_options(st: dict | None, timed: bool = False) -> list[dict]:
    """Every setup with how each style did, for the practice setup picker (best first)."""
    out = []
    for sid, label, _ in SETUPS:
        cells = [r for r in (st or {}).get("setups", []) if r["setup"] == sid
                 and r["style"].endswith(TIMED) == timed and r["all"]["n"] >= PRACTICE_MIN_N and r["check"]["n"]]
        best = max(cells, key=lambda r: r["check"]["avg_pct"], default=None)
        out.append({"id": sid, "label": label, "style": best and best["style"].removesuffix(TIMED),
                    "win_rate": best and best["check"]["win_rate"], "avg_pct": best and best["check"]["avg_pct"],
                    "n": best and best["all"]["n"]})
    return sorted(out, key=lambda o: (o["avg_pct"] is not None, o["avg_pct"] or 0), reverse=True)


# ── timed entries: every 45 s, buy a learned setup on a short dip with a maker limit order ──
def short_dip(df: pd.DataFrame) -> tuple[bool, str]:
    """On 1-minute candles: is the price taking a short breather? Below its 15-minute average, or 1-minute
    RSI under 40. Buying then, with a limit order just under the price, beats chasing the signal candle."""
    if len(df) < 20:
        return False, "not enough 1-minute candles"
    c = df["close"].astype(float)
    avg15, r = float(c.tail(15).mean()), float(rsi(c, 14).iloc[-1])
    if c.iloc[-1] < avg15:
        return True, f"price under its 15-minute average ({c.iloc[-1]:,.4g} < {avg15:,.4g})"
    if r < 40:
        return True, f"1-minute RSI {r:.0f}"
    return False, f"no dip yet (1-minute RSI {r:.0f}, price above its 15-minute average)"


def _armed(engine) -> list:
    autos = engine.store.get(AUTO) or {}
    return [s for s in engine.cfg.symbols if is_crypto(s.market) and (autos.get(s.key) or {}).get("on")
            and (autos.get(s.key) or {}).get("timed") and engine.store.get(f"coach:armed:{s.key}")]


def time_entry(engine, s, qt) -> None:
    key = s.key
    arm = engine.store.get(f"coach:armed:{key}")
    ac = auto_cfg(engine, key)
    last = lambda did, why: engine.store.set(f"coach:last:{key}", {"ts": time.time(), "did": did, "why": why,
                                                                    "setups": [arm["setup"]]})
    if engine.store.position(key):                      # the limit filled (or something else bought it)
        engine.store.set(f"coach:armed:{key}", None)
        return last("bought", f"{SETUP_LABEL[arm['setup']]}: limit buy filled at the maker fee")
    o = _coach_order(engine, key)
    if engine.ex.mode != "paper" or engine.paused or engine.store.get("killed", False) or not ac["on"]:
        if o:
            qt.cancel(engine, key, "buy")
        engine.store.set(f"coach:armed:{key}", None)
        return last("stopped", "paused or switched off")
    if o and (time.time() - o["placed"] >= REPRICE_MIN * 60 or time.time() >= arm["until"]):
        qt.cancel(engine, key, "buy")                  # not filled: pull it, look for the next dip
        o = None
    if time.time() >= arm["until"]:
        engine.store.set(f"coach:armed:{key}", None)
        return last("missed", f"no dip filled within {ARM_MIN} min; skipped this signal")
    if o or engine.pending_order(key):
        return
    df, forming = engine.data.candles(_at(s, "1m"), 60)
    df = df.iloc[:-1] if forming else df
    blocked = account_block(engine, s)      # e.g. the other coin of the pair was bought while this one waited
    if blocked:
        engine.store.set(f"coach:armed:{key}", None)
        return last("waiting", blocked)
    dip, why = short_dip(df)
    if not dip:
        return last("armed", why)
    price = float(engine.data.price(s))
    limit = round(price * (1 - LIMIT_UNDER / 100), 8)
    sc = plan(arm["style"])
    fx = engine.data.fx(s) or 1.0
    usd = buy_usd(engine, s, engine.ex.cash_krw(s.market) / fx, ac, sc)
    qt.buy(engine, key, usd, "limit", limit, sc["stop_pct"], sc["take_pct"],
           reason=f"{qt.QUICK} {COACH_TAG}: {PRACTICE_TAG if arm.get('practice') else ''}"
                  f"{SETUP_LABEL[arm['setup']]} [{sc['label']}]",
           expires_s=REPRICE_MIN * 60 + FAST_SECONDS)
    last("placed", f"{why}: limit buy at {limit:,.6g} (maker fee)")


def fast_tick(engine) -> None:
    """The 45-second check: only does anything while a coin has an armed timed entry."""
    coins = _armed(engine)
    if not coins:
        return
    if not engine.lock.acquire(timeout=10):
        return   # the main loop is busy; try again in 45 s
    from . import quicktrade as qt
    try:
        for s in coins:
            try:
                time_entry(engine, s, qt)
            except qt.QuickTradeError as ex:
                engine.store.set(f"coach:last:{s.key}", {"ts": time.time(), "did": "skipped", "why": str(ex)})
            except Exception as ex:
                engine.store.event(f"{s.symbol}: trade coach entry timing error: {ex}", "error")
        engine.store.set("coach:fast_tick", time.time())
    finally:
        engine.lock.release()


class FastLoop(threading.Thread):
    """Runs fast_tick every FAST_SECONDS (45 s). Started with the bot; idle while nothing is armed."""

    def __init__(self, engine, interval: float = FAST_SECONDS):
        super().__init__(daemon=True, name="coach-45s")
        self.engine, self.interval = engine, interval
        self._halt = threading.Event()

    def run(self) -> None:
        while not self._halt.wait(self.interval):
            fast_tick(self.engine)

    def stop(self) -> None:
        self._halt.set()


# ── what the Trade tab shows ─────────────────────────────────────────
def view(engine, key: str | None = None) -> dict:
    st = study(engine) or {}
    rows = {r["id"]: r for r in st.get("setups", [])}
    out = {"study": st or None, "running": running(), "records": records(engine),
           "rules": {"ttl_h": TTL / 3600, "goal": GOAL_WIN, "presets": list(PRESETS), "min_learn": MIN_LEARN,
                     "min_check": MIN_CHECK, "veto_n": VETO_N, "fast_seconds": FAST_SECONDS, "arm_min": ARM_MIN,
                     "reprice_min": REPRICE_MIN, "limit_under": LIMIT_UNDER, "dip_pct": DIP_PCT,
                     "round_plans": ROUND_PLANS},
           "styles": STYLES, "progress": engine.store.get(PROGRESS) or [],
           "tags": TAGS, "mode": engine.ex.mode, "fast_tick": engine.store.get("coach:fast_tick")}
    s = engine.cfg.symbol(key) if key else None
    if s is not None and is_crypto(s.market):
        seen = setup_now(engine, s)
        ac = auto_cfg(engine, s.key)
        mine_kind = lambda r: r["style"].endswith(TIMED) == bool(ac["timed"])
        mini = lambda r: None if r is None else {"win_rate": r["all"]["win_rate"], "avg_pct": r["all"]["avg_pct"],
                                                 "n": r["all"]["n"], "passes": r["passes"]}
        matches = []
        for sid in seen.get("setups", []):
            cells = [rows[f"{sid}:{sty}{k}"] for sty in STYLES for k in ("", TIMED) if f"{sid}:{sty}{k}" in rows]
            cells += [r for r in st.get("grid_learned", []) if r["setup"] == sid]
            cells.sort(key=lambda r: (r["passes"] and mine_kind(r), r["passes"],
                                      r["check"]["avg_pct"] if r["check"]["n"] else -99), reverse=True)
            for c in cells[:1] or [{}]:
                matches.append({"id": sid, "label": SETUP_LABEL[sid], "style": c.get("style"),
                                "style_label": plan(c.get("style"))["label"] if c else None,
                                "passes": bool(c.get("passes")) and mine_kind(c),
                                "passes_other": bool(c.get("passes")) and not mine_kind(c),
                                "vetoed": vetoed(engine, sid), "all": c.get("all"), "check": c.get("check"),
                                "styles": {sty: {"market": mini(rows.get(f"{sid}:{sty}")),
                                                 "timed": mini(rows.get(f"{sid}:{sty}{TIMED}"))} for sty in STYLES}})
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
                       "tone": tone, "auto": ac, "armed": engine.store.get(f"coach:armed:{s.key}"),
                       "order": bool(_coach_order(engine, s.key)),
                       "limit_ok": bool(getattr(engine.ex, "maker_supported", lambda _s: False)(s)),
                       "last": engine.store.get(f"coach:last:{s.key}"),
                       "holding": bool(_holding_by_coach(engine, s.key)),
                       "practice_options": practice_options(st, bool(ac["timed"])),
                       "practice_now": [{"setup": r["setup"], "label": SETUP_LABEL[r["setup"]],
                                         "style": plan(r["style"])["label"], "check": r["check"]}
                                        for r in practice_pick(st, seen, ac)] if st else []}
    return out
