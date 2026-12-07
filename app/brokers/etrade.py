"""E*TRADE (Morgan Stanley) REST client for US stocks. Docs: https://developer.etrade.com

E*TRADE uses OAuth 1.0a, and its access token dies every night at midnight US Eastern time.
So once a day the owner logs in to E*TRADE from the dashboard and pastes back the short
verification code E*TRADE shows; the bot then trades until midnight ET.
The token also goes idle after 2 hours without requests; the bot renews it automatically.

The token is kept in memory and in a small file next to the database (owner-only permissions),
so a bot restart or auto-update doesn't force a second login the same day. It's useless after
midnight ET. The consumer key/secret stay in .env.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode
from zoneinfo import ZoneInfo

import requests

OAUTH = "https://api.etrade.com"              # OAuth endpoints are the same for sandbox and live
API = {"live": "https://api.etrade.com", "sandbox": "https://apisb.etrade.com"}
AUTHORIZE = "https://us.etrade.com/e/t/etws/authorize"
NEW_YORK = ZoneInfo("America/New_York")
IDLE_RENEW_SECONDS = 100 * 60                  # E*TRADE idles a token after 2 h; renew a bit before
# quoteStatus values that are live prices. Anything else (DELAYED, CLOSING, EH_CLOSED, …) is not:
# E*TRADE sends delayed quotes until the account owner signs its real-time market data agreement.
REALTIME = {"REALTIME", "EH_REALTIME", "INDICATIVE_REALTIME"}


class ETradeError(RuntimeError):
    pass


class ETradeLoginNeeded(ETradeError):
    pass


def _enc(s) -> str:
    return quote(str(s), safe="~-._")


def oauth_header(method: str, url: str, consumer_key: str, consumer_secret: str, token: str = "",
                 token_secret: str = "", params: dict | None = None, extra: dict | None = None,
                 nonce: str | None = None, timestamp: int | None = None) -> str:
    """OAuth 1.0a HMAC-SHA1 Authorization header. Query params are signed; JSON bodies are not."""
    oauth = {"oauth_consumer_key": consumer_key, "oauth_nonce": nonce or secrets.token_hex(16),
             "oauth_signature_method": "HMAC-SHA1", "oauth_timestamp": str(timestamp or int(time.time())),
             "oauth_version": "1.0"}
    if token:
        oauth["oauth_token"] = token
    oauth.update(extra or {})
    pairs = sorted((_enc(k), _enc(v)) for k, v in {**(params or {}), **oauth}.items())
    base = "&".join([method.upper(), _enc(url), _enc("&".join(f"{k}={v}" for k, v in pairs))])
    key = f"{_enc(consumer_secret)}&{_enc(token_secret)}"
    oauth["oauth_signature"] = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth realm=\"\"," + ",".join(f'{_enc(k)}="{_enc(v)}"' for k, v in sorted(oauth.items()))


def et_today() -> str:
    return datetime.now(NEW_YORK).date().isoformat()


class ETradeClient:
    def __init__(self, consumer_key: str = "", consumer_secret: str = "", env: str = "sandbox",
                 account_id: str = "", session_file: str | os.PathLike | None = None,
                 session: requests.Session | None = None):
        self.consumer_key, self.consumer_secret = consumer_key.strip(), consumer_secret.strip()
        self.env = env if env in API else "sandbox"
        self.api = API[self.env]
        self.account_id = account_id.strip()
        self.s = session or requests.Session()
        self.session_file = Path(session_file) if session_file else None
        self._lock = threading.RLock()
        self._request_token: tuple[str, str] | None = None
        self._token = self._token_secret = ""
        self._token_day = ""
        self._last_used = 0.0
        self._account_key = ""
        self.last_error = ""
        self.quote_status = ""                     # quoteStatus of the last quote E*TRADE sent
        self._load()

    # ── login state ──
    @property
    def configured(self) -> bool:
        return bool(self.consumer_key and self.consumer_secret)

    @property
    def connected(self) -> bool:
        return bool(self._token) and self._token_day == et_today()

    def status(self) -> dict:
        now = datetime.now(NEW_YORK)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        from datetime import timedelta
        return {"configured": self.configured, "connected": self.connected, "env": self.env,
                "expires_utc": (midnight + timedelta(days=1)).astimezone(ZoneInfo("UTC")).isoformat()
                if self.connected else None,
                "waiting_for_code": self._request_token is not None, "error": self.last_error,
                "quote_status": self.quote_status, "realtime": self.quote_status in REALTIME}

    def _load(self) -> None:
        if not (self.session_file and self.session_file.exists()):
            return
        try:
            d = json.loads(self.session_file.read_text())
            if d.get("day") == et_today() and d.get("env") == self.env:
                self._token, self._token_secret, self._token_day = d["token"], d["secret"], d["day"]
                self._last_used = float(d.get("last_used", 0))
        except (ValueError, KeyError, OSError):
            pass

    def _save(self) -> None:
        if not self.session_file:
            return
        try:
            if not self._token:
                self.session_file.unlink(missing_ok=True)
                return
            self.session_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.session_file.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"token": self._token, "secret": self._token_secret, "day": self._token_day,
                           "env": self.env, "last_used": self._last_used}, f)
            os.replace(tmp, self.session_file)
        except OSError:
            pass

    def _oauth_get(self, path: str, token: str = "", token_secret: str = "", extra: dict | None = None) -> dict:
        url = f"{OAUTH}{path}"
        h = oauth_header("GET", url, self.consumer_key, self.consumer_secret, token, token_secret, extra=extra)
        r = self.s.get(url, headers={"Authorization": h}, timeout=15)
        if r.status_code == 401 and "request_token" in path:
            raise ETradeError(f"E*TRADE didn't accept the app key — check ETRADE_CONSUMER_KEY / "
                              f"ETRADE_CONSUMER_SECRET and that ETRADE_ENV ({self.env}) matches the key type")
        if r.status_code >= 400:
            detail = "" if "<html" in r.text.lower() else f": {r.text[:150]}"
            hint = " — the code may be wrong or expired; press Log in again" if "access_token" in path else ""
            raise ETradeError(f"E*TRADE login step failed (HTTP {r.status_code}){detail}{hint}")
        return dict(parse_qsl(r.text))

    def start_login(self) -> str:
        """Step 1: returns the E*TRADE page where the owner logs in and gets a verification code."""
        if not self.configured:
            raise ETradeError("E*TRADE keys are not set (ETRADE_CONSUMER_KEY / ETRADE_CONSUMER_SECRET)")
        with self._lock:
            d = self._oauth_get("/oauth/request_token", extra={"oauth_callback": "oob"})
            self._request_token = (d["oauth_token"], d["oauth_token_secret"])
            return f"{AUTHORIZE}?{urlencode({'key': self.consumer_key, 'token': d['oauth_token']})}"

    def finish_login(self, code: str) -> None:
        """Step 2: trade the verification code for today's access token."""
        code = code.strip()
        with self._lock:
            if not self._request_token:
                raise ETradeError("start the E*TRADE login first")
            if not code or len(code) > 20 or not code.isalnum():
                raise ETradeError("that doesn't look like an E*TRADE verification code")
            rt, rs = self._request_token
            d = self._oauth_get("/oauth/access_token", rt, rs, extra={"oauth_verifier": code})
            self._request_token = None
            self._token, self._token_secret = d["oauth_token"], d["oauth_token_secret"]
            self._token_day, self._last_used, self.last_error = et_today(), time.time(), ""
            self._account_key = ""
            self._save()

    def logout(self) -> None:
        with self._lock:
            if self.connected:
                try:
                    self._oauth_get("/oauth/revoke_access_token", self._token, self._token_secret)
                except Exception:
                    pass
            self._drop("logged out")

    def _drop(self, why: str) -> None:
        self._token = self._token_secret = self._token_day = ""
        self.last_error = why
        self._save()

    def _ensure(self) -> None:
        if not self.connected:
            if self._token:
                self._drop("today's E*TRADE login expired at midnight US Eastern")
            raise ETradeLoginNeeded("E*TRADE login needed today (Settings → E*TRADE → Log in)")
        if time.time() - self._last_used > IDLE_RENEW_SECONDS:
            try:
                self._oauth_get("/oauth/renew_access_token", self._token, self._token_secret)
            except ETradeError as e:
                self._drop(f"E*TRADE session couldn't be renewed: {e}")
                raise ETradeLoginNeeded("E*TRADE login needed again (the session was closed)") from None
            self._last_used = time.time()
            self._save()

    # ── signed API calls ──
    def _call(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        with self._lock:
            self._ensure()
            url = f"{self.api}{path}"
            h = oauth_header(method, url, self.consumer_key, self.consumer_secret, self._token,
                             self._token_secret, params=params)
            headers = {"Authorization": h, "Accept": "application/json"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            r = self.s.request(method, url, params=params, headers=headers,
                               data=json.dumps(body) if body is not None else None, timeout=15)
            if r.status_code == 401:
                self._drop("E*TRADE ended the session (HTTP 401)")
                raise ETradeLoginNeeded("E*TRADE login needed again (the session was closed)")
            self._last_used = time.time()
        if r.status_code == 204 or not r.text.strip():
            return {}
        try:
            d = r.json()
        except ValueError:
            raise ETradeError(f"HTTP {r.status_code}: {r.text[:200]}")
        if r.status_code >= 400:
            e = d.get("Error") or d
            raise ETradeError(f"E*TRADE error {e.get('code', r.status_code)}: {e.get('message', '')}")
        return d

    # ── market data ──
    def _quote_data(self, symbol: str) -> dict:
        d = self._call("GET", f"/v1/market/quote/{symbol}.json")
        data = (d.get("QuoteResponse") or {}).get("QuoteData") or []
        if not data:
            msgs = ((d.get("QuoteResponse") or {}).get("Messages") or {}).get("Message") or []
            raise ETradeError(f"{symbol}: no quote ({'; '.join(m.get('description', '') for m in msgs) or 'unknown symbol'})")
        self.quote_status = str(data[0].get("quoteStatus") or "")
        return data[0]

    def _quote_all(self, symbol: str) -> dict:
        return self._quote_data(symbol).get("All") or {}

    def realtime_quote(self, symbol: str) -> tuple[float, float, float, float] | None:
        """(last, age in seconds, bid, ask) if E*TRADE sent a real-time quote; None if it's delayed."""
        q = self._quote_data(symbol)
        if self.quote_status not in REALTIME:
            return None
        a = q.get("All") or {}
        when = float(a.get("timeOfLastTrade") or time.time())
        return (float(a.get("lastTrade") or 0), max(0.0, time.time() - when),
                float(a.get("bid") or 0), float(a.get("ask") or 0))

    def quote(self, symbol: str) -> tuple[float, float]:
        a = self._quote_all(symbol)
        return float(a.get("bid") or 0), float(a.get("ask") or 0)

    def ticker(self, symbol: str) -> tuple[float, float]:
        a = self._quote_all(symbol)
        when = float(a.get("timeOfLastTrade") or time.time())
        return float(a.get("lastTrade") or 0), max(0.0, time.time() - when)

    def price(self, symbol: str) -> float:
        return self.ticker(symbol)[0]

    # ── account ──
    def account_key(self) -> str:
        """The accountIdKey for ETRADE_ACCOUNT_ID, or the only brokerage account if there's one."""
        if self._account_key:
            return self._account_key
        d = self._call("GET", "/v1/accounts/list.json")
        accts = ((d.get("AccountListResponse") or {}).get("Accounts") or {}).get("Account") or []
        active = [a for a in accts if a.get("accountStatus", "ACTIVE") == "ACTIVE"]
        if self.account_id:
            pick = [a for a in active if str(a.get("accountId")) == self.account_id]
        else:
            pick = [a for a in active if a.get("institutionType", "BROKERAGE") == "BROKERAGE"]
        if len(pick) != 1:
            ends = ", ".join("…" + str(a.get("accountId", ""))[-4:] for a in active)
            raise ETradeError(f"set ETRADE_ACCOUNT_ID in .env to pick the account (found: {ends or 'none'})")
        self._account_key = pick[0]["accountIdKey"]
        return self._account_key

    def balance(self) -> dict:
        d = self._call("GET", f"/v1/accounts/{self.account_key()}/balance.json",
                       {"instType": "BROKERAGE", "realTimeNAV": "true"})
        b = d.get("BalanceResponse") or {}
        c = b.get("Computed") or {}
        rt = c.get("RealTimeValues") or {}
        return {"cash": float(c.get("cashAvailableForInvestment") or 0),
                "equity": float(rt.get("totalAccountValue") or c.get("netCash") or 0),
                "type": b.get("accountType", "")}

    def cash(self) -> float:
        return self.balance()["cash"]

    def holdings(self) -> dict[str, tuple[float, float]]:
        """symbol → (shares, average cost)."""
        out: dict[str, tuple[float, float]] = {}
        page = 1
        for _ in range(20):
            d = self._call("GET", f"/v1/accounts/{self.account_key()}/portfolio.json",
                           {"count": "100", "pageNumber": str(page)})
            ports = (d.get("PortfolioResponse") or {}).get("AccountPortfolio") or []
            more = False
            for p in ports:
                for pos in p.get("Position") or []:
                    prod = pos.get("Product") or {}
                    if prod.get("securityType", "EQ") != "EQ":
                        continue
                    sym = prod.get("symbol") or pos.get("symbolDescription")
                    out[sym] = (float(pos.get("quantity") or 0), float(pos.get("costPerShare") or pos.get("pricePaid") or 0))
                more = more or bool(p.get("nextPageNo"))
            if not more:
                break
            page += 1
        return out

    # ── orders ──
    def _order_body(self, side: str, symbol: str, qty: int, limit: float, client_id: str) -> dict:
        return {"orderType": "EQ", "clientOrderId": client_id, "Order": [{
            "allOrNone": "false", "priceType": "LIMIT", "orderTerm": "GOOD_FOR_DAY", "marketSession": "REGULAR",
            "limitPrice": f"{limit:.2f}", "Instrument": [{
                "Product": {"securityType": "EQ", "symbol": symbol},
                "orderAction": "BUY" if side == "buy" else "SELL",
                "quantityType": "QUANTITY", "quantity": str(int(qty))}]}]}

    def limit_order(self, side: str, symbol: str, qty: int, limit: float) -> str:
        """Preview, then place, a day limit order. Returns the order id."""
        if qty <= 0:
            raise ETradeError(f"{symbol}: quantity must be at least 1 share")
        key, cid = self.account_key(), secrets.token_hex(8)
        body = self._order_body(side, symbol, qty, limit, cid)
        prev = self._call("POST", f"/v1/accounts/{key}/orders/preview.json", body={"PreviewOrderRequest": body})
        ids = (prev.get("PreviewOrderResponse") or {}).get("PreviewIds") or []
        if not ids:
            raise ETradeError(f"order preview rejected: {prev}")
        placed = self._call("POST", f"/v1/accounts/{key}/orders/place.json",
                            body={"PlaceOrderRequest": {**body, "PreviewIds": [{"previewId": ids[0]["previewId"]}]}})
        oids = (placed.get("PlaceOrderResponse") or {}).get("OrderIds") or []
        if not oids:
            raise ETradeError(f"order not placed: {placed}")
        return str(oids[0]["orderId"])

    def cancel(self, order_id: str) -> None:
        self._call("PUT", f"/v1/accounts/{self.account_key()}/orders/cancel.json",
                   body={"CancelOrderRequest": {"orderId": int(order_id)}})
