"""Dollar results for trades made in dollars (Coinbase, Binance, US stocks).

The paper account keeps its books in won, so a trade's pnl_krw is the sale at the sell day's USD/KRW rate minus the
cost at the buy day's rate. That is right for won and for tax, but converted back to dollars it mixes the exchange
rate's move into the trade: a coin sold for exactly what it cost shows a loss whenever the won got stronger.
Here every buy and sell is turned back into dollars at its own recorded rate, so the result is what the exchange
would show. It is worked out from the trade history, so trades recorded earlier come out right too.
"""
from __future__ import annotations

from .config import is_usd


def usd_results(trades: list[dict]) -> dict[int, dict]:
    """{sell trade id: {"net", "cost", "fees"}} in dollars, after both fees, for every dollar-market sell whose buy
    is in the list. trades must be oldest first. Several buys of one coin share an average cost."""
    out: dict[int, dict] = {}
    held: dict[tuple, dict] = {}
    for t in trades:
        gross = (t["qty"] or 0) * (t["price"] or 0)
        if not is_usd(t["market"]) or gross <= 0 or not t["value_krw"]:
            continue
        fee = (t["fee_krw"] or 0) * gross / t["value_krw"]
        k = (t["key"], t.get("mode"))
        if t["side"] == "BUY":
            h = held.setdefault(k, {"qty": 0.0, "cost": 0.0, "fees": 0.0})
            h["qty"] += t["qty"]
            h["cost"] += gross + fee
            h["fees"] += fee
            continue
        h = held.get(k)
        if not h or h["qty"] < t["qty"] * (1 - 1e-6):   # its buy is missing from the history
            held.pop(k, None)
            continue
        share = min(1.0, t["qty"] / h["qty"])
        cost, buy_fee = h["cost"] * share, h["fees"] * share
        out[t["id"]] = {"net": gross - fee - cost, "cost": cost, "fees": fee + buy_fee}
        left = h["qty"] - t["qty"]
        if left <= 1e-9:
            held.pop(k)
        else:
            held[k] = {"qty": left, "cost": h["cost"] - cost, "fees": h["fees"] - buy_fee}
    return out
