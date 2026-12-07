"""Coinbase (crypto) and E*TRADE (US stocks) connectors, and how the bot routes their symbols."""
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import jwt
import pandas as pd
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.brokers import etrade as etrade_mod
from app.brokers.coinbase import CoinbaseClient, CoinbaseError
from app.brokers.etrade import ETradeClient, ETradeError, ETradeLoginNeeded, oauth_header
from app.config import Config, Secrets, SymbolCfg, is_crypto, is_us_stock, is_usd
from app.execution import LiveExecutor
from app.market import MarketData, market_open
from app.risk import round_qty

NY = ZoneInfo("America/New_York")


class Resp:
    def __init__(self, data, status=200, text=None):
        self._d, self.status_code = data, status
        self.text = text if text is not None else json.dumps(data)

    def json(self):
        if isinstance(self._d, str):
            raise ValueError
        return self._d


# ── classification ───────────────────────────────────────────
def test_markets_are_classified():
    assert is_crypto("coinbase") and is_usd("coinbase") and not is_us_stock("coinbase")
    assert is_us_stock("etrade") and is_usd("etrade") and not is_crypto("etrade")
    assert round_qty(0.123456789, "coinbase") == 0.12345678 and round_qty(3.9, "etrade") == 3
    assert market_open("coinbase")
    assert market_open("etrade", datetime(2026, 11, 20, 10, 0, tzinfo=NY))       # Friday 10:00 New York
    assert not market_open("etrade", datetime(2026, 11, 20, 16, 30, tzinfo=NY))  # after the close
    assert not market_open("etrade", datetime(2026, 11, 21, 11, 0, tzinfo=NY))   # Saturday


# ── Coinbase ─────────────────────────────────────────────────
class FakeCoinbase:
    """Answers like api.coinbase.com and records every call."""

    def __init__(self, hours=1000):
        self.calls, self.hours = [], hours
        self.now = (int(time.time()) // 3600) * 3600
        self.orders = {}

    def _answer(self, method, url, params, headers, body):
        path = url.split("api.coinbase.com")[1]
        self.calls.append((method, path, dict(params or {}), dict(headers or {}), body))
        if path.endswith("/candles"):
            start, end = int(params["start"]), int(params["end"])
            ts = [t for t in range(self.now - 3600 * self.hours, self.now + 1, 3600) if start <= t <= end]
            return Resp({"candles": [{"start": str(t), "open": "1", "high": "2", "low": "0.5",
                                      "close": str(t // 3600), "volume": "10"} for t in reversed(ts)]})
        if path.endswith("/ticker"):
            return Resp({"trades": [{"price": "60000.5", "time": datetime.now(timezone.utc).isoformat()}],
                         "best_bid": "60000", "best_ask": "60001"})
        if path.startswith("/api/v3/brokerage/market/products/"):
            return Resp({"product_id": "BTC-USD", "base_currency_id": "BTC", "quote_currency_id": "USD",
                         "base_increment": "0.00000001", "base_min_size": "0.00000001", "quote_min_size": "1",
                         "status": "online", "trading_disabled": False})
        if path == "/api/v3/brokerage/accounts":
            return Resp({"accounts": [
                {"currency": "USD", "available_balance": {"value": "1000"}, "hold": {"value": "0"}},
                {"currency": "BTC", "available_balance": {"value": "0.5"}, "hold": {"value": "0.1"}}],
                "has_next": False})
        if path == "/api/v3/brokerage/orders":
            oid = f"o{len(self.orders) + 1}"
            cfg = body["order_configuration"]["market_market_ioc"]
            if body["side"] == "BUY":
                self.orders[oid] = {"order_id": oid, "status": "FILLED", "filled_size": "0.00198",
                                    "average_filled_price": "60000", "filled_value": "118.8", "total_fees": "1.2"}
            else:
                self.orders[oid] = {"order_id": oid, "status": "FILLED", "filled_size": cfg["base_size"],
                                    "average_filled_price": "61000", "total_fees": "0.5"}
            return Resp({"success": True, "success_response": {"order_id": oid}})
        if path.startswith("/api/v3/brokerage/orders/historical/"):
            return Resp({"order": self.orders[path.rsplit("/", 1)[1]]})
        return Resp({"error": "NOT_FOUND", "message": path}, 404)

    def get(self, url, params=None, headers=None, timeout=None):
        return self._answer("GET", url, params, headers, None)

    def request(self, method, url, params=None, headers=None, json=None, timeout=None):
        return self._answer(method, url, params, headers, json)


def ec_key():
    k = ec.generate_private_key(ec.SECP256R1())
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()).decode()
    return k, pem


def test_coinbase_signs_requests_with_a_short_lived_jwt():
    k, pem = ec_key()
    name = "organizations/abc/apiKeys/def"
    s = FakeCoinbase()
    c = CoinbaseClient(name, pem.replace("\n", "\\n"), session=s)     # .env-style escaped newlines work
    assert c.free("USD") == 1000
    method, path, _, headers, _ = s.calls[-1]
    tok = headers["Authorization"].split()[1]
    claims = jwt.decode(tok, k.public_key(), algorithms=["ES256"])
    assert claims["sub"] == name and claims["iss"] == "cdp"
    assert claims["uri"] == "GET api.coinbase.com/api/v3/brokerage/accounts"
    assert claims["exp"] - claims["nbf"] <= 120
    assert jwt.get_unverified_header(tok)["kid"] == name


def test_coinbase_without_keys_refuses_account_calls_but_serves_prices():
    c = CoinbaseClient(session=FakeCoinbase())
    assert c.price("BTC-USD") == 60000.5 and c.quote("BTC-USD") == (60000, 60001)
    with pytest.raises(CoinbaseError, match="not set"):
        c.balances()


def test_coinbase_candles_page_back_and_merge_4h():
    s = FakeCoinbase(hours=1000)
    c = CoinbaseClient(session=s)
    df = c.candles("BTC-USD", "60m", 500)
    assert len(df) == 500 and df.index.is_monotonic_increasing
    assert sum(1 for x in s.calls if x[1].endswith("/candles")) >= 2           # 300 per page
    h4 = c.candles("BTC-USD", "240m", 50)
    assert len(h4) == 50
    hours = {int(ts[11:13]) for ts in h4.index}
    assert hours <= {1, 5, 9, 13, 17, 21}                                      # UTC 4-hour buckets, shown in KST
    assert h4["volume"].iloc[-2] == 40                                         # four 1-hour candles merged


def test_coinbase_live_orders_through_the_executor():
    _, pem = ec_key()
    s = FakeCoinbase()
    c = CoinbaseClient("k", pem, session=s)
    cfg = Config(trading_mode="live", symbols=[])
    ex = LiveExecutor(cfg, None, None, coinbase=c, fx=lambda: 1400.0)
    sym = SymbolCfg("BTC-USD", "coinbase", "60m")
    f = ex.buy(sym, 0.002, 60000, 1400.0)
    assert f.ok and f.qty == pytest.approx(0.00198) and f.fee_krw == pytest.approx(1.2 * 1400)
    order = [x for x in s.calls if x[1] == "/api/v3/brokerage/orders"][-1][4]
    assert order["order_configuration"]["market_market_ioc"]["quote_size"] == "120.00"
    f = ex.sell(sym, 5.0, 61000, 1400.0)                                       # never sells more than held
    assert f.ok and f.qty == pytest.approx(0.6)
    assert ex.cash_krw("coinbase") == pytest.approx(1000 * 1400)


# ── E*TRADE ──────────────────────────────────────────────────
def test_oauth_signature_matches_the_reference_example():
    # The worked example from Twitter's OAuth 1.0a docs (a widely used test vector).
    h = oauth_header("POST", "https://api.twitter.com/1.1/statuses/update.json",
                     "xvz1evFS4wEEPTGEFPHBog", "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw",
                     "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb", "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE",
                     params={"include_entities": "true", "status": "Hello Ladies + Gentlemen, a signed OAuth request!"},
                     nonce="kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg", timestamp=1318622958)
    assert 'oauth_signature="hCtSmYh%2BiHYCEqBWrE7C7hYmtUk%3D"' in h          # = hCtSmYh+iHYCEqBWrE7C7hYmtUk=


class FakeETrade:
    """Answers like api.etrade.com / apisb.etrade.com."""

    def __init__(self, shares=0):
        self.calls, self.shares, self.orders, self.fill = [], shares, [], True
        self.quote_status = "REALTIME"

    def _answer(self, method, url, params=None, headers=None, data=None):
        p = urlparse(url)
        self.calls.append((method, p.path, dict(params or {}), dict(headers or {}), data))
        if p.path == "/oauth/request_token":
            return Resp(None, text="oauth_token=REQ&oauth_token_secret=REQSEC&oauth_callback_confirmed=true")
        if p.path == "/oauth/access_token":
            return Resp(None, text="oauth_token=ACC&oauth_token_secret=ACCSEC")
        if p.path in ("/oauth/renew_access_token", "/oauth/revoke_access_token"):
            return Resp(None, text="Access Token has been renewed")
        if p.path.startswith("/v1/market/quote/"):
            return Resp({"QuoteResponse": {"QuoteData": [{"quoteStatus": self.quote_status, "All": {
                "lastTrade": 190.5, "bid": 190.4, "ask": 190.6, "timeOfLastTrade": int(time.time()) - 3}}]}})
        if p.path == "/v1/accounts/list.json":
            return Resp({"AccountListResponse": {"Accounts": {"Account": [
                {"accountId": "12345678", "accountIdKey": "KEY1", "accountStatus": "ACTIVE",
                 "institutionType": "BROKERAGE"}]}}})
        if p.path.endswith("/balance.json"):
            return Resp({"BalanceResponse": {"accountType": "CASH", "Computed": {
                "cashAvailableForInvestment": 5000.0, "RealTimeValues": {"totalAccountValue": 9000.0}}}})
        if p.path.endswith("/portfolio.json"):
            if not self.shares:
                return Resp(None, 204, text="")
            return Resp({"PortfolioResponse": {"AccountPortfolio": [{"Position": [
                {"symbolDescription": "AAPL", "quantity": self.shares, "costPerShare": 180.0,
                 "Product": {"symbol": "AAPL", "securityType": "EQ"}}]}]}})
        if p.path.endswith("/orders/preview.json"):
            return Resp({"PreviewOrderResponse": {"PreviewIds": [{"previewId": 99}]}})
        if p.path.endswith("/orders/place.json"):
            body = json.loads(data)["PlaceOrderRequest"]
            ins = body["Order"][0]["Instrument"][0]
            self.orders.append((ins["orderAction"], int(ins["quantity"]), body["Order"][0]["limitPrice"]))
            if self.fill:
                self.shares += int(ins["quantity"]) * (1 if ins["orderAction"] == "BUY" else -1)
            return Resp({"PlaceOrderResponse": {"OrderIds": [{"orderId": 555}]}})
        if p.path.endswith("/orders/cancel.json"):
            return Resp({"CancelOrderResponse": {"orderId": 555}})
        return Resp({"Error": {"code": 404, "message": p.path}}, 404)

    def get(self, url, params=None, headers=None, timeout=None):
        return self._answer("GET", url, params, headers)

    def request(self, method, url, params=None, headers=None, data=None, timeout=None):
        return self._answer(method, url, params, headers, data)


def logged_in(tmp_path=None, **kw):
    s = FakeETrade(**kw)
    c = ETradeClient("ck", "cs", "sandbox", session_file=(tmp_path / "et.json") if tmp_path else None, session=s)
    url = c.start_login()
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://us.etrade.com/e/t/etws/authorize") and q == {"key": ["ck"], "token": ["REQ"]}
    c.finish_login("AB12C")
    return c, s


def test_etrade_daily_login(tmp_path, monkeypatch):
    c, s = logged_in(tmp_path)
    assert c.connected and c.status()["connected"]
    auth = [x for x in s.calls if x[1] == "/oauth/access_token"][0][3]["Authorization"]
    assert 'oauth_verifier="AB12C"' in auth and 'oauth_token="REQ"' in auth
    assert (tmp_path / "et.json").exists()
    # a restart the same day picks the login back up
    again = ETradeClient("ck", "cs", "sandbox", session_file=tmp_path / "et.json", session=s)
    assert again.connected and again.price("AAPL") == 190.5
    assert s.calls[-1][1] == "/v1/market/quote/AAPL.json" and s.calls[-1][0] == "GET"
    # after midnight New York time it's gone
    monkeypatch.setattr(etrade_mod, "et_today", lambda: "2999-01-01")
    assert not again.connected
    with pytest.raises(ETradeLoginNeeded):
        again.price("AAPL")
    assert not (tmp_path / "et.json").exists()


def test_etrade_bad_code_and_renewal():
    s = FakeETrade()
    c = ETradeClient("ck", "cs", "sandbox", session=s)
    with pytest.raises(ETradeError, match="start the E\\*TRADE login"):
        c.finish_login("AB12C")
    c.start_login()
    with pytest.raises(ETradeError, match="verification code"):
        c.finish_login("not a code!")
    c.finish_login("XYZ99")
    c._last_used = time.time() - 3 * 3600                       # idle for 3 hours
    c.quote("AAPL")
    paths = [x[1] for x in s.calls]
    assert paths[-2:] == ["/oauth/renew_access_token", "/v1/market/quote/AAPL.json"]


def test_etrade_without_keys():
    c = ETradeClient()
    assert not c.configured and not c.connected
    with pytest.raises(ETradeError, match="keys are not set"):
        c.start_login()


def test_etrade_live_orders_through_the_executor(monkeypatch):
    monkeypatch.setattr("app.execution.time.sleep", lambda s: None)
    c, s = logged_in()
    cfg = Config(trading_mode="live", symbols=[])
    ex = LiveExecutor(cfg, None, None, etrade=c, fx=lambda: 1400.0)
    ex.etrade_wait_seconds = 0.05
    sym = SymbolCfg("AAPL", "etrade", "day")
    f = ex.buy(sym, 3, 190.0, 1400.0)
    assert f.ok and f.qty == 3 and f.order_id == "555"
    assert s.orders[-1] == ("BUY", 3, "190.95")                              # marketable limit, 0.5% through
    assert ex.cash_krw("etrade") == 5000 * 1400
    f = ex.sell(sym, 10, 200.0, 1400.0)                                       # only what's held
    assert f.ok and f.qty == 3 and s.orders[-1] == ("SELL", 3, "199.00")
    s.fill = False
    f = ex.buy(sym, 2, 190.0, 1400.0)
    assert not f.ok and "cancelled" in f.message
    assert any(x[1].endswith("/orders/cancel.json") for x in s.calls)


def test_etrade_order_without_login_is_refused():
    ex = LiveExecutor(Config(trading_mode="live", symbols=[]), None, None,
                      etrade=ETradeClient("ck", "cs", session=FakeETrade()))
    f = ex.buy(SymbolCfg("AAPL", "etrade", "day"), 1, 190.0, 1400.0)
    assert not f.ok and "login" in f.message


class FakeYahoo:
    def __init__(self):
        self.calls = []

    def daily(self, symbol, bars=200):
        self.calls.append(("daily", symbol))
        days = pd.bdate_range(end=datetime.now(NY).date(), periods=bars)
        return pd.DataFrame({"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 100.0},
                            index=pd.Index([d.strftime("%Y%m%d") for d in days], name="ts"))

    def ticker(self, symbol):
        self.calls.append(("ticker", symbol))
        return 188.0, 5.0

    def price(self, symbol):
        return self.ticker(symbol)[0]


def test_etrade_symbols_use_yahoo_until_logged_in():
    y = FakeYahoo()
    s_et = FakeETrade()
    et = ETradeClient("ck", "cs", "live", session=s_et)
    md = MarketData(Config(symbols=[]), yahoo=y, etrade=et, calendar=object())
    s = SymbolCfg("AAPL", "etrade", "day")
    assert md.price(s) == 188.0 and md.spread_pct(s) is None                  # paper: no login needed
    df, forming = md.candles(s, 50)
    assert len(df) == 50 and ("daily", "AAPL") in y.calls
    et.start_login()
    et.finish_login("ABC12")
    md._cache.clear()
    assert md.price(s) == 190.5 and md.spread_pct(s) == pytest.approx(0.105, abs=0.001)
    assert md.price_age(s) < 60 and et.status()["realtime"]


def test_etrade_sandbox_login_keeps_yahoo_prices():
    """The sandbox only sends sample data, so its quotes must never price paper trades."""
    y = FakeYahoo()
    s_et = FakeETrade()
    et = ETradeClient("ck", "cs", "sandbox", session=s_et)
    md = MarketData(Config(symbols=[]), yahoo=y, etrade=et, calendar=object())
    s = SymbolCfg("AAPL", "etrade", "day")
    et.start_login()
    et.finish_login("ABC12")
    assert et.connected
    assert md.price(s) == 188.0 and md.price_age(s) == 5.0 and md.spread_pct(s) is None
    assert not any(c[1].startswith("/v1/market/quote/") for c in s_et.calls)


def test_etrade_delayed_quotes_fall_back_to_yahoo():
    """Without the real-time market data agreement E*TRADE sends 15-minute-old quotes; using them
    would make every buy look stale, so the bot uses Yahoo until they turn real-time."""
    y = FakeYahoo()
    s_et = FakeETrade()
    s_et.quote_status = "DELAYED"
    et = ETradeClient("ck", "cs", "live", session=s_et)
    md = MarketData(Config(symbols=[]), yahoo=y, etrade=et, calendar=object())
    s = SymbolCfg("AAPL", "etrade", "day")
    et.start_login()
    et.finish_login("ABC12")
    assert md.price(s) == 188.0 and md.price_age(s) == 5.0 and md.spread_pct(s) is None
    st = et.status()
    assert st["quote_status"] == "DELAYED" and not st["realtime"]
    s_et.quote_status = "REALTIME"
    md._cache.clear()
    assert md.price(s) == 190.5


def test_engine_pauses_etrade_in_live_mode_until_login_and_counts_day_trades():
    from tests.test_bot import make_engine, v_shape
    eng, _ = make_engine(v_shape()[:80])
    s = SymbolCfg("AAPL", "etrade", "day")
    assert eng.paused_reason(s) is None                                      # paper: Yahoo prices are enough
    eng.cfg.trading_mode = "live"
    eng.ex = LiveExecutor(eng.cfg, None, None, etrade=ETradeClient("ck", "cs", session=FakeETrade()))
    assert eng.paused_reason(s) == "E*TRADE login needed today"
    now = datetime.now(timezone.utc).isoformat()
    for sym in ("AAPL", "MSFT", "NVDA"):
        for side in ("BUY", "SELL"):
            eng.store.conn.execute("INSERT INTO trades (ts, key, symbol, market, side) VALUES (?, ?, ?, ?, ?)",
                                   (now, f"etrade:{sym}", sym, "etrade", side))
    eng.store.conn.execute("INSERT INTO trades (ts, key, symbol, market, side) VALUES (?, ?, ?, ?, ?)",
                           (now, "coinbase:BTC-USD", "BTC-USD", "coinbase", "BUY"))
    assert eng.day_trades() == 3


def test_etrade_login_endpoints():
    from app.server import build_app
    from tests.test_bot import make_engine, v_shape
    eng, _ = make_engine(v_shape()[:80])
    eng.data.etrade = ETradeClient("ck", "cs", session=FakeETrade())
    with TestClient(build_app(eng.cfg, eng, run_loop=False)) as c:
        h = {"Authorization": "Bearer " + c.post("/api/login", json={"token": "secret"}).json()["session"]}
        assert c.post("/api/etrade/login").status_code == 401                 # needs the dashboard login
        st = c.get("/api/etrade", headers=h).json()
        assert st["configured"] and not st["connected"]
        assert c.post("/api/etrade/login", headers=h).json()["url"].startswith("https://us.etrade.com/")
        assert c.post("/api/etrade/verify", headers=h, json={"code": "bad code!"}).status_code == 400
        assert c.post("/api/etrade/verify", headers=h, json={"code": "AB12C"}).json()["connected"]
        assert c.get("/api/status", headers=h).json()["etrade"]["connected"]
        assert not c.post("/api/etrade/logout", headers=h).json()["connected"]
