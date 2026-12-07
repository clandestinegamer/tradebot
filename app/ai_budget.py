"""Keeps count of what Claude costs, so you can see whether the bot earns more than its AI bill.

Every Claude call (buy reviews, Ask Claude questions, weekly reviews) is logged with its token counts
and an estimated price in US dollars, worked out from Anthropic's published API prices.
It is an estimate: check the real balance at console.anthropic.com → Billing now and then.
"""
from __future__ import annotations

from .storage import now_iso

# US dollars per million tokens (input, output), Anthropic API prices as of December 2026.
# Cache writes cost 1.25× input and cache reads 0.1× input; each web search costs $0.01.
PRICES = {
    "claude-fable-5-2": (8.0, 40.0), "claude-fable-5-1": (10.0, 50.0), "claude-fable-5": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0), "claude-opus-4-7": (5.0, 25.0), "claude-opus-4-6": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1.0, 5.0),
}
# A model not in the table is priced at the dearest of its family, so the estimate errs on the high side.
FAMILY = {"fable": (10.0, 50.0), "mythos": (10.0, 50.0), "opus": (5.0, 25.0), "sonnet": (3.0, 15.0),
          "haiku": (1.0, 5.0)}
WEB_SEARCH_USD = 0.01
WARN_AT = (50, 80, 100)   # % of the budget at which you get a message


def price_of(model: str) -> tuple[float, float]:
    if model in PRICES:
        return PRICES[model]
    for fam, p in FAMILY.items():
        if fam in model:
            return p
    return FAMILY["opus"]


def cost_usd(model: str, usage) -> tuple[float, dict]:
    """Estimated dollars for one reply, from the `usage` the API sends back."""
    g = lambda o, k: int(getattr(o, k, 0) or 0) if o is not None else 0
    tin, tout = g(usage, "input_tokens"), g(usage, "output_tokens")
    cw, cr = g(usage, "cache_creation_input_tokens"), g(usage, "cache_read_input_tokens")
    searches = g(getattr(usage, "server_tool_use", None), "web_search_requests")
    pin, pout = price_of(model)
    usd = (tin * pin + cw * pin * 1.25 + cr * pin * 0.1 + tout * pout) / 1e6 + searches * WEB_SEARCH_USD
    return usd, {"input_tokens": tin, "output_tokens": tout, "cache_write_tokens": cw,
                 "cache_read_tokens": cr, "web_searches": searches}


class AIBudget:
    """Logs each Claude call and tells you as the budget gets used up."""

    def __init__(self, store, cfg):
        self.store, self.cfg = store, cfg    # cfg: AICfg
        self.notify = None                   # set once the engine exists

    # ── money put on the API key: the first amount comes from config.toml, top-ups are added in the dashboard ──
    def topups(self) -> list[dict]:
        t = self.store.get("ai_topups")
        if t is None:
            t = [{"date": now_iso()[:10], "usd": float(self.cfg.budget_usd or 0), "note": "starting budget"}]
            self.store.set("ai_topups", t)
        return t

    def add_topup(self, usd: float, note: str = "") -> list[dict]:
        if not 0 < usd <= 10_000:
            raise ValueError("enter an amount between $0 and $10,000")
        t = self.topups() + [{"date": now_iso()[:10], "usd": round(float(usd), 2), "note": note[:80]}]
        self.store.set("ai_topups", t)
        self.store.event(f"Added ${usd:,.2f} to the Claude budget (now ${self.added_usd():,.2f} in total)")
        return t

    def added_usd(self) -> float:
        return round(sum(float(x["usd"]) for x in self.topups()), 2)

    def record(self, msg, purpose: str) -> float:
        model = getattr(msg, "model", None) or self.cfg.model
        usd, t = cost_usd(model, getattr(msg, "usage", None))
        before = self.spent_usd()
        self.store.add_ai_usage(ts=now_iso(), purpose=purpose, model=model, cost_usd=usd, **t)
        self._warn(before, before + usd)
        return usd

    def spent_usd(self) -> float:
        return self.store.ai_spent_usd() + float(self.cfg.spent_before_usd or 0)

    def used_up(self) -> bool:
        b = self.added_usd()
        return bool(self.cfg.stop_at_budget and b and self.spent_usd() >= b)

    def _warn(self, before: float, after: float) -> None:
        b = self.added_usd()
        if not b:
            return
        for p in WARN_AT:
            if before < b * p / 100 <= after:
                if p >= 100:
                    what = ("Claude reviews are now stopped, so new buys are skipped." if self.cfg.stop_at_budget
                            else "Top up the API credit or Claude reviews will start failing.")
                    text = f"💸 Claude has used its whole ${b:,.2f} budget (≈${after:,.2f} spent). {what}"
                else:
                    text = f"💸 Claude has used {p}% of its ${b:,.2f} budget (≈${after:,.2f} spent, ${b - after:,.2f} left)."
                self.store.event(text, "warn")
                if self.notify:
                    try:
                        self.notify(text)
                    except Exception:
                        pass

    def summary(self, equity_krw: float, start_krw: float, usd_krw: float) -> dict:
        """Claude spend next to paper profit, all in US dollars."""
        b = self.added_usd()
        spent = self.spent_usd()
        fx = usd_krw or 1.0
        start_usd, equity_usd = start_krw / fx, equity_krw / fx
        pnl_usd = equity_usd - start_usd
        by = self.store.ai_usage_by_purpose()
        return {
            "spent_usd": round(spent, 4), "left_usd": round(max(b - spent, 0), 4) if b else None,
            "used_pct": round(spent / b * 100, 1) if b else None, "added_usd": b, "stop_at_budget": bool(self.cfg.stop_at_budget),
            "calls": sum(x["calls"] for x in by.values()), "by_purpose": by,
            "start_usd": round(start_usd, 2), "equity_usd": round(equity_usd, 2), "pnl_usd": round(pnl_usd, 2),
            "net_usd": round(pnl_usd - spent, 2), "net_after_added_usd": round(pnl_usd - b, 2), "usd_krw": fx,
            "topups": self.topups(), "start_krw": start_krw, "equity_krw": equity_krw,
        }
