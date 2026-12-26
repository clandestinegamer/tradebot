"""The Overview scoreboard: balance in dollars, an equity chart with trade marks, and an honest
win-rate dial.

Win rate on its own misleads: tiny targets and wide stops win 90% of the time and still lose money,
and Coinbase's fees (about 1.2% a side at the lowest tier) can turn a small win into a loss. So every
win rate here comes with what it needs to be (the break-even win rate after fees, from the average
win and average loss) and with the profit after fees.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .longterm import is_longterm
from .usdpnl import usd_results

GOAL_WIN_RATE = 90.0
RANGES = {"1d": 1, "7d": 7, "30d": 30, "all": None}


def _usd(krw: float, rate: float) -> float:
    return round(krw / rate, 2) if rate else 0.0


def round_trips(trades: list[dict], usd_krw: float = 0.0) -> list[dict]:
    """Closed swing trades (sells with a P&L), each with its fees and its result before fees. With usd_krw, trades
    made in dollars count their dollar result at that one rate, so exchange-rate moves can't flip a win or a loss."""
    out, buys = [], {}
    results = usd_results(trades) if usd_krw else {}
    for t in trades:
        if is_longterm(t["key"]):
            continue
        if t["side"] == "BUY":
            buys[t["key"]] = t
            continue
        if t.get("pnl_krw") is None:
            continue
        b = buys.get(t["key"]) or {}
        share = min(1.0, t["qty"] / b["qty"]) if b.get("qty") else 0.0
        fees = (t.get("fee_krw") or 0) + (b.get("fee_krw") or 0) * share
        net = t["pnl_krw"]
        usd = results.get(t.get("id"))
        if usd:
            net, fees = usd["net"] * usd_krw, usd["fees"] * usd_krw
        out.append({"id": t.get("id"), "ts": t["ts"], "symbol": t["symbol"], "net_krw": net,
                    "gross_krw": net + fees, "fees_krw": fees})
    return out


def scorecard(store, equity_krw: float, start_krw: float, usd_krw: float, rng: str = "7d") -> dict:
    days = RANGES.get(rng, 7)
    since = "0" if days is None else (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    trades = store.all_trades()
    trips = round_trips(trades, usd_krw)
    closed = [r for r in trips if r["ts"] >= since]
    net_of = {r["id"]: r["net_krw"] for r in trips}

    rows = store.equity_curve(since)
    step = max(1, len(rows) // 240)  # keep the chart light on phones
    pts = rows[::step] + ([rows[-1]] if rows and (len(rows) - 1) % step else [])
    curve = [{"ts": r["ts"], "usd": _usd(r["equity_krw"], usd_krw)} for r in pts]
    marks = [{"ts": t["ts"], "side": t["side"], "symbol": t["symbol"],
              "pnl_usd": None if t.get("pnl_krw") is None else _usd(net_of.get(t.get("id"), t["pnl_krw"]), usd_krw)}
             for t in trades if t["ts"] >= since and not is_longterm(t["key"])][-60:]

    wins = [r["net_krw"] for r in closed if r["net_krw"] > 0]
    losses = [-r["net_krw"] for r in closed if r["net_krw"] <= 0]
    n = len(closed)
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    net = sum(r["net_krw"] for r in closed)
    fees = sum(r["fees_krw"] for r in closed)
    gross_wins = sum(1 for r in closed if r["gross_krw"] > 0)
    # Win rate needed to break even with this average win and loss (fees already taken out of both).
    breakeven = avg_loss / (avg_win + avg_loss) * 100 if wins and losses else None
    win_rate = len(wins) / n * 100 if n else None

    first = rows[0]["equity_krw"] if rows else equity_krw
    base = start_krw if days is None else first
    return {
        "range": rng if rng in RANGES else "7d", "usd_krw": usd_krw,
        "equity_usd": _usd(equity_krw, usd_krw), "start_usd": _usd(start_krw, usd_krw),
        "change_usd": _usd(equity_krw - base, usd_krw),
        "change_pct": (equity_krw / base - 1) * 100 if base else 0.0,
        "curve": curve, "marks": marks,
        "closed": n, "wins": len(wins), "losses": len(losses),
        "win_rate": win_rate,
        "win_rate_before_fees": gross_wins / n * 100 if n else None,
        "fee_flipped": sum(1 for r in closed if r["gross_krw"] > 0 >= r["net_krw"]),
        "breakeven_win_rate": breakeven,
        "goal_win_rate": GOAL_WIN_RATE,
        "avg_win_usd": _usd(avg_win, usd_krw), "avg_loss_usd": _usd(avg_loss, usd_krw),
        "per_trade_usd": _usd(net / n, usd_krw) if n else None,
        "net_usd": _usd(net, usd_krw), "fees_usd": _usd(fees, usd_krw),
        "gross_usd": _usd(net + fees, usd_krw),
        "profit_factor": round(sum(wins) / sum(losses), 2) if losses and sum(losses) > 0 else None,
        "recent": [{"ts": r["ts"], "symbol": r["symbol"], "net_usd": _usd(r["net_krw"], usd_krw),
                    "fees_usd": _usd(r["fees_krw"], usd_krw)} for r in closed[-24:]],
    }
