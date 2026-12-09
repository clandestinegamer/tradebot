"""Coinbase Advanced Trade REST client (crypto, USD pairs such as BTC-USD).

Docs: https://docs.cdp.coinbase.com/advanced-trade/docs/welcome
Market data comes from the public endpoints (no keys needed); balances and orders need a
CDP API key ("Trade" + "View" permissions only — never "Transfer"), signed as a short-lived JWT.
"""
from __future__ import annotations

import base64
import math
import secrets
import time
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import requests

BASE = "https://api.coinbase.com"
HOST = "api.coinbase.com"
SEOUL = ZoneInfo("Asia/Seoul")
# bot interval → (Coinbase granularity, seconds per Coinbase candle, how many to merge into one bot candle)
INTERVALS = {"1m": ("ONE_MINUTE", 60, 1), "5m": ("FIVE_MINUTE", 300, 1), "15m": ("FIFTEEN_MINUTE", 900, 1),
             "30m": ("THIRTY_MINUTE", 1800, 1), "60m": ("ONE_HOUR", 3600, 1), "240m": ("ONE_HOUR", 3600, 4),
             "day": ("ONE_DAY", 86400, 1), "week": ("ONE_DAY", 86400, 7)}
PAGE = 300            # Coinbase returns at most 350 candles per request
DONE = {"FILLED", "CANCELLED", "EXPIRED", "FAILED"}


class CoinbaseError(RuntimeError):
    pass


def _clean_secret(secret: str) -> str:
    """Keys pasted into .env often keep the PEM line breaks as literal \\n."""
    return secret.strip().strip('"').replace("\\n", "\n")


class CoinbaseClient:
    def __init__(self, api_key: str = "", api_secret: str = "", session: requests.Session | None = None,
                 base: str = BASE):
        self.api_key = api_key.strip().strip('"')
        self.api_secret = _clean_secret(api_secret) if api_secret else ""
        self.s = session or requests.Session()
        self.base = base
        self._info: dict[str, dict] = {}

    # ── plumbing ──
    def _jwt(self, method: str, path: str) -> str:
        import jwt  # PyJWT
        now = int(time.time())
        claims = {"sub": self.api_key, "iss": "cdp", "nbf": now, "exp": now + 120,
                  "uri": f"{method} {HOST}{path}"}
        headers = {"kid": self.api_key, "nonce": secrets.token_hex(16)}
        if "BEGIN" in self.api_secret:          # ECDSA key (PEM) — the kind Advanced Trade asks for
            return jwt.encode(claims, self.api_secret, algorithm="ES256", headers=headers)
        # Ed25519 key: base64 of 64 bytes (32-byte seed + public key)
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        raw = base64.b64decode(self.api_secret)
        key = Ed25519PrivateKey.from_private_bytes(raw[:32])
        return jwt.encode(claims, key, algorithm="EdDSA", headers=headers)

    def _req(self, method: str, path: str, params: dict | None = None, body: dict | None = None,
             signed: bool = False):
        headers = {}
        if signed:
            if not (self.api_key and self.api_secret):
                raise CoinbaseError("Coinbase API keys are not set (COINBASE_API_KEY / COINBASE_API_SECRET)")
            try:
                headers["Authorization"] = f"Bearer {self._jwt(method, path)}"
            except Exception as e:
                raise CoinbaseError(f"couldn't sign with COINBASE_API_SECRET ({type(e).__name__}) — "
                                    "check the private key was pasted in full") from None
        url = f"{self.base}{path}"
        if method == "GET":
            r = self.s.get(url, params=params, headers=headers, timeout=10)
        else:
            r = self.s.request(method, url, params=params, headers=headers, json=body, timeout=10)
        if r.status_code == 401:
            raise CoinbaseError("Coinbase rejected the API key (HTTP 401) — check the key, its permissions "
                                "and its IP allowlist")
        if r.status_code == 429:
            time.sleep(1)
            raise CoinbaseError("rate limited (429)")
        if r.status_code >= 400:
            try:
                e = r.json()
                raise CoinbaseError(f"HTTP {r.status_code}: {e.get('error') or ''} {e.get('message') or ''}".strip())
            except ValueError:
                raise CoinbaseError(f"HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    def ping(self) -> bool:
        self._req("GET", "/api/v3/brokerage/time")
        return True

    def symbol_info(self, symbol: str) -> dict:
        """Base/quote currency and order-size rules for a product, e.g. BTC-USD. Cached."""
        if symbol not in self._info:
            p = self._req("GET", f"/api/v3/brokerage/market/products/{symbol}")
            self._info[symbol] = {
                "base": p.get("base_currency_id") or symbol.split("-")[0],
                "quote": p.get("quote_currency_id") or symbol.split("-")[1],
                "status": p.get("status"), "trading_disabled": bool(p.get("trading_disabled")),
                "step": float(p.get("base_increment") or "0.00000001"),
                "min_qty": float(p.get("base_min_size") or 0),
                "min_notional": float(p.get("quote_min_size") or 0),
                "price_step": float(p.get("quote_increment") or p.get("price_increment") or "0.01"),
            }
        return self._info[symbol]

    def floor_qty(self, symbol: str, qty: float) -> float:
        step = self.symbol_info(symbol)["step"] or 1e-8
        decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
        return round(math.floor(qty / step + 1e-9) * step, decimals)

    # ── market data (no keys needed) ──
    def candles(self, symbol: str, interval: str = "60m", count: int = 200) -> pd.DataFrame:
        """Up to `count` candles, oldest → newest; the last row is the forming candle."""
        if interval not in INTERVALS:
            raise CoinbaseError(f"unsupported interval {interval}")
        gran, secs, merge = INTERVALS[interval]
        need = count * merge + merge          # a little extra so merged buckets are complete
        rows: dict[int, dict] = {}
        end = int(time.time())
        while len(rows) < need:
            start = end - secs * min(PAGE, need - len(rows))
            page = self._req("GET", f"/api/v3/brokerage/market/products/{symbol}/candles",
                             {"start": str(start), "end": str(end), "granularity": gran}).get("candles") or []
            for c in page:
                rows[int(c["start"])] = c
            if not page:
                break
            end = min(int(c["start"]) for c in page) - 1
            time.sleep(0.1)
        if not rows:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"]).rename_axis("ts")
        df = pd.DataFrame({
            "t": list(rows), "open": [float(c["open"]) for c in rows.values()],
            "high": [float(c["high"]) for c in rows.values()], "low": [float(c["low"]) for c in rows.values()],
            "close": [float(c["close"]) for c in rows.values()], "volume": [float(c["volume"]) for c in rows.values()],
        }).sort_values("t")
        if merge > 1:   # 4-hour / weekly candles, aligned like Binance's (UTC 00/04/08… and Monday weeks)
            bucket = secs * merge
            offset = 4 * 86400 if interval == "week" else 0     # 1970-01-01 was a Thursday
            df["t"] = (df["t"] - offset) // bucket * bucket + offset
            df = df.groupby("t", as_index=False).agg(
                {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        df["ts"] = [datetime.fromtimestamp(t, timezone.utc).astimezone(SEOUL).strftime("%Y-%m-%dT%H:%M:%S")
                    for t in df["t"]]
        return df.drop(columns="t").drop_duplicates("ts").set_index("ts").tail(count)

    def _ticker(self, symbol: str) -> dict:
        return self._req("GET", f"/api/v3/brokerage/market/products/{symbol}/ticker", {"limit": 1})

    def price(self, symbol: str) -> float:
        t = self._ticker(symbol)
        return float(t["trades"][0]["price"])

    def ticker(self, symbol: str) -> tuple[float, float]:
        """(last price, age of that trade in seconds)."""
        tr = self._ticker(symbol)["trades"][0]
        when = datetime.fromisoformat(tr["time"].replace("Z", "+00:00"))
        return float(tr["price"]), max(0.0, time.time() - when.timestamp())

    def quote(self, symbol: str) -> tuple[float, float]:
        """(best bid, best ask)."""
        t = self._ticker(symbol)
        return float(t.get("best_bid") or 0), float(t.get("best_ask") or 0)

    # ── account / orders (keys needed) ──
    def _accounts(self) -> list[dict]:
        out, cursor = [], ""
        for _ in range(20):
            params = {"limit": 250}
            if cursor:
                params["cursor"] = cursor
            a = self._req("GET", "/api/v3/brokerage/accounts", params, signed=True)
            out += a.get("accounts") or []
            if not a.get("has_next"):
                break
            cursor = a.get("cursor") or ""
        return out

    def balances(self) -> dict[str, float]:
        """currency → available + on hold."""
        bal: dict[str, float] = {}
        for a in self._accounts():
            v = float((a.get("available_balance") or {}).get("value") or 0) + float((a.get("hold") or {}).get("value") or 0)
            bal[a["currency"]] = bal.get(a["currency"], 0.0) + v
        return bal

    def free(self, currency: str = "USD") -> float:
        return sum(float((a.get("available_balance") or {}).get("value") or 0)
                   for a in self._accounts() if a.get("currency") == currency)

    def _order(self, symbol: str, side: str, config: dict, client_id: str = "") -> dict:
        body = {"client_order_id": client_id or str(uuid.uuid4()), "product_id": symbol, "side": side,
                "order_configuration": {"market_market_ioc": config}}
        o = self._req("POST", "/api/v3/brokerage/orders", body=body, signed=True)
        if not o.get("success"):
            e = o.get("error_response") or {}
            raise CoinbaseError(f"order rejected: {e.get('message') or e.get('error') or e.get('preview_failure_reason') or o}")
        return self.wait_fill(symbol, (o.get("success_response") or {}).get("order_id") or o.get("order_id"), side)

    def buy_market_quote(self, symbol: str, quote_amount: float, client_id: str = "") -> dict:
        """Market buy spending `quote_amount` USD (fees come out of it)."""
        return self._order(symbol, "BUY", {"quote_size": f"{math.floor(quote_amount * 100) / 100:.2f}"}, client_id)

    def sell_market(self, symbol: str, qty: float, client_id: str = "") -> dict:
        q = self.floor_qty(symbol, qty)
        if q <= 0:
            raise CoinbaseError(f"{symbol}: quantity {qty} is below the minimum step")
        return self._order(symbol, "SELL", {"base_size": f"{q:.10f}".rstrip("0").rstrip(".")}, client_id)

    def buy_limit_post_only(self, symbol: str, qty: float, limit: float, client_id: str = "") -> str:
        """Resting limit buy that is only ever a MAKER (rejected instead of filling at once). Returns the order id."""
        return self._limit_post_only(symbol, "BUY", qty, limit, client_id)

    def sell_limit_post_only(self, symbol: str, qty: float, limit: float, client_id: str = "") -> str:
        """Resting limit sell that is only ever a MAKER. Returns the order id."""
        return self._limit_post_only(symbol, "SELL", qty, limit, client_id)

    def _limit_post_only(self, symbol: str, side: str, qty: float, limit: float, client_id: str = "") -> str:
        q = self.floor_qty(symbol, qty)
        if q <= 0:
            raise CoinbaseError(f"{symbol}: quantity {qty} is below the minimum step")
        tick = float(self.symbol_info(symbol).get("price_step") or 0.01)
        # round AWAY from the market so a post-only order is never rejected for crossing the spread
        px = (math.floor(limit / tick + 1e-9) if side == "BUY" else math.ceil(limit / tick - 1e-9)) * tick
        dec = max(0, -int(math.floor(math.log10(tick)))) if tick < 1 else 0
        body = {"client_order_id": client_id or str(uuid.uuid4()), "product_id": symbol, "side": side,
                "order_configuration": {"limit_limit_gtc": {
                    "base_size": f"{q:.10f}".rstrip("0").rstrip("."), "limit_price": f"{px:.{dec}f}",
                    "post_only": True}}}
        o = self._req("POST", "/api/v3/brokerage/orders", body=body, signed=True)
        if not o.get("success"):
            e = o.get("error_response") or {}
            raise CoinbaseError(f"limit order rejected: {e.get('message') or e.get('error') or e.get('preview_failure_reason') or o}")
        return str((o.get("success_response") or {}).get("order_id") or o.get("order_id"))

    def find_order(self, symbol: str, client_id: str, start_date: str) -> dict | None:
        params = {"product_ids": symbol, "start_date": start_date, "limit": 100}
        while True:
            page = self._req("GET", "/api/v3/brokerage/orders/historical/batch", params=params, signed=True)
            for order in page.get("orders", []):
                if order.get("client_order_id") == client_id:
                    return self.parse_fill(order)
            cursor = page.get("cursor")
            if not page.get("has_next") or not cursor or cursor == params.get("cursor"):
                return None
            params["cursor"] = cursor

    def order_status(self, order_id: str) -> dict:
        o = self._req("GET", f"/api/v3/brokerage/orders/historical/{order_id}", signed=True).get("order") or {}
        return self.parse_fill(o, order_id)

    def cancel(self, order_id: str) -> None:
        self._req("POST", "/api/v3/brokerage/orders/batch_cancel", body={"order_ids": [order_id]}, signed=True)

    def wait_fill(self, symbol: str, order_id: str, side: str, timeout: float = 15) -> dict:
        deadline = time.time() + timeout
        o: dict = {}
        while True:
            o = self._req("GET", f"/api/v3/brokerage/orders/historical/{order_id}", signed=True).get("order") or {}
            if o.get("status") in DONE or time.time() > deadline:
                break
            time.sleep(1)
        return self.parse_fill(o, order_id)

    @staticmethod
    def parse_fill(o: dict, order_id: str = "") -> dict:
        """qty, average price, fee in USD, order id."""
        qty = float(o.get("filled_size") or 0)
        avg = float(o.get("average_filled_price") or 0)
        quote = float(o.get("filled_value") or 0) or qty * avg
        return {"state": o.get("status", "UNKNOWN"), "order_id": str(o.get("order_id") or order_id), "qty": qty,
                "avg_price": avg, "fee_usd": float(o.get("total_fees") or 0), "quote": quote}
