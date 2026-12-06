"""WebSocket live feed (2026-12-07): stream parsing, hub, stream source cache, REST pacing.

No real network: the hub gets a fake ``ws_connect``; the stream source gets fake hub / REST
objects; the REST client gets a fake ``http_get``; only loopback sockets are allowed.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from gold_forecast.config import PROJECT_ROOT
from gold_forecast.market_data.binance import (
    BinanceDataError,
    BinanceFuturesMarketDataSource,
    BinanceRateLimitError,
    HttpResponse,
    request_weight,
)
from gold_forecast.market_data.binance_stream import (
    BinanceStreamHub,
    BinanceStreamSource,
    parse_book_ticker,
    parse_kline,
)
from gold_forecast.market_data.models import Timeframe


@pytest.fixture(autouse=True)
def loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """``no_network`` except loopback: the asyncio event loop of the hub opens a local socket
    pair (Windows); every other connection and ``urlopen`` is refused (ENG-63)."""
    import socket
    import urllib.request

    real_connect = socket.socket.connect

    def connect(self, address):  # noqa: ANN001, ANN202
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise OSError(f"real network access is disabled in tests (ENG-63): {address!r}")
        return real_connect(self, address)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OSError("real network access is disabled in tests (ENG-63)")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)


M30 = Timeframe.M30
BAR = pd.Timedelta(minutes=30)
BAR_MS = 30 * 60 * 1000
T0 = pd.Timestamp("2026-12-01 00:00", tz="UTC")


def ms(ts: pd.Timestamp) -> int:
    return int(ts.value // 1_000_000)


def row(open_ts: pd.Timestamp, price: float = 100.0) -> list:
    t = ms(open_ts)
    p = f"{price:.1f}"
    return [
        t,
        p,
        f"{price + 1:.1f}",
        f"{price - 1:.1f}",
        p,
        "5",
        t + BAR_MS - 1,
        "500",
        7,
        "2",
        "200",
        "0",
    ]


def kline_event(symbol: str, open_ts: pd.Timestamp, closed: bool, price: float = 100.0) -> dict:
    r = row(open_ts, price)
    return {
        "e": "kline",
        "E": r[0] + 1000,
        "s": symbol,
        "k": {
            "t": r[0],
            "T": r[6],
            "s": symbol,
            "i": "30m",
            "o": r[1],
            "h": r[2],
            "l": r[3],
            "c": r[4],
            "v": r[5],
            "n": r[8],
            "x": closed,
            "q": r[7],
            "V": r[9],
            "Q": r[10],
        },
    }


def book_event(symbol: str, bid: str, ask: str, when: pd.Timestamp) -> dict:
    t = ms(when)
    return {
        "e": "bookTicker",
        "u": 1,
        "E": t + 5,
        "T": t,
        "s": symbol,
        "b": bid,
        "B": "1",
        "a": ask,
        "A": "2",
    }


def wrap(stream: str, data: dict) -> str:
    return json.dumps({"stream": stream, "data": data})


# -- parsing --------------------------------------------------------------------------------------


def test_book_ticker_event_is_bid_ask_at_its_transaction_time():
    when = T0 + pd.Timedelta(seconds=3)
    symbol, tick = parse_book_ticker(book_event("BTCUSDT", "100.1", "100.2", when))
    assert symbol == "BTCUSDT" and (tick.bid, tick.ask) == (100.1, 100.2)
    assert tick.time_utc == when


@pytest.mark.parametrize(
    "change",
    [{"e": "trade"}, {"s": ""}, {"T": None, "E": None}, {"b": "x"}, {"a": "nan"}],
)
def test_unusable_book_ticker_event_is_refused(change):
    with pytest.raises(BinanceDataError):
        parse_book_ticker({**book_event("BTCUSDT", "1", "2", T0), **change})


def test_kline_event_has_the_rest_row_layout():
    symbol, closed, r = parse_kline(kline_event("ETHUSDT", T0, True, 50.0), M30)
    assert (symbol, closed) == ("ETHUSDT", True)
    assert r[:9] == row(T0, 50.0)[:9]


@pytest.mark.parametrize(
    "change",
    [
        {"i": "15m"},  # another interval
        {"t": ms(T0) + 60_000, "T": ms(T0) + 60_000 + BAR_MS - 1},  # off the UTC grid
        {"T": ms(T0) + BAR_MS},  # close time not open + 30 min - 1 ms
        {"x": "true"},  # not a boolean
        {"n": None},
    ],
)
def test_unusable_kline_event_is_refused(change):
    event = kline_event("BTCUSDT", T0, True)
    event["k"].update(change)
    with pytest.raises(BinanceDataError):
        parse_kline(event, M30)


# -- hub ------------------------------------------------------------------------------------------


class FakeWs:
    """One fake connection: records what the client sends, yields scripted messages."""

    def __init__(self, messages: list, fail_after: bool) -> None:
        self.sent: list[dict] = []
        self.messages = list(messages)
        self.fail_after = fail_after

    async def __aenter__(self) -> FakeWs:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def recv(self) -> str:
        if self.messages:
            await asyncio.sleep(0)
            return self.messages.pop(0)
        if self.fail_after:
            raise ConnectionError("closed by the fake server")
        await asyncio.sleep(3600)
        raise AssertionError("unreachable")


class FakeConnector:
    def __init__(self, scripts: dict[str, list[tuple[list, bool]]]) -> None:
        self.scripts = scripts
        self.opened: list[FakeWs] = []
        self.urls: list[str] = []

    def __call__(self, url: str) -> FakeWs:
        key = "public" if "/public" in url else "market"
        script = self.scripts[key]
        messages, fail = script.pop(0) if len(script) > 1 else script[0]
        ws = FakeWs(messages, fail)
        self.opened.append(ws)
        self.urls.append(url)
        return ws


def wait_until(predicate, timeout: float = 5.0) -> None:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached")


def make_hub(connector: FakeConnector, symbols=("BTCUSDT", "ETHUSDT"), **kw) -> BinanceStreamHub:  # noqa: ANN001, ANN003
    kwargs = dict(subscribe_batch=1, subscribe_interval_seconds=0.2, reconnect_delays=(0.05,))
    kwargs.update(kw)
    return BinanceStreamHub(symbols, M30, ws_connect=connector, **kwargs)


def test_hub_routes_streams_subscribes_in_batches_and_keeps_latest_data():
    when = T0 + pd.Timedelta(minutes=31)
    public = [
        wrap("btcusdt@bookTicker", book_event("BTCUSDT", "1.0", "1.1", when)),
        wrap("btcusdt@bookTicker", book_event("BTCUSDT", "2.0", "2.1", when)),
        wrap("xrpusdt@bookTicker", book_event("XRPUSDT", "9", "9.1", when)),  # not subscribed
        "not json",
        json.dumps({"result": None, "id": 1}),
    ]
    market = [
        wrap("btcusdt@kline_30m", kline_event("BTCUSDT", T0, False, 10.0)),
        wrap("btcusdt@kline_30m", kline_event("BTCUSDT", T0, True, 11.0)),
        wrap("btcusdt@kline_30m", kline_event("BTCUSDT", T0 + BAR, False, 12.0)),
        wrap("ethusdt@kline_30m", kline_event("ETHUSDT", T0, True, 5.0)),
    ]
    connector = FakeConnector({"public": [(public, False)], "market": [(market, False)]})
    hub = make_hub(connector)
    hub.start()
    try:
        wait_until(lambda: hub.stats()["market"]["messages"] == 4)
        wait_until(lambda: hub.stats()["public"]["messages"] == 5)
        assert hub.is_live()
        assert sorted(connector.urls) == [
            "wss://fstream.binance.com/market/stream",
            "wss://fstream.binance.com/public/stream",
        ]
        subs = {ws.sent[0]["params"][0].split("@")[1]: ws.sent for ws in connector.opened}
        assert [m["params"] for m in subs["bookTicker"]] == [
            ["btcusdt@bookTicker"],
            ["ethusdt@bookTicker"],
        ]
        assert all(
            m["method"] == "SUBSCRIBE" and isinstance(m["id"], int) for m in subs["kline_30m"]
        )
        tick = hub.quote("BTCUSDT")
        assert (tick.bid, tick.ask) == (2.0, 2.1) and hub.quote("XRPUSDT") is None
        assert hub.stats()["public"]["bad_messages"] == 1
        assert [r[4] for r in hub.drain_closed("BTCUSDT")] == ["11.0"]
        assert hub.drain_closed("BTCUSDT") == []  # each closed bar is returned once
        assert hub.forming("BTCUSDT")[0] == ms(T0 + BAR)
        assert [r[4] for r in hub.drain_closed("ETHUSDT")] == ["5.0"]
    finally:
        hub.stop()
    assert not hub.is_live()


def test_hub_reconnects_after_a_closed_connection_and_counts_it():
    when = T0 + pd.Timedelta(minutes=31)
    first = [wrap("btcusdt@bookTicker", book_event("BTCUSDT", "1", "2", when))]
    second = [wrap("btcusdt@bookTicker", book_event("BTCUSDT", "3", "4", when))]
    connector = FakeConnector({"public": [(first, True), (second, False)], "market": [([], False)]})
    hub = make_hub(connector, symbols=("BTCUSDT",))
    hub.start()
    try:
        wait_until(lambda: hub.stats()["public"]["connects"] == 2 and hub.quote("BTCUSDT").bid == 3)
        stats = hub.stats()["public"]
        assert stats["disconnects"] == 1 and "ConnectionError" in stats["last_error"]
        # every (re)connection subscribes again
        public = [
            ws for ws in connector.opened if ws.sent and "bookTicker" in ws.sent[0]["params"][0]
        ]
        assert len(public) == 2
    finally:
        hub.stop()


def test_hub_refuses_unsafe_configuration():
    connector = FakeConnector({"public": [([], False)], "market": [([], False)]})
    with pytest.raises(ValueError):
        BinanceStreamHub([], M30, ws_connect=connector)
    with pytest.raises(ValueError):
        BinanceStreamHub([f"S{i}USDT" for i in range(1025)], M30, ws_connect=connector)
    with pytest.raises(ValueError):  # more than 5 client messages per second
        BinanceStreamHub(["BTCUSDT"], M30, ws_connect=connector, subscribe_interval_seconds=0.1)
    with pytest.raises(ValueError):
        BinanceStreamHub(["BTCUSDT"], M30, ws_connect=connector, public_url="ws://example.com")


# -- stream source --------------------------------------------------------------------------------


class FakeHub:
    def __init__(self, symbols=("BTCUSDT",)) -> None:  # noqa: ANN001
        self.symbols = tuple(symbols)
        self.timeframe = M30
        self.closed: dict[str, list] = {s: [] for s in symbols}
        self.forming_rows: dict[str, list] = {}
        self.quotes: dict = {}
        self.live = True
        self.clock_checked_mono = None

    def drain_closed(self, symbol: str) -> list:
        out, self.closed[symbol] = self.closed[symbol], []
        return out

    def forming(self, symbol: str):  # noqa: ANN201
        return self.forming_rows.get(symbol)

    def quote(self, symbol: str):  # noqa: ANN201
        return self.quotes.get(symbol)

    def kline_live_since(self) -> float | None:
        return 1.0 if self.live else None

    def is_live(self) -> bool:
        return self.live


class FakeRest:
    """REST stub over a frame of closed + forming bars; records every call."""

    broker_server = "binance-usdm"

    def __init__(self, bars: dict[pd.Timestamp, float]) -> None:
        self.bars = bars
        self.calls: list[tuple] = []
        self._connected = False
        self.clock_checks = 0

    def connect(self) -> None:
        self.calls.append(("connect",))
        self._connected = True

    def resolve_symbol(self, symbol: str) -> str:
        return symbol

    def verify_clock(self, symbol: str, now) -> None:  # noqa: ANN001
        self.clock_checks += 1

    def _frame(self, times: list[pd.Timestamp]) -> pd.DataFrame:
        from gold_forecast.market_data.binance import klines_to_frame

        return klines_to_frame([row(t, self.bars[t]) for t in times], M30)

    def fetch_range(self, symbol, tf, start, end) -> pd.DataFrame:  # noqa: ANN001
        self.calls.append(("range", pd.Timestamp(start), pd.Timestamp(end)))
        return self._frame([t for t in sorted(self.bars) if start <= t < end])

    def fetch_latest(self, symbol, tf, count) -> pd.DataFrame:  # noqa: ANN001
        self.calls.append(("latest", count))
        return self._frame(sorted(self.bars)[-count:])


class Clock:
    def __init__(self, now: pd.Timestamp) -> None:
        self.now = now
        self.mono = 1000.0

    def advance(self, seconds: float) -> None:
        self.now += pd.Timedelta(seconds=seconds)
        self.mono += seconds


def source_for(bars: dict, now: pd.Timestamp, **kw):  # noqa: ANN003, ANN201
    hub, rest, clock = FakeHub(), FakeRest(bars), Clock(now)
    src = BinanceStreamSource(
        hub, rest, now=lambda: clock.now.to_pydatetime(), monotonic=lambda: clock.mono, **kw
    )
    src.connect()
    return src, hub, rest, clock


def bars_until(end_open: pd.Timestamp) -> dict:
    times = pd.date_range(T0, end_open, freq=BAR)
    return {t: 100.0 + i for i, t in enumerate(times)}


def test_history_comes_from_rest_once_then_closed_bars_from_the_stream():
    last = T0 + 9 * BAR
    now = last + BAR + pd.Timedelta(seconds=5)  # bar `last` closed 5 s ago
    src, hub, rest, clock = source_for(bars_until(last), now)
    latest = src.fetch_latest("BTCUSDT", M30, 2)  # before the history: REST
    assert rest.calls[-1] == ("latest", 2) and len(latest) == 2
    frame = src.fetch_range("BTCUSDT", M30, T0, now)
    assert list(frame.index) == list(pd.date_range(T0, last, freq=BAR))
    n_rest = len(rest.calls)
    # the next bar closes and the stream delivers it: no REST
    clock.advance(30 * 60)
    hub.closed["BTCUSDT"].append(row(last + BAR, 555.0))
    hub.forming_rows["BTCUSDT"] = row(last + 2 * BAR, 556.0)
    frame = src.fetch_range("BTCUSDT", M30, T0, clock.now)
    assert len(rest.calls) == n_rest
    assert frame.index[-2] == last + BAR and frame["close"].iloc[-2] == 555.0
    assert frame.index[-1] == last + 2 * BAR  # forming bar passed on, the service drops it
    latest = src.fetch_latest("BTCUSDT", M30, 3)
    assert len(rest.calls) == n_rest and latest.index[-1] == last + 2 * BAR


def test_a_late_closing_message_waits_the_grace_then_rest_fills_once():
    last = T0 + 9 * BAR
    bars = bars_until(last + BAR)  # REST already has bar last+1 closed
    now = last + 2 * BAR + pd.Timedelta(seconds=3)
    src, hub, rest, clock = source_for({t: v for t, v in bars.items() if t <= last}, now)
    src.fetch_range("BTCUSDT", M30, T0, now)  # history until `last` (bar last+1 not yet there)
    rest.bars = bars
    n = len(rest.calls)
    src.fetch_range("BTCUSDT", M30, T0, clock.now)  # stream may still deliver it: no REST
    assert len(rest.calls) == n
    clock.advance(40)  # past the 20 s grace and the 30 s retry spacing
    frame = src.fetch_range("BTCUSDT", M30, T0, clock.now)
    assert rest.calls[-1][0] == "range" and rest.calls[-1][1] == last + BAR
    assert frame.index[-1] == last + BAR
    src.fetch_range("BTCUSDT", M30, T0, clock.now)
    assert len(rest.calls) == n + 1  # filled: no further request


def test_stream_down_fills_from_rest_without_waiting_the_grace():
    last = T0 + 9 * BAR
    now = last + BAR + pd.Timedelta(seconds=1)
    src, hub, rest, clock = source_for(bars_until(last), now)
    src.fetch_range("BTCUSDT", M30, T0, now)
    hub.live = False
    rest.bars = bars_until(last + BAR)
    clock.advance(30 * 60 + 31)  # bar last+1 closed 1 s ago, stream down
    clock.now -= pd.Timedelta(seconds=30)
    frame = src.fetch_range("BTCUSDT", M30, T0, clock.now)
    assert frame.index[-1] == last + BAR


def test_hole_after_a_reconnect_is_filled_and_a_real_gap_is_not_refetched():
    last = T0 + 9 * BAR
    now = last + BAR + pd.Timedelta(seconds=2)
    src, hub, rest, clock = source_for(bars_until(last), now)
    src.fetch_range("BTCUSDT", M30, T0, now)
    full = bars_until(last + 4 * BAR)
    del full[last + 2 * BAR]  # Binance itself has no bar there (real data gap)
    rest.bars = full
    clock.advance(4 * 30 * 60)
    # after a reconnect the stream delivers only the latest closed bar
    hub.closed["BTCUSDT"].append(row(last + 4 * BAR, 777.0))
    frame = src.fetch_range("BTCUSDT", M30, T0, clock.now)
    assert last + BAR in frame.index and last + 3 * BAR in frame.index
    assert last + 2 * BAR not in frame.index  # never invented
    n = len(rest.calls)
    clock.advance(60)
    src.fetch_range("BTCUSDT", M30, T0, clock.now)
    assert len(rest.calls) == n  # the real gap is known: validation reports it


def test_quote_comes_from_the_stream_and_clock_is_checked_once_per_hour():
    src, hub, rest, clock = source_for(bars_until(T0 + BAR), T0 + 3 * BAR)
    assert src.latest_tick("BTCUSDT") is None
    tick = SimpleNamespace(bid=1.0, ask=1.1, time_utc=T0)
    hub.quotes["BTCUSDT"] = tick
    assert src.latest_tick("BTCUSDT") is tick
    other = BinanceStreamSource(hub, rest, monotonic=lambda: clock.mono)
    src.verify_clock("BTCUSDT", clock.now.to_pydatetime())
    other.verify_clock("BTCUSDT", clock.now.to_pydatetime())
    assert rest.clock_checks == 1
    clock.advance(3601)
    other.verify_clock("BTCUSDT", clock.now.to_pydatetime())
    assert rest.clock_checks == 2
    assert rest.calls.count(("connect",)) == 1  # one REST connect for every symbol


def test_service_over_the_stream_source_serves_closed_bars_and_a_live_quote():
    from gold_forecast.data.quality import GapRules
    from gold_forecast.market_data import MarketDataService, MarketDataSettings

    last = T0 + 30 * BAR
    now = last + BAR + pd.Timedelta(seconds=4)
    src, hub, rest, clock = source_for(bars_until(last), now)
    rest.symbol_specification = lambda symbol, when: None
    settings = MarketDataSettings(
        symbol="BTCUSDT",
        timeframes=(M30,),
        latest_bars={M30: 10},
        broker_timezone="UTC",
        broker_time_offset_hours=0,
        gap_rules=GapRules.always_open(),
        max_unexpected_gap_hours=0.5,
        max_attempts=1,
        retry_delay_seconds=0.0,
        verify_broker_clock=False,
        quote_max_age_seconds=15.0,
        source="binance_usdm",
    )
    svc = MarketDataService(
        src, settings, now=lambda: clock.now.to_pydatetime(), sleep=lambda s: None
    )
    svc._open()
    hub.forming_rows["BTCUSDT"] = row(last + BAR, 1.0)
    latest = svc.get_latest_closed_candles(M30, 1, now=clock.now)
    series = svc.get_historical_candles(M30, T0, now=clock.now)
    assert latest.frame.index[-1] == last and series.frame.index[-1] == last  # forming dropped
    from gold_forecast.market_data.models import RawTick

    hub.quotes["BTCUSDT"] = RawTick(bid=1.0, ask=1.1, time_utc=clock.now - pd.Timedelta(seconds=2))
    assert svc.get_current_quote(now=clock.now).is_valid
    hub.quotes["BTCUSDT"] = RawTick(bid=1.0, ask=1.1, time_utc=clock.now - pd.Timedelta(seconds=20))
    assert not svc.get_current_quote(now=clock.now).is_valid  # silent stream -> stale quote


# -- REST pacing ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "params", "weight"),
    [
        ("/fapi/v1/ping", None, 1),
        ("/fapi/v1/exchangeInfo", None, 1),
        ("/fapi/v1/ticker/bookTicker", {"symbol": "BTCUSDT"}, 2),
        ("/fapi/v1/klines", {"limit": 2}, 1),
        ("/fapi/v1/klines", {"limit": 229}, 2),
        ("/fapi/v1/klines", {"limit": 1000}, 5),
        ("/fapi/v1/klines", {"limit": 1500}, 10),
    ],
)
def test_request_weight_follows_the_binance_table(path, params, weight):
    assert request_weight(path, params) == weight


class TimeLine:
    def __init__(self) -> None:
        self.t = 0.0
        self.slept: list[float] = []

    def mono(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds


def ok_http(headers: dict | None = None):  # noqa: ANN201
    calls: list[str] = []

    def get(url: str, timeout: float) -> HttpResponse:
        calls.append(url)
        if "exchangeInfo" in url:
            return HttpResponse(200, b'{"symbols": []}', headers or {})
        return HttpResponse(200, b"{}", headers or {})

    return get, calls


def test_budget_paces_requests_by_sleeping_instead_of_bursting():
    line = TimeLine()
    get, calls = ok_http()
    src = BinanceFuturesMarketDataSource(
        http_get=get, monotonic=line.mono, sleep=line.sleep, weight_budget_per_minute=3
    )
    for _ in range(7):
        src._get("/fapi/v1/ping")
    assert len(calls) == 7 and src.weight_sent == 7
    assert line.t >= 120.0  # 3 per minute: the 7th request waits two windows
    assert all(s > 0 for s in line.slept)


def test_budget_mode_waits_out_a_weight_cool_down_but_never_a_ban():
    line = TimeLine()
    get, calls = ok_http({"X-MBX-USED-WEIGHT-1M": "1500"})
    src = BinanceFuturesMarketDataSource(
        http_get=get, monotonic=line.mono, sleep=line.sleep, weight_budget_per_minute=600
    )
    src._get("/fapi/v1/ping")  # IP weight above the soft limit -> 60 s cool-down
    src._get("/fapi/v1/ping")  # waited, then sent
    assert len(calls) == 2 and line.t >= 60.0

    banned = BinanceFuturesMarketDataSource(
        http_get=lambda url, t: HttpResponse(418, b"{}", {"Retry-After": "9000"}),
        monotonic=line.mono,
        sleep=line.sleep,
        weight_budget_per_minute=600,
    )
    with pytest.raises(BinanceRateLimitError):
        banned._get("/fapi/v1/ping")
    before = line.t
    with pytest.raises(BinanceRateLimitError, match="cool-down"):
        banned._get("/fapi/v1/ping")  # no request, no sleep through a ban
    assert line.t == before


def test_exchange_info_is_reused_for_its_ttl():
    line = TimeLine()
    get, calls = ok_http()
    src = BinanceFuturesMarketDataSource(
        http_get=get, monotonic=line.mono, sleep=line.sleep, exchange_info_ttl_seconds=3600
    )
    src.tradable_symbols()
    src.tradable_symbols()
    assert sum("exchangeInfo" in c for c in calls) == 1
    line.t += 3601
    src.tradable_symbols()
    assert sum("exchangeInfo" in c for c in calls) == 2


def test_invalid_budget_is_refused():
    with pytest.raises(ValueError):
        BinanceFuturesMarketDataSource(weight_budget_per_minute=5000)


# -- paper run symbols file -----------------------------------------------------------------------


def _paper_module():  # noqa: ANN202
    path = PROJECT_ROOT / "scripts" / "12_paper_run.py"
    spec = importlib.util.spec_from_file_location("paper_run_stream", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_symbols_file_is_read_upper_case_without_comments_or_duplicates(tmp_path: Path):
    paper = _paper_module()
    path = tmp_path / "symbols.txt"
    path.write_text("btcusdt\n# comment\n\nETHUSDT  # top 2\nBTCUSDT\n", encoding="utf-8")
    assert paper.read_symbols_file(path) == ("BTCUSDT", "ETHUSDT")
    args = SimpleNamespace(symbol=None, symbols_file=str(path))
    assert paper.m30_symbols(args) == ("BTCUSDT", "ETHUSDT")
    path.write_text("BTC-USDT\n", encoding="utf-8")
    with pytest.raises(ValueError):
        paper.read_symbols_file(path)
