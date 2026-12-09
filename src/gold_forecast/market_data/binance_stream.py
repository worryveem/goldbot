"""Binance USDⓈ-M public WebSocket market streams for the live bot (read-only, no key).

REST polling of every symbol every 30 s (quote + latest bar + full history) costs request
weight that grows with the symbol count and shares the IP-wide limit with every other program
on the same IP (live incidents 2026-12-05 / 06: HTTP 429, then 418 bans). Here the live data
comes from two WebSocket connections, routed as Binance requires since 2026-04-23
(``/public`` for high-frequency data, ``/market`` for regular market data):

- ``wss://fstream.binance.com/public/stream``: ``<symbol>@bookTicker`` (best Bid / Ask, real
  time, pushed on every change of the top of the book);
- ``wss://fstream.binance.com/market/stream``: ``<symbol>@kline_<interval>`` (current bar
  every 250 ms, ``k.x`` true once the bar is closed).

Streams do not count as REST request weight. REST is used only for the history at start and
to fill closed bars the streams did not deliver (a reconnect, a bar whose closing message is
late): ``BinanceStreamSource`` keeps one closed-bar cache per symbol and asks REST only for
the missing tail, at most once per ``fill_retry_seconds``.

Limits respected (Binance documentation, USDⓈ-M market streams): at most 1024 streams per
connection; at most 10 messages per second sent by the client (``SUBSCRIBE`` batches of
``subscribe_batch`` streams, one every ``subscribe_interval_seconds``); a connection lives at
most 24 h (reconnected); the server pings every 3 min and the client library answers.
Reconnects back off (``reconnect_delays``), because IPs repeatedly disconnected may be banned.
A connection silent for ``silence_timeout_seconds`` is closed and reopened.

Nothing here can place an order: no key, no signature, no private stream (ARCH-001...008).
Quotes and bars are passed on unaltered; ``klines_to_frame`` validates the bars as for REST.
``websockets`` (base dependency) is imported lazily, only when a connection opens.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pandas as pd

from gold_forecast.data.quality import empty_candles
from gold_forecast.market_data.binance import (
    INTERVALS,
    BinanceConnectionError,
    BinanceDataError,
    BinanceFuturesMarketDataSource,
    _decimal,
    klines_to_frame,
)
from gold_forecast.market_data.models import RawTick, SymbolSpecification, Timeframe, require_utc

logger = logging.getLogger(__name__)

PUBLIC_STREAM_URL = "wss://fstream.binance.com/public/stream"
MARKET_STREAM_URL = "wss://fstream.binance.com/market/stream"
MAX_STREAMS_PER_CONNECTION = 1024
MAX_CLIENT_MESSAGES_PER_SECOND = 10
RECONNECT_DELAYS = (5.0, 10.0, 20.0, 40.0, 60.0)

# ws_connect(url) -> async context manager yielding an object with ``send(str)`` and
# ``recv() -> str | bytes`` coroutines (``websockets.asyncio.client.connect`` by default)
WsConnect = Callable[[str], Any]


def default_ws_connect(url: str) -> Any:  # noqa: ANN401
    """``websockets`` client connection (imported lazily)."""
    from websockets.asyncio.client import connect

    # the server pings every 3 min and the library answers; the client ping (every 60 s,
    # far below 10 messages / s) detects a dead TCP connection
    return connect(url, open_timeout=20, ping_interval=60, ping_timeout=30, max_queue=4096)


def parse_book_ticker(data: Mapping[str, Any]) -> tuple[str, RawTick]:
    """``(symbol, RawTick)`` of one ``bookTicker`` event (transaction time ``T``, UTC)."""
    if not isinstance(data, Mapping) or data.get("e") != "bookTicker":
        raise BinanceDataError(f"not a bookTicker event: {data!r:.200}")
    symbol = data.get("s")
    if not isinstance(symbol, str) or not symbol:
        raise BinanceDataError("bookTicker event without a symbol")
    when = data.get("T") or data.get("E")
    try:
        time_utc = pd.Timestamp(int(when), unit="ms", tz="UTC")
    except (TypeError, ValueError) as exc:
        raise BinanceDataError(f"bookTicker {symbol}: no usable time") from exc
    return symbol, RawTick(
        bid=_decimal(data.get("b"), "b"),
        ask=_decimal(data.get("a"), "a"),
        time_utc=time_utc,
        source="binance_book_ticker_stream",
    )


def parse_kline(data: Mapping[str, Any], timeframe: Timeframe) -> tuple[str, bool, list[Any]]:
    """``(symbol, closed, row)`` of one kline event; ``row`` has the REST ``klines`` layout."""
    if not isinstance(data, Mapping) or data.get("e") != "kline":
        raise BinanceDataError(f"not a kline event: {data!r:.200}")
    k = data.get("k")
    if not isinstance(k, Mapping):
        raise BinanceDataError("kline event without k")
    symbol = k.get("s") or data.get("s")
    if not isinstance(symbol, str) or not symbol:
        raise BinanceDataError("kline event without a symbol")
    if k.get("i") != INTERVALS[timeframe]:
        raise BinanceDataError(f"kline {symbol}: interval {k.get('i')!r}, expected {timeframe}")
    try:
        open_ms, close_ms, trades = int(k["t"]), int(k["T"]), int(k["n"])
    except (KeyError, TypeError, ValueError) as exc:
        raise BinanceDataError(f"kline {symbol}: malformed times") from exc
    bar_ms = int(timeframe.duration.total_seconds() * 1000)
    if open_ms % bar_ms or close_ms != open_ms + bar_ms - 1:
        raise BinanceDataError(f"kline {symbol} {open_ms} is not a UTC {timeframe.value} bar")
    closed = k.get("x")
    if not isinstance(closed, bool):
        raise BinanceDataError(f"kline {symbol}: x is not a boolean")
    row = [
        open_ms,
        k.get("o"),
        k.get("h"),
        k.get("l"),
        k.get("c"),
        k.get("v"),
        close_ms,
        k.get("q"),
        trades,
        k.get("V"),
        k.get("Q"),
        "0",
    ]
    return symbol, closed, row


def _batches(items: Sequence[str], size: int) -> list[list[str]]:
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


@dataclass
class _ConnectionStats:
    """Counters of one stream connection (read by ``BinanceStreamHub.stats``)."""

    name: str
    streams: int
    live: bool = False
    live_since_wall: float | None = None
    connects: int = 0
    disconnects: int = 0
    messages: int = 0
    bad_messages: int = 0
    last_message_mono: float | None = None
    last_error: str | None = None
    subscribe_errors: list[str] = field(default_factory=list)


class BinanceStreamHub:
    """Two public stream connections (bookTicker + kline) for many symbols, in one thread.

    ``start()`` runs an asyncio loop in a daemon thread; the bot thread reads the latest
    quote, the forming bar and the closed bars received since its last call (``drain``),
    under a lock. Connections reconnect on their own with a back-off.
    """

    def __init__(
        self,
        symbols: Iterable[str],
        timeframe: Timeframe,
        *,
        include_book_ticker: bool = True,
        allow_empty: bool = False,
        public_url: str = PUBLIC_STREAM_URL,
        market_url: str = MARKET_STREAM_URL,
        ws_connect: WsConnect = default_ws_connect,
        subscribe_batch: int = 100,
        subscribe_interval_seconds: float = 0.5,
        reconnect_delays: Sequence[float] = RECONNECT_DELAYS,
        silence_timeout_seconds: float = 90.0,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self.symbols = tuple(
            dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip())
        )
        if not self.symbols and not allow_empty:
            raise ValueError("at least one symbol is needed")
        if len(self.symbols) > MAX_STREAMS_PER_CONNECTION:
            raise ValueError(f"at most {MAX_STREAMS_PER_CONNECTION} symbols per connection")
        for url in (public_url, market_url):
            if not url.startswith("wss://") and not url.startswith("ws://127.0.0.1"):
                raise ValueError(f"stream URL must be wss://, got {url!r}")
        if not 0 < subscribe_batch <= 200:
            raise ValueError("subscribe_batch must be in (0, 200]")
        if not subscribe_interval_seconds >= 1.0 / (MAX_CLIENT_MESSAGES_PER_SECOND / 2):
            raise ValueError("subscribe_interval_seconds keeps the client below 5 messages / s")
        if not reconnect_delays or min(reconnect_delays) <= 0:
            raise ValueError("reconnect_delays must be positive")
        self.timeframe = Timeframe.parse(timeframe)
        self.interval = INTERVALS[self.timeframe]
        self.include_book_ticker = bool(include_book_ticker)
        self.public_url = public_url
        self.market_url = market_url
        self._ws_connect = ws_connect
        self._batch = subscribe_batch
        self._sub_interval = subscribe_interval_seconds
        self._delays = tuple(float(d) for d in reconnect_delays)
        self._silence = float(silence_timeout_seconds)
        self._monotonic = monotonic
        self._wall = wall
        self._lock = threading.Lock()
        self._quotes: dict[str, Mapping[str, Any]] = {}  # raw bookTicker events
        self._forming: dict[str, list[Any]] = {}
        self._closed: dict[str, dict[int, list[Any]]] = {s: {} for s in self.symbols}
        lower = [s.lower() for s in self.symbols]
        self._public = _ConnectionStats("public", len(lower) if self.include_book_ticker else 0)
        self._market = _ConnectionStats("market", len(lower))
        self._public_streams = (
            [f"{s}@bookTicker" for s in lower] if self.include_book_ticker else []
        )
        self._market_streams = [f"{s}@kline_{self.interval}" for s in lower]
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task[Any] | None = None
        self._public_queue: asyncio.Queue[tuple[str, list[str]]] | None = None
        self._market_queue: asyncio.Queue[tuple[str, list[str]]] | None = None
        self._closed_event = threading.Event()
        self._stopping = threading.Event()
        self._sub_id = 0
        self.clock_checked_mono: float | None = None  # shared REST clock check of the sources

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        """Start the stream thread (idempotent)."""
        if self._thread is not None:
            return
        self._stopping.clear()
        self._thread = threading.Thread(target=self._thread_main, name="binance-streams")
        self._thread.daemon = True
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Close the connections and join the thread (idempotent)."""
        self._stopping.set()
        loop, task = self._loop, self._task
        if loop is not None and task is not None and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(task.cancel)
        if self._thread is not None:
            self._thread.join(timeout)
        self._thread = None

    def wait_live(self, timeout: float) -> bool:
        """True once active stream connections have subscribed (or False at timeout)."""
        deadline = self._monotonic() + timeout
        while self._monotonic() < deadline:
            if self.is_live():
                return True
            time.sleep(0.1)
        return self.is_live()

    def update_symbols(self, symbols: Iterable[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Dynamically add / remove symbols on live streams without dropping the connection.

        Returns ``(added, removed)``. Sends paced ``SUBSCRIBE`` / ``UNSUBSCRIBE`` batches to the
        active WebSocket connection(s) and keeps the desired stream list updated for reconnects.
        """
        new_syms = tuple(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
        if len(new_syms) > MAX_STREAMS_PER_CONNECTION:
            raise ValueError(f"at most {MAX_STREAMS_PER_CONNECTION} symbols per connection")
        with self._lock:
            old_set = set(self.symbols)
            new_set = set(new_syms)
            added = tuple(s for s in new_syms if s not in old_set)
            removed = tuple(s for s in self.symbols if s not in new_set)
            if not added and not removed:
                return (), ()
            self.symbols = new_syms
            for s in added:
                self._closed.setdefault(s, {})
            for s in removed:
                self._closed.pop(s, None)
                self._forming.pop(s, None)
                self._quotes.pop(s, None)
            lower = [s.lower() for s in self.symbols]
            self._market_streams = [f"{s}@kline_{self.interval}" for s in lower]
            self._market.streams = len(self._market_streams)
            if self.include_book_ticker:
                self._public_streams = [f"{s}@bookTicker" for s in lower]
                self._public.streams = len(self._public_streams)
            loop = self._loop
            mkt_q = self._market_queue
            pub_q = self._public_queue

        if loop is not None and not loop.is_closed():
            if mkt_q is not None:
                if added:
                    params = [f"{s.lower()}@kline_{self.interval}" for s in added]
                    with contextlib.suppress(RuntimeError):
                        loop.call_soon_threadsafe(mkt_q.put_nowait, ("SUBSCRIBE", params))
                if removed:
                    params = [f"{s.lower()}@kline_{self.interval}" for s in removed]
                    with contextlib.suppress(RuntimeError):
                        loop.call_soon_threadsafe(mkt_q.put_nowait, ("UNSUBSCRIBE", params))
            if self.include_book_ticker and pub_q is not None:
                if added:
                    params = [f"{s.lower()}@bookTicker" for s in added]
                    with contextlib.suppress(RuntimeError):
                        loop.call_soon_threadsafe(pub_q.put_nowait, ("SUBSCRIBE", params))
                if removed:
                    params = [f"{s.lower()}@bookTicker" for s in removed]
                    with contextlib.suppress(RuntimeError):
                        loop.call_soon_threadsafe(pub_q.put_nowait, ("UNSUBSCRIBE", params))
        return added, removed

    def wait_closed_event(self, timeout: float) -> bool:
        """Wait up to ``timeout`` seconds for any closed kline event (clears flag on wake)."""
        fired = self._closed_event.wait(timeout)
        if fired:
            self._closed_event.clear()
        return fired

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            self._task = loop.create_task(self._run())
            with contextlib.suppress(asyncio.CancelledError):
                loop.run_until_complete(self._task)
        finally:
            pending = asyncio.all_tasks(loop)  # library keep-alive tasks of the connections
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()

    async def _run(self) -> None:
        self._market_queue = asyncio.Queue()
        if self.include_book_ticker:
            self._public_queue = asyncio.Queue()
            await asyncio.gather(
                self._connection(self._public, self.public_url, is_public=True),
                self._connection(self._market, self.market_url, is_public=False),
            )
        else:
            await self._connection(self._market, self.market_url, is_public=False)

    def _desired_streams(self, *, is_public: bool) -> list[str]:
        with self._lock:
            return list(self._public_streams if is_public else self._market_streams)

    async def _send_batches(self, ws: Any, method: str, streams: list[str]) -> None:  # noqa: ANN401
        for batch in _batches(streams, self._batch):
            self._sub_id += 1
            message = {"method": method, "params": batch, "id": self._sub_id}
            await ws.send(json.dumps(message))
            await asyncio.sleep(self._sub_interval)

    async def _command_sender(
        self,
        ws: Any,  # noqa: ANN401
        queue: asyncio.Queue[tuple[str, list[str]]],
        st: _ConnectionStats,
        *,
        is_public: bool,
    ) -> None:
        while not self._stopping.is_set():
            method, params = await queue.get()
            if not params:
                continue
            await self._send_batches(ws, method, params)
            logger.info("Binance %s stream %s: %d stream(s)", st.name, method, len(params))
            if method == "UNSUBSCRIBE" and not self._desired_streams(is_public=is_public):
                return

    async def _connection(self, st: _ConnectionStats, url: str, *, is_public: bool) -> None:
        queue = self._public_queue if is_public else self._market_queue
        assert queue is not None
        attempt = 0
        while not self._stopping.is_set():
            streams = self._desired_streams(is_public=is_public)
            if not streams:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(queue.get(), timeout=1.0)
                continue
            opened = self._monotonic()
            sender_task: asyncio.Task[Any] | None = None
            try:
                st.connects += 1
                async with self._ws_connect(url) as ws:
                    # Drop queued deltas before sending the full current stream snapshot
                    while not queue.empty():
                        with contextlib.suppress(asyncio.QueueEmpty):
                            queue.get_nowait()
                    streams = self._desired_streams(is_public=is_public)
                    if not streams:
                        continue
                    await self._send_batches(ws, "SUBSCRIBE", streams)
                    with self._lock:
                        st.live = True
                        st.live_since_wall = self._wall()
                    logger.info("Binance %s stream live: %d stream(s)", st.name, len(streams))
                    sender_task = asyncio.create_task(
                        self._command_sender(ws, queue, st, is_public=is_public)
                    )
                    while not self._stopping.is_set():
                        if sender_task.done():
                            exc = sender_task.exception()
                            if exc is not None:
                                raise exc
                            break  # all symbols unsubscribed -> idle wait cleanly
                        recv_task = asyncio.create_task(ws.recv())
                        done, _pending = await asyncio.wait(
                            {recv_task, sender_task},
                            timeout=self._silence,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if not done:
                            recv_task.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await recv_task
                            raise TimeoutError("stream silence timeout")
                        if recv_task in done:
                            raw = recv_task.result()
                            self._handle(st, raw)
                        else:
                            recv_task.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await recv_task
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - any failure reconnects (bounded back-off)
                st.last_error = f"{type(exc).__name__}: {exc}"[:300]
            finally:
                if sender_task is not None and not sender_task.done():
                    sender_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await sender_task
                with self._lock:
                    was_live = st.live
                    st.live = False
                    st.live_since_wall = None
                if was_live:
                    st.disconnects += 1
            if self._stopping.is_set() or not self._desired_streams(is_public=is_public):
                attempt = 0
                continue
            if self._monotonic() - opened > 120.0:
                attempt = 0  # the connection worked: start the back-off again
            delay = self._delays[min(attempt, len(self._delays) - 1)]
            attempt += 1
            logger.warning(
                "Binance %s stream closed (%s): reconnect in %.0f s",
                st.name,
                st.last_error,
                delay,
            )
            await asyncio.sleep(delay)

    # -- messages -------------------------------------------------------------

    def _handle(self, st: _ConnectionStats, raw: str | bytes) -> None:
        st.messages += 1
        st.last_message_mono = self._monotonic()
        try:
            message = json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            st.bad_messages += 1
            return
        if not isinstance(message, Mapping):
            st.bad_messages += 1
            return
        if "data" not in message:
            if message.get("error") is not None or ("id" in message and message.get("result")):
                st.subscribe_errors.append(str(message)[:300])
                logger.error("Binance %s subscription answer: %s", st.name, message)
            return
        data = message["data"]
        try:
            if st is self._public:
                # thousands of events per second with many symbols: keep the raw event, parse it
                # only when the bot reads the quote (one dict store, atomic)
                symbol = data.get("s") if isinstance(data, Mapping) else None
                if symbol in self._closed:
                    self._quotes[symbol] = data
                else:
                    st.bad_messages += symbol is None
            else:
                symbol, closed, row = parse_kline(data, self.timeframe)
                with self._lock:
                    if symbol not in self._closed:
                        return
                    if closed:
                        self._closed[symbol][row[0]] = row
                        forming = self._forming.get(symbol)
                        if forming is not None and forming[0] <= row[0]:
                            del self._forming[symbol]
                        self._closed_event.set()
                    else:
                        self._forming[symbol] = row
        except BinanceDataError as exc:
            st.bad_messages += 1
            logger.debug("Binance %s stream: unusable message (%s)", st.name, exc)

    # -- reads (bot thread) ---------------------------------------------------

    def quote(self, symbol: str) -> RawTick | None:
        """Latest best Bid / Ask received for ``symbol`` (None before the first one); an
        unusable event raises ``BinanceDataError`` (the service retries, then fails closed)."""
        data = self._quotes.get(symbol)
        if data is None:
            return None
        found, tick = parse_book_ticker(data)
        if found != symbol:
            raise BinanceDataError(f"bookTicker of {found!r} stored for {symbol!r}")
        return tick

    def forming(self, symbol: str) -> list[Any] | None:
        """Latest update of the bar still forming (REST row layout), if any."""
        with self._lock:
            row = self._forming.get(symbol)
            return None if row is None else list(row)

    def drain_closed(self, symbol: str) -> list[list[Any]]:
        """Closed bars received since the last call, oldest first (each returned once)."""
        with self._lock:
            rows = self._closed.get(symbol)
            if not rows:
                return []
            out = [rows[k] for k in sorted(rows)]
            rows.clear()
            return out

    def kline_live_since(self) -> float | None:
        """Wall time (epoch seconds) since the kline connection is subscribed, else None."""
        with self._lock:
            return self._market.live_since_wall if self._market.live else None

    def is_live(self) -> bool:
        """All configured stream connections are subscribed."""
        with self._lock:
            if self.include_book_ticker:
                return self._public.live and self._market.live
            return self._market.live

    def stats(self) -> dict[str, Any]:
        """Counters of both connections (messages, reconnects, last error)."""
        now = self._monotonic()

        def one(st: _ConnectionStats) -> dict[str, Any]:
            age = None if st.last_message_mono is None else round(now - st.last_message_mono, 1)
            return {
                "streams": st.streams,
                "live": st.live,
                "connects": st.connects,
                "disconnects": st.disconnects,
                "messages": st.messages,
                "bad_messages": st.bad_messages,
                "last_message_age_s": age,
                "last_error": st.last_error,
                "subscribe_errors": len(st.subscribe_errors),
            }

        with self._lock:
            quotes = len(self._quotes)
        return {"public": one(self._public), "market": one(self._market), "quotes": quotes}


def _utc_now() -> datetime:
    return pd.Timestamp.now(tz="UTC").to_pydatetime()


class BinanceStreamSource:
    """``MarketDataSource`` of one symbol over a ``BinanceStreamHub`` and a shared REST client.

    - quote: the latest ``bookTicker`` event of the hub (its transaction time is the quote
      time, so a silent stream becomes a stale quote: fail closed, RISK-008);
    - bars of the hub timeframe: a closed-bar cache loaded from REST once (history from the
      manifest anchor), then the closed bars of the kline stream; REST again only for the
      missing tail (the closing message of the latest bar has not arrived ``fill_grace_seconds``
      after its close, or the kline stream is down) or for a hole left by a reconnect, at most
      once per ``fill_retry_seconds``;
    - connect / clock / specification: the shared REST client, once for every symbol
      (``exchangeInfo`` reused for its TTL, server time checked every ``clock_check_seconds``).
    """

    def __init__(
        self,
        hub: BinanceStreamHub,
        rest: BinanceFuturesMarketDataSource,
        *,
        now: Callable[[], datetime] = _utc_now,
        monotonic: Callable[[], float] = time.monotonic,
        fill_grace_seconds: float = 20.0,
        fill_retry_seconds: float = 30.0,
        clock_check_seconds: float = 3600.0,
    ) -> None:
        if not (math.isfinite(fill_grace_seconds) and fill_grace_seconds >= 0):
            raise ValueError("fill_grace_seconds must be >= 0")
        self.hub = hub
        self.rest = rest
        self.timeframe = hub.timeframe
        self._now = now
        self._monotonic = monotonic
        self._grace = pd.Timedelta(seconds=fill_grace_seconds)
        self._retry = float(fill_retry_seconds)
        self._clock_every = float(clock_check_seconds)
        self._connected = False
        self._bars: pd.DataFrame | None = None  # closed bars, ascending open time
        self._start: pd.Timestamp | None = None
        self._last_fill: dict[str, float] = {}
        self._known_holes: set[pd.Timestamp] = set()  # missing even after a REST read
        self.rest_fills = 0

    # -- MarketDataSource -----------------------------------------------------

    @property
    def broker_server(self) -> str | None:
        return self.rest.broker_server

    def connect(self) -> None:
        """REST connectivity once for every symbol of the shared client."""
        if not self.rest._connected:
            self.rest.connect()
        self._connected = True

    def disconnect(self) -> None:
        """Local flag only: the hub and the shared REST client belong to the run."""
        self._connected = False

    def is_alive(self) -> bool:
        return self._connected and self.hub.is_live()

    def resolve_symbol(self, symbol: str) -> str:
        if symbol not in self.hub.symbols:
            raise BinanceConnectionError(f"{symbol} is not subscribed on the stream hub")
        return self.rest.resolve_symbol(symbol)

    def verify_clock(self, symbol: str, now: datetime) -> None:
        last = self.hub.clock_checked_mono  # one check for every symbol of the run
        if last is not None and self._monotonic() - last < self._clock_every:
            return
        self.rest.verify_clock(symbol, now)
        self.hub.clock_checked_mono = self._monotonic()

    def symbol_specification(self, symbol: str, now: datetime) -> SymbolSpecification:
        return self.rest.symbol_specification(symbol, now)

    def latest_tick(self, symbol: str) -> RawTick | None:
        self._require()
        return self.hub.quote(symbol)

    def fetch_range(
        self, symbol: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> pd.DataFrame:
        self._require()
        tf = Timeframe.parse(timeframe)
        if tf is not self.timeframe:
            return self.rest.fetch_range(symbol, tf, start, end)
        start_ts, end_ts = require_utc(start, "start"), require_utc(end, "end")
        bars = self._sync(symbol, start_ts)
        frame = bars[(bars.index >= start_ts) & (bars.index < end_ts)]
        return self._with_forming(symbol, frame, start_ts, end_ts)

    def fetch_latest(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        self._require()
        tf = Timeframe.parse(timeframe)
        if tf is not self.timeframe or self._bars is None:
            return self.rest.fetch_latest(symbol, tf, count)  # before the history is loaded
        bars = self._sync(symbol, None)
        now = require_utc(self._now(), "now")
        return self._with_forming(symbol, bars.tail(count), None, now + tf.duration)

    # -- cache ----------------------------------------------------------------

    def _require(self) -> None:
        if not self._connected:
            raise BinanceConnectionError("stream source is not connected; call connect() first")

    def _closed_only(self, frame: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
        return frame[frame.index + self.timeframe.duration <= now]

    def _merge(self, frame: pd.DataFrame) -> None:
        if frame.empty:
            return
        bars = frame if self._bars is None or self._bars.empty else pd.concat([self._bars, frame])
        bars = bars[~bars.index.duplicated(keep="last")].sort_index()
        self._bars = bars

    def _sync(self, symbol: str, start: pd.Timestamp | None) -> pd.DataFrame:
        tf = self.timeframe
        now = require_utc(self._now(), "now")
        if start is not None and (self._bars is None or self._start is None or start < self._start):
            history = self.rest.fetch_range(symbol, tf, start, now)
            self._bars = None
            self._merge(self._closed_only(history, now))
            if self._bars is None:
                self._bars = empty_candles()
            self._start = start
            self._last_fill[symbol] = self._monotonic()
            self.rest_fills += 1
        if self._bars is None:
            raise BinanceConnectionError(f"{symbol}: history not loaded")
        rows = self.hub.drain_closed(symbol)
        if rows:
            fresh = klines_to_frame(rows, tf)
            if self._start is not None:
                fresh = fresh[fresh.index >= self._start]
            self._merge(fresh)
        self._fill_missing(symbol, now)
        return self._bars

    def _missing(self, now: pd.Timestamp) -> list[pd.Timestamp]:
        tf = self.timeframe
        bars = self._bars
        last_closed_open = now.floor(tf.duration) - tf.duration
        if bars is not None and not bars.empty:
            first = bars.index[0]  # a symbol listed after the anchor starts at its first bar
        else:
            first = (self._start if self._start is not None else last_closed_open).ceil(tf.duration)
        expected = pd.date_range(first, last_closed_open, freq=tf.duration)
        have = set() if bars is None else set(bars.index)
        return [t for t in expected if t not in have and t not in self._known_holes]

    def _fill_missing(self, symbol: str, now: pd.Timestamp) -> None:
        missing = self._missing(now)
        if not missing:
            return
        tf = self.timeframe
        latest_close = missing[-1] + tf.duration
        only_tail_due = len(missing) == 1 and missing[0] + tf.duration == now.floor(tf.duration)
        stream_live = self.hub.kline_live_since() is not None
        if only_tail_due and stream_live and now - latest_close <= self._grace:
            return  # the closing message of the latest bar is normally a moment late
        last = self._last_fill.get(symbol)
        if last is not None and self._monotonic() - last < self._retry:
            return
        self._last_fill[symbol] = self._monotonic()
        self.rest_fills += 1
        filled = self._closed_only(self.rest.fetch_range(symbol, tf, missing[0], now), now)
        self._merge(filled)
        got = set(filled.index)
        horizon = now - tf.duration  # bars older than this should be published by now
        for t in missing:
            if t not in got and t + tf.duration <= horizon:
                self._known_holes.add(t)  # a real data gap: reported by validation, not refetched
        if got:
            logger.info("%s %s: %d closed bar(s) read from REST", symbol, tf.value, len(got))

    def _with_forming(
        self,
        symbol: str,
        frame: pd.DataFrame,
        start: pd.Timestamp | None,
        end: pd.Timestamp,
    ) -> pd.DataFrame:
        row = self.hub.forming(symbol)
        if row is None:
            return frame.copy()
        forming = klines_to_frame([row], self.timeframe)
        t = forming.index[0]
        if (start is not None and t < start) or t >= end or (not frame.empty and t in frame.index):
            return frame.copy()
        if not frame.empty and t < frame.index[-1]:
            return frame.copy()
        return pd.concat([frame, forming]) if not frame.empty else forming
