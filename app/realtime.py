"""Real-time stop protection between the bot's once-a-minute checks.

• Crypto positions: a live WebSocket price feed per exchange. Every tick is checked against the
  position's stop, so a crash is acted on within seconds, day or night.
    - Upbit:    wss://api.upbit.com/websocket/v1           (ticker)
    - Coinbase: wss://advanced-trade-ws.coinbase.com       (ticker + heartbeats, public, no keys)
    - Binance:  wss://stream.binance.com:9443/stream       (aggTrade, combined streams)
• KIS / E*TRADE positions (stocks): prices checked every 10 seconds while the market is open.
• If a crypto feed is down or silent for FEED_STALE seconds, its positions fall back to that 10-second
  polling until the feed is back.

Only stops, break-even and the trailing stop are handled here; entries still happen in the normal loop.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid

log = logging.getLogger("tradebot")
UPBIT_WS = "wss://api.upbit.com/websocket/v1"
COINBASE_WS = "wss://advanced-trade-ws.coinbase.com"
BINANCE_WS = "wss://stream.binance.com:9443/stream"
FEED_STALE = 60.0     # seconds without a price before a feed's positions are polled instead
RESUBSCRIBE = 30.0    # how often each feed checks whether the set of held coins changed


def _load(raw):
    return json.loads(raw if isinstance(raw, str) else raw.decode())


# ── message parsers: raw frame → list of (symbol as in config, last price) ──
def parse_upbit_tick(raw) -> tuple[str, float] | None:
    try:
        d = _load(raw)
        return d["code"], float(d["trade_price"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def parse_coinbase_ticks(raw) -> list[tuple[str, float]]:
    """Advanced Trade `ticker` message → [(product_id, price)]. Heartbeats and acks give []."""
    try:
        d = _load(raw)
        if d.get("channel") != "ticker":
            return []
        out = []
        for ev in d.get("events") or []:
            for t in ev.get("tickers") or []:
                out.append((t["product_id"], float(t["price"])))
        return out
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def parse_binance_tick(raw) -> tuple[str, float] | None:
    """Combined-stream aggTrade frame ({"stream": ..., "data": {...}}) or a raw aggTrade payload."""
    try:
        d = _load(raw)
        d = d.get("data", d)
        if d.get("e") not in ("aggTrade", "trade"):
            return None
        return d["s"].upper(), float(d["p"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


# ── one live feed per exchange ──
class Feed:
    """How to connect to one exchange's price feed. Subclasses fill in url / subscribe / parse."""
    market = ""
    name = ""

    def __init__(self):
        self.last_tick: float | None = None
        self.status = "starting"

    def url(self, codes: list[str]) -> str:
        raise NotImplementedError

    def subscribe(self, codes: list[str]) -> list[str]:
        """Messages to send after connecting (as text)."""
        return []

    def parse(self, raw) -> list[tuple[str, float]]:
        raise NotImplementedError

    def healthy(self, now: float | None = None) -> bool:
        return self.last_tick is not None and (now or time.time()) - self.last_tick < FEED_STALE


class UpbitFeed(Feed):
    market, name = "upbit", "Upbit"

    def url(self, codes):
        return UPBIT_WS

    def subscribe(self, codes):
        return [json.dumps([{"ticket": str(uuid.uuid4())}, {"type": "ticker", "codes": codes},
                            {"format": "DEFAULT"}])]

    def parse(self, raw):
        t = parse_upbit_tick(raw)
        return [t] if t else []


class CoinbaseFeed(Feed):
    market, name = "coinbase", "Coinbase"

    def url(self, codes):
        return COINBASE_WS

    def subscribe(self, codes):
        # heartbeats keep the connection open when a quiet coin has no trades for a while
        return [json.dumps({"type": "subscribe", "channel": "ticker", "product_ids": codes}),
                json.dumps({"type": "subscribe", "channel": "heartbeats"})]

    def parse(self, raw):
        return parse_coinbase_ticks(raw)


class BinanceFeed(Feed):
    market, name = "binance", "Binance"

    def url(self, codes):
        return BINANCE_WS + "?streams=" + "/".join(f"{c.lower()}@aggTrade" for c in codes)

    def parse(self, raw):
        t = parse_binance_tick(raw)
        return [t] if t else []


FEEDS = (UpbitFeed, CoinbaseFeed, BinanceFeed)


class StopWatcher(threading.Thread):
    def __init__(self, engine, kis_every: float = 10.0, feeds=None):
        super().__init__(daemon=True, name="stop-watcher")
        self.e = engine
        self.kis_every = kis_every
        self._halt = threading.Event()
        self.feeds: dict[str, Feed] = {f.market: f for f in (feeds or [cls() for cls in FEEDS])}
        self._demo_status: str | None = None

    # ── status for the dashboard ──
    @property
    def status(self) -> str:
        if self._demo_status:
            return self._demo_status
        busy = [f"{f.name}: {f.status}" for f in self.feeds.values() if not f.status.startswith("no positions")]
        return "; ".join(busy) or "no crypto positions — live feeds idle"

    @property
    def last_ws_tick(self) -> float | None:
        ticks = [f.last_tick for f in self.feeds.values() if f.last_tick]
        return max(ticks) if ticks else None

    def stop(self) -> None:
        self._halt.set()

    def _swing_keys(self, market_filter) -> list:
        return [p for p in self.e.swing_positions() if market_filter(p.market)]

    def _codes(self, market: str) -> list[str]:
        """Coins to watch: held positions plus coins with a resting limit buy (maker orders fill on live ticks)."""
        pending = getattr(self.e, "pending_order", lambda k: None)
        cfg = getattr(self.e, "cfg", None)
        waiting = {s.symbol for s in (cfg.symbols if cfg else []) if s.market == market and pending(s.key)}
        return sorted({p.symbol for p in self._swing_keys(lambda m: m == market)} | waiting)

    def run(self) -> None:
        threading.Thread(target=self._poll_loop, daemon=True, name="stop-poll").start()
        if self.e.data.demo:
            self._demo_status = "demo: polling every few seconds"
            return
        for feed in self.feeds.values():
            threading.Thread(target=self._feed_loop, args=(feed,), daemon=True,
                             name=f"stop-feed-{feed.market}").start()
        self._halt.wait()

    def _feed_loop(self, feed: Feed) -> None:
        while not self._halt.is_set():
            codes = self._codes(feed.market)
            if not codes:
                feed.status = "no positions — live feed idle"
                self._halt.wait(15)
                continue
            try:
                self._ws_session(feed, codes)
            except Exception as ex:
                feed.status = f"live feed reconnecting ({type(ex).__name__})"
                log.warning("%s live feed error: %s", feed.name, ex)
                self._halt.wait(5)

    def _connect(self, url: str):
        from websockets.sync.client import connect
        return connect(url, open_timeout=10, ping_interval=60, max_size=2 ** 22)

    def _ws_session(self, feed: Feed, codes: list[str]) -> None:
        with self._connect(feed.url(codes)) as ws:
            for msg in feed.subscribe(codes):
                ws.send(msg)
            feed.status = f"live feed on {', '.join(codes)}"
            started = time.time()
            while not self._halt.is_set():
                raw = ws.recv(timeout=30)
                for code, price in feed.parse(raw):
                    feed.last_tick = time.time()
                    self.e.fast_check(f"{feed.market}:{code}", price)
                # re-subscribe when the set of held coins changes
                if time.time() - started > RESUBSCRIBE:
                    if self._codes(feed.market) != codes:
                        return
                    started = time.time()

    def _polled(self, market: str, demo: bool) -> bool:
        """Poll this market's positions? Stocks always; crypto only when its live feed is down or silent."""
        if demo:
            return True
        feed = self.feeds.get(market)
        return feed is None or not feed.healthy()

    def _poll_loop(self) -> None:
        demo = bool(self.e.data.demo)
        while not self._halt.is_set():
            every = 3.0 if demo else self.kis_every
            for p in self._swing_keys(lambda m: self._polled(m, demo)):
                s = self.e.cfg.symbol(p.key)
                try:
                    if s and self.e.data.is_open(s):
                        self.e.fast_check(p.key, self.e.data.price(s))
                except Exception as ex:
                    log.warning("fast stop check %s failed: %s", p.key, ex)
            self._halt.wait(every)
