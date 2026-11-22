"""Free US stock prices from Yahoo Finance's chart endpoint (no key).

E*TRADE's API has quotes but no price history, so daily candles for `etrade` symbols come from here.
It also supplies the price in paper mode, so paper stock trading works without logging in to E*TRADE.
Unofficial endpoint: if Yahoo changes it, stock symbols error out (crypto is unaffected).
"""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests

BASE = "https://query1.finance.yahoo.com"
NEW_YORK = ZoneInfo("America/New_York")


class YahooError(RuntimeError):
    pass


class YahooClient:
    def __init__(self, session: requests.Session | None = None, base: str = BASE):
        self.s = session or requests.Session()
        self.base = base

    def _chart(self, symbol: str, range_: str, interval: str = "1d") -> dict:
        r = self.s.get(f"{self.base}/v8/finance/chart/{symbol}",
                       params={"range": range_, "interval": interval, "includePrePost": "false"},
                       headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if r.status_code == 429:
            raise YahooError("Yahoo Finance rate limit (429)")
        try:
            d = r.json()["chart"]
        except (ValueError, KeyError):
            raise YahooError(f"HTTP {r.status_code}: {r.text[:200]}")
        if d.get("error") or not d.get("result"):
            raise YahooError(f"{symbol}: {(d.get('error') or {}).get('description') or 'no data'}")
        return d["result"][0]

    def daily(self, symbol: str, bars: int = 200) -> pd.DataFrame:
        """Daily candles oldest → newest, indexed YYYYMMDD (New York date), like the KIS data."""
        years = max(1, -(-bars // 250))
        res = self._chart(symbol, f"{min(years, 10)}y" if years > 1 else "1y")
        q = (res.get("indicators") or {}).get("quote", [{}])[0]
        rows = []
        for i, t in enumerate(res.get("timestamp") or []):
            o, h, l, c, v = (q.get(k, [None])[i] for k in ("open", "high", "low", "close", "volume"))
            if None in (o, h, l, c):
                continue   # holiday placeholders / halted days
            rows.append((datetime.fromtimestamp(t, NEW_YORK).strftime("%Y%m%d"), o, h, l, c, v or 0))
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        return df.drop_duplicates("ts", keep="last").set_index("ts").tail(bars).astype(float)

    def ticker(self, symbol: str) -> tuple[float, float]:
        """(latest regular-session price, its age in seconds). Can be ~15 min delayed."""
        m = self._chart(symbol, "1d", "1m").get("meta") or {}
        px = m.get("regularMarketPrice")
        if not px:
            raise YahooError(f"{symbol}: no price")
        return float(px), max(0.0, time.time() - float(m.get("regularMarketTime") or time.time()))

    def price(self, symbol: str) -> float:
        return self.ticker(symbol)[0]
