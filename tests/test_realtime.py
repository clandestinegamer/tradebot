"""Live WebSocket price feeds for real-time stops: Upbit, Coinbase and Binance."""
import json
import time
from types import SimpleNamespace

from app.config import SymbolCfg
from app.models import Position
from app.realtime import (FEED_STALE, BinanceFeed, CoinbaseFeed, StopWatcher, UpbitFeed, parse_binance_tick,
                          parse_coinbase_ticks)
from tests.test_bot import make_engine, v_shape


def cb_ticker(product, price, kind="update"):
    return json.dumps({"channel": "ticker", "timestamp": "2026-12-07T12:00:00Z", "sequence_num": 3,
                       "events": [{"type": kind, "tickers": [{"type": "ticker", "product_id": product,
                                                              "price": str(price)}]}]})


def bn_trade(symbol, price):
    return json.dumps({"stream": f"{symbol.lower()}@aggTrade",
                       "data": {"e": "aggTrade", "E": 1, "s": symbol, "p": str(price), "q": "0.1"}})


# ── parsing ──────────────────────────────────────────────────
def test_coinbase_ticker_parsing():
    assert parse_coinbase_ticks(cb_ticker("BTC-USD", 97123.45)) == [("BTC-USD", 97123.45)]
    two = json.loads(cb_ticker("BTC-USD", 1))
    two["events"][0]["tickers"].append({"type": "ticker", "product_id": "ETH-USD", "price": "3500.5"})
    assert parse_coinbase_ticks(json.dumps(two).encode()) == [("BTC-USD", 1.0), ("ETH-USD", 3500.5)]
    # heartbeats, subscription acks and junk carry no price
    assert parse_coinbase_ticks('{"channel":"heartbeats","events":[{"heartbeat_counter":5}]}') == []
    assert parse_coinbase_ticks('{"channel":"subscriptions","events":[]}') == []
    assert parse_coinbase_ticks(b"not json") == []
    assert parse_coinbase_ticks('{"channel":"ticker","events":[{"tickers":[{"product_id":"X"}]}]}') == []


def test_binance_trade_parsing():
    assert parse_binance_tick(bn_trade("BTCUSDT", 97000.1)) == ("BTCUSDT", 97000.1)
    raw = json.dumps({"e": "aggTrade", "s": "ethusdt", "p": "3500"})  # single-stream payload, any case
    assert parse_binance_tick(raw.encode()) == ("ETHUSDT", 3500.0)
    assert parse_binance_tick('{"result":null,"id":1}') is None
    assert parse_binance_tick("garbage") is None


def test_feed_urls_and_subscriptions():
    cb = CoinbaseFeed()
    subs = [json.loads(m) for m in cb.subscribe(["BTC-USD", "ETH-USD"])]
    assert {"type": "subscribe", "channel": "ticker", "product_ids": ["BTC-USD", "ETH-USD"]} in subs
    assert any(s["channel"] == "heartbeats" for s in subs)
    assert cb.url(["BTC-USD"]).startswith("wss://advanced-trade-ws.coinbase.com")
    bn = BinanceFeed()
    assert bn.url(["BTCUSDT", "ETHUSDT"]).endswith("/stream?streams=btcusdt@aggTrade/ethusdt@aggTrade")
    assert bn.subscribe(["BTCUSDT"]) == []
    up = json.loads(UpbitFeed().subscribe(["KRW-BTC"])[0])
    assert up[1] == {"type": "ticker", "codes": ["KRW-BTC"]}


# ── watcher plumbing ─────────────────────────────────────────
class FakeWS:
    """Plays back frames, then stops the watcher (as if the connection were closed)."""
    def __init__(self, frames, watcher):
        self.frames, self.sent, self.w = list(frames), [], watcher

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def send(self, m): self.sent.append(m)

    def recv(self, timeout=None):
        if not self.frames:
            self.w.stop()
            return "{}"
        return self.frames.pop(0)


def watcher_with_frames(engine, frames):
    w = StopWatcher(engine)
    w.urls = []

    def connect(url):
        w.urls.append(url)
        w.ws = FakeWS(frames, w)
        return w.ws
    w._connect = connect
    return w


class RecordingEngine:
    def __init__(self, positions):
        self.checks = []
        self.data = SimpleNamespace(demo=False)
        self._pos = positions

    def swing_positions(self): return self._pos
    def fast_check(self, key, price): self.checks.append((key, price))


def pos(market, symbol):
    return SimpleNamespace(market=market, symbol=symbol, key=f"{market}:{symbol}")


def test_each_feed_routes_ticks_to_its_own_positions():
    eng = RecordingEngine([pos("coinbase", "BTC-USD"), pos("binance", "ETHUSDT"), pos("upbit", "KRW-BTC")])
    w = watcher_with_frames(eng, [cb_ticker("BTC-USD", 100), '{"channel":"heartbeats","events":[]}',
                                  cb_ticker("BTC-USD", 99.5)])
    w._ws_session(w.feeds["coinbase"], w._codes("coinbase"))
    assert eng.checks == [("coinbase:BTC-USD", 100.0), ("coinbase:BTC-USD", 99.5)]
    assert w.feeds["coinbase"].healthy() and not w.feeds["binance"].healthy()
    assert "Coinbase: live feed on BTC-USD" in w.status

    eng.checks.clear()
    w = watcher_with_frames(eng, [bn_trade("ETHUSDT", 3500)])
    w._ws_session(w.feeds["binance"], w._codes("binance"))
    assert w.urls == ["wss://stream.binance.com:9443/stream?streams=ethusdt@aggTrade"]
    assert eng.checks == [("binance:ETHUSDT", 3500.0)]


def test_polling_covers_a_silent_feed_and_stocks():
    w = StopWatcher(RecordingEngine([]))
    assert w._polled("kis", demo=False)                 # stocks: always polled
    assert w._polled("coinbase", demo=False)            # no live price yet → polled
    w.feeds["coinbase"].last_tick = time.time()
    assert not w._polled("coinbase", demo=False)        # live feed is flowing → not polled
    w.feeds["coinbase"].last_tick = time.time() - FEED_STALE - 1
    assert w._polled("coinbase", demo=False)            # gone quiet → back to polling
    assert w._polled("binance", demo=True)
    assert "Coinbase: starting" in w.status
    for f in w.feeds.values():
        f.status = "no positions — live feed idle"
    assert w.status == "no crypto positions — live feeds idle"


# ── end to end: a Coinbase trailing stop fires on a live tick ─
def test_coinbase_trailing_stop_fires_on_tick():
    eng, _ = make_engine(v_shape())
    eng.cfg.symbols.append(SymbolCfg("BTC-USD", "coinbase", "60m", "trend_rsi"))
    eng.store.save_position(Position("coinbase:BTC-USD", "BTC-USD", "coinbase", 0.01, 100.0, stop=90.0,
                                     target=0.0, opened_at="2026-12-07T00:00:00", initial_stop=90.0,
                                     highest=100.0, entry_atr=2.0))
    # rally to 120 drags the trailing stop up, then a dip below that stop sells within the same feed
    w = watcher_with_frames(eng, [cb_ticker("BTC-USD", 110), cb_ticker("BTC-USD", 120)])
    w._ws_session(w.feeds["coinbase"], ["BTC-USD"])
    raised = eng.store.position("coinbase:BTC-USD").stop
    assert raised > 90.0
    w = watcher_with_frames(eng, [cb_ticker("BTC-USD", raised - 0.5)])
    w._ws_session(w.feeds["coinbase"], ["BTC-USD"])
    assert eng.store.position("coinbase:BTC-USD") is None
    t = eng.store.trades()[0]
    assert "trailing stop" in t["reason"] and "[real-time]" in t["reason"]
