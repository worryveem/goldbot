"""Binance USDⓈ-M BTCUSDT market data (Prompt #23, Q-108): adapter, service, pipeline, paper run.

Every request goes to ``FakeBinance`` (``http_get`` injection) and the ``no_network`` fixture
blocks real sockets: no test reaches Binance. The fake serves klines as Binance does - the
still-forming bar included, with its complete (future) OHLC, so a leak would be visible.
Prices are synthetic (TEST DATA ONLY).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pandas as pd
import pytest

from gold_forecast.config import PROJECT_ROOT, load_config, load_market_data_config
from gold_forecast.data.quality import GapRules
from gold_forecast.market_data import (
    BinanceClockError,
    BinanceConnectionError,
    BinanceDataError,
    BinanceFuturesMarketDataSource,
    BinanceRateLimitError,
    BinanceRequestError,
    BinanceSymbolError,
    HttpResponse,
    MarketDataError,
    MarketDataQualityError,
    MarketDataService,
    MarketDataSettings,
    MarketDataUnavailableError,
    PriceSource,
    QuoteStatus,
    SymbolSpecificationError,
    Timeframe,
    build_market_data_source,
    validate_native_atr,
)
from gold_forecast.market_data import binance as binance_module
from gold_forecast.market_data.manifest import AtrParityStatus
from gold_forecast.runtime import (
    CycleStatus,
    LivePipelineConfig,
    PaperRunner,
    analyze_live,
    market_data_fetchers,
    missing_hours_checker,
)
from gold_forecast.signals import SignalStore
from gold_forecast.strategy.dow import load_dow_settings
from gold_forecast.strategy.entry import load_entry_settings
from gold_forecast.strategy.risk import load_risk_settings
from gold_forecast.strategy.swing import (
    GapPolicy,
    InputMode,
    SwingSettings,
    detect_swings,
    provision_swing_manifest,
)
from gold_forecast.strategy.trendline import load_trendline_settings
from md_fixtures import mt5_market_config
from signal_fixtures import LEVERAGE, SIM_SIGNAL

pytestmark = pytest.mark.usefixtures("no_network")

SYMBOL = "BTCUSDT"
BASE = "https://fapi.binance.com"
H1D, H4D = pd.Timedelta(hours=1), pd.Timedelta(hours=4)
START_H1 = pd.Timestamp("2026-11-02 00:00", tz="UTC")
SPREAD = 0.2


def _rows(n: int, amplitude: float, drift: float, base: float, period: float) -> np.ndarray:
    """Deterministic rising waves; valid OHLC by construction (TEST DATA ONLY)."""
    i = np.arange(n)
    close = base + amplitude * np.sin(i / period) + drift * i
    open_ = np.concatenate([[base], close[:-1]])
    high = np.maximum(open_, close) + 18 + (i % 4) * 6
    low = np.minimum(open_, close) - 15 - (i % 3) * 7.5
    return np.column_stack([open_, high, low, close])


def _frame(times: pd.DatetimeIndex, rows: np.ndarray) -> pd.DataFrame:
    frame = pd.DataFrame(rows, index=times.as_unit("ns"), columns=["open", "high", "low", "close"])
    frame.index.name = "time"
    return frame


def h1_frame(n: int = 270) -> pd.DataFrame:
    times = pd.date_range(START_H1, periods=n, freq="1h", tz="UTC")
    return _frame(times, _rows(n, 450.0, 9.0, 60000.0, 6.0))


def h4_frame(end: pd.Timestamp) -> pd.DataFrame:
    start = pd.Timestamp("2026-09-14 00:00", tz="UTC")
    times = pd.date_range(start, end, freq="4h", inclusive="left")
    return _frame(times, _rows(len(times), 750.0, 30.0, 59700.0, 4.0))


def exchange_info(**overrides) -> dict:  # noqa: ANN003
    btc = {
        "symbol": SYMBOL,
        "pair": SYMBOL,
        "contractType": "PERPETUAL",
        "status": "TRADING",
        "baseAsset": "BTC",
        "quoteAsset": "USDT",
        "marginAsset": "USDT",
        "pricePrecision": 2,  # deliberately NOT the tick size decimals
        "quantityPrecision": 3,
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": "0.10", "minPrice": "556.80"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
        ],
        **overrides,
    }
    quarter = {**btc, "symbol": "BTCUSDT_261225", "contractType": "CURRENT_QUARTER"}
    return {"timezone": "UTC", "symbols": [btc, quarter]}


class FakeBinance:
    """Public USDⓈ-M endpoints over in-memory frames, as visible at ``now``."""

    def __init__(self, frames: dict[Timeframe, pd.DataFrame], now: pd.Timestamp, **info) -> None:  # noqa: ANN003
        self.frames = frames
        self.now = now
        self.info = exchange_info(**info)
        self.calls: list[str] = []
        self.failures: list[int | Exception | bytes | HttpResponse] = []
        self.weight: int | None = None  # X-MBX-USED-WEIGHT-1M of every normal answer
        self.server_offset = pd.Timedelta(0)
        self.tick_lag = pd.Timedelta(seconds=1)

    def __call__(self, url: str, timeout: float) -> HttpResponse:
        self.calls.append(url)
        assert timeout > 0
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            if isinstance(failure, bytes):
                return HttpResponse(200, failure)
            if isinstance(failure, HttpResponse):
                return failure
            return HttpResponse(failure, b'{"code":-1,"msg":"x"}')
        parts = urlsplit(url)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        path = parts.path
        if path == "/fapi/v1/ping":
            body: object = {}
        elif path == "/fapi/v1/time":
            body = {"serverTime": int((self.now + self.server_offset).value // 1_000_000)}
        elif path == "/fapi/v1/exchangeInfo":
            body = self.info
        elif path == "/fapi/v1/klines":
            body = self._klines(q)
        elif path == "/fapi/v1/ticker/bookTicker":
            open_ = float(self.frames[Timeframe.H1].loc[self.now.floor("h"), "open"])
            body = {
                "symbol": q["symbol"],
                "bidPrice": f"{open_:.1f}",
                "askPrice": f"{open_ + SPREAD:.1f}",
                "time": int((self.now - self.tick_lag).value // 1_000_000),
            }
        else:  # pragma: no cover - the adapter refuses other paths before calling
            return HttpResponse(404, b"{}")
        headers = {} if self.weight is None else {"X-MBX-USED-WEIGHT-1M": str(self.weight)}
        return HttpResponse(200, json.dumps(body).encode(), headers)

    def _klines(self, q: dict[str, str]) -> list:
        tf = {"1h": Timeframe.H1, "4h": Timeframe.H4}[q["interval"]]
        frame = self.frames[tf]
        frame = frame[frame.index <= self.now]  # forming bar included, like Binance
        ms = frame.index.as_unit("ns").asi8 // 1_000_000
        keep = np.ones(len(frame), dtype=bool)
        if "startTime" in q:
            keep &= ms >= int(q["startTime"])
        if "endTime" in q:
            keep &= ms <= int(q["endTime"])
        frame, ms = frame[keep], ms[keep]
        limit = int(q.get("limit", 500))
        frame, ms = (
            (frame.iloc[:limit], ms[:limit])
            if "startTime" in q
            else (frame.iloc[-limit:], ms[-limit:])
        )
        bar = int(tf.duration.total_seconds() * 1000)
        return [
            [
                int(t),
                f"{o}",
                f"{h}",
                f"{lo}",
                f"{c}",
                "12.5",
                int(t) + bar - 1,
                "750000",
                42,
                "6",
                "375000",
                "0",
            ]
            for t, (o, h, lo, c) in zip(
                ms, frame[["open", "high", "low", "close"]].to_numpy(), strict=True
            )
        ]


def binance_settings(**overrides) -> MarketDataSettings:  # noqa: ANN003
    kwargs = dict(
        symbol=SYMBOL,
        timeframes=(Timeframe.H1, Timeframe.H4),
        latest_bars={Timeframe.H1: 50, Timeframe.H4: 20},
        broker_timezone="UTC",
        broker_time_offset_hours=0,
        gap_rules=GapRules.always_open(),
        max_unexpected_gap_hours=0.5,
        max_attempts=3,
        retry_delay_seconds=0.0,
        verify_broker_clock=True,
        quote_max_age_seconds=5.0,
        source="binance_usdm",
    )
    kwargs.update(overrides)
    return MarketDataSettings(**kwargs)


def make_service(fake: FakeBinance, **overrides) -> MarketDataService:  # noqa: ANN003
    source = BinanceFuturesMarketDataSource(http_get=fake)
    return MarketDataService(
        source, binance_settings(**overrides), now=lambda: fake.now, sleep=lambda s: None
    )


@pytest.fixture
def fake() -> FakeBinance:
    h1 = h1_frame()
    now = h1.index[-1] + pd.Timedelta(minutes=30)  # last bar still forming
    return FakeBinance({Timeframe.H1: h1, Timeframe.H4: h4_frame(h1.index[-1] + H1D)}, now)


# -- configuration and active runtime path --------------------------------------------------------


def test_repository_runtime_source_is_binance_btcusdt_and_mt5_is_not_active():
    settings = MarketDataSettings.from_config(load_config(), load_market_data_config())
    source = build_market_data_source(settings)
    assert isinstance(source, BinanceFuturesMarketDataSource)
    assert source.base_url == BASE and source.contract_type == "PERPETUAL"
    legacy = MarketDataSettings.from_config(load_config(), mt5_market_config())
    with pytest.raises(MarketDataError, match="Q-108"):
        build_market_data_source(legacy)


def test_binance_settings_refuse_a_broker_clock_or_sessions():
    with pytest.raises(ValueError, match="UTC"):
        binance_settings(broker_timezone="Europe/Athens")
    with pytest.raises(ValueError, match="24/7"):
        binance_settings(gap_rules=GapRules())
    md = {**load_market_data_config(), "sessions": {"continuous": False}}
    with pytest.raises(ValueError, match="continuous"):
        MarketDataSettings.from_config(load_config(), md)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    return names


@pytest.mark.parametrize(
    "relative",
    ["scripts/12_paper_run.py", "scripts/10_market_data.py", "src/gold_forecast/runtime/paper.py"],
)
def test_active_runtime_path_has_no_mt5_dependency(relative):
    names = _imports(PROJECT_ROOT / relative)
    assert not any("mt5" in n.lower() or "MetaTrader5" in n for n in names), names


def test_binance_module_uses_public_read_only_endpoints_only():
    text = Path(binance_module.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "/fapi/v1/order",
        "/fapi/v2/account",
        "/fapi/v1/listenKey",
        "X-MBX-APIKEY",
        "signature=",
        "/fapi/v1/leverage",
        "/fapi/v1/positionSide",
        "hmac",
    ):
        assert forbidden not in text
    assert all(p.startswith("/fapi/v1/") for p in binance_module.PUBLIC_PATHS)
    source = BinanceFuturesMarketDataSource(http_get=lambda url, t: HttpResponse(200, b"{}"))
    with pytest.raises(ValueError, match="read-only"):
        source._get("/fapi/v1/order", {"symbol": SYMBOL})


def test_requests_carry_no_key_or_signature(fake):
    svc = make_service(fake)
    svc.connect()
    svc.get_latest_closed_candles(Timeframe.H1, 10)
    svc.get_current_quote()
    assert fake.calls and all(c.startswith(BASE + "/fapi/v1/") for c in fake.calls)
    assert not any(k in c for c in fake.calls for k in ("signature", "apiKey", "timestamp="))


# -- symbol specification -----------------------------------------------------------------------


def test_spec_tick_and_step_from_exchange_info_not_precision(fake):
    spec = make_service(fake).connect()
    assert spec.symbol == SYMBOL and spec.broker_server == "binance-usdm"
    assert spec.trade_tick_size == 0.1 and spec.point == 0.1  # PRICE_FILTER.tickSize
    assert spec.digits == 2  # pricePrecision, display only (never the tick size)
    assert spec.quantity_step == 0.001 and spec.contract_type == "PERPETUAL"
    assert spec.price_source is PriceSource.LAST
    assert (spec.currency_base, spec.currency_profit) == ("BTC", "USDT")
    assert spec.floor_quantity(0.0129) == 0.012 and spec.floor_quantity(0.012) == 0.012


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"contractType": "CURRENT_QUARTER"}, BinanceSymbolError),
        ({"status": "SETTLING"}, BinanceSymbolError),
        ({"filters": [{"filterType": "LOT_SIZE", "stepSize": "0.001"}]}, SymbolSpecificationError),
        (
            {
                "filters": [
                    {"filterType": "PRICE_FILTER", "tickSize": "0"},
                    {"filterType": "LOT_SIZE", "stepSize": "0.001"},
                ]
            },
            SymbolSpecificationError,
        ),
    ],
)
def test_unusable_contract_metadata_is_refused(fake, overrides, error):
    fake.info = exchange_info(**overrides)
    with pytest.raises(error):
        make_service(fake).connect()


def test_unknown_symbol_is_never_auto_picked(fake):
    with pytest.raises(BinanceSymbolError, match="not found"):
        make_service(fake, symbol="BTCUSD").connect()


# -- candles: closed only, UTC, no look-ahead, no fill ------------------------------------------


def test_closed_utc_candles_forming_bar_dropped_and_prices_untouched(fake):
    svc = make_service(fake)
    svc.connect()
    s1 = svc.get_latest_closed_candles(Timeframe.H1, 20)
    s4 = svc.get_latest_closed_candles(Timeframe.H4, 10)
    h1 = fake.frames[Timeframe.H1]
    assert s1.frame.index[-1] == h1.index[-2]  # the forming bar is never served
    assert (s1.frame.index + H1D <= fake.now).all() and (s4.frame.index + H4D <= fake.now).all()
    assert str(s1.frame.index.tz) == "UTC"
    assert set(s4.frame.index.hour) <= {0, 4, 8, 12, 16, 20}  # Q-108: UTC H4 boundaries
    pd.testing.assert_frame_equal(
        s1.frame[["open", "high", "low", "close"]],
        h1.loc[s1.frame.index, list(s1.frame.columns[:4])],
        check_freq=False,
    )
    assert (s1.frame["spread"] == 0).all() and (s1.frame["tick_volume"] == 42).all()


def test_last_trade_candles_have_zero_historical_spread_even_if_column_set(fake):
    spec = make_service(fake).connect()
    frame = fake.frames[Timeframe.H1].assign(spread=7)
    assert (spec.bar_spreads(frame) == 0).all()  # Q-108: not fabricated, adjustment 0


def test_range_pagination_is_complete_and_bounded(fake, monkeypatch):
    monkeypatch.setattr(binance_module, "KLINE_LIMIT", 25)
    svc = make_service(fake)
    svc.connect()
    start = fake.frames[Timeframe.H1].index[0]
    series = svc.get_historical_candles(Timeframe.H1, start)
    assert len(series.frame) == len(fake.frames[Timeframe.H1]) - 1  # all closed bars
    assert series.frame.index.is_unique and series.frame.index.is_monotonic_increasing
    pages = [c for c in fake.calls if "/klines" in c and "interval=1h" in c]
    assert len(pages) == -(-len(fake.frames[Timeframe.H1]) // 25)


def test_missing_bar_is_a_data_gap_never_filled_and_long(fake):
    h1 = fake.frames[Timeframe.H1]
    hole = h1.index[100]
    fake.frames[Timeframe.H1] = h1.drop(hole)
    svc = make_service(fake)
    spec = svc.connect()
    series = svc.get_historical_candles(Timeframe.H1, h1.index[0])
    assert hole not in series.frame.index and len(series.frame) == len(h1) - 2
    codes = {i.code for i in series.quality.issues}
    assert {"unclassified_gap", "long_unclassified_gap"} <= codes
    settings = SwingSettings(warmup_bars=20)
    manifest = provision_swing_manifest(
        series,
        analysis_start_utc=h1.index[0],
        settings=settings,
        spec=spec,
        broker_timezone="UTC",
        broker_time_offset_hours=0,
        created_at=fake.now,
    )
    result = detect_swings(
        series,
        manifest=manifest,
        settings=settings,
        spec=spec,
        gap_policy=GapPolicy.from_market_data_settings(svc.settings),
        mode=InputMode.HISTORICAL,
    )
    (gap,) = result.gaps
    assert gap.gap_end == hole + H1D and gap.is_long  # SWING-023: cancels affected setups


def test_live_feed_missing_the_latest_bar_is_stale(fake):
    h1 = fake.frames[Timeframe.H1]
    fake.frames[Timeframe.H1] = h1.drop(h1.index[-2])  # last closed bar never arrived
    svc = make_service(fake)
    svc.connect()
    with pytest.raises(MarketDataQualityError) as info:
        svc.get_latest_closed_candles(Timeframe.H1, 5)
    assert info.value.result.status.value == "STALE"


def test_kline_off_the_utc_grid_is_refused():
    row = [1_700_000_100_000, "1", "2", "0.5", "1.5", "1", 1_700_003_699_999, "1", 1, "0", "0", "0"]
    with pytest.raises(BinanceDataError, match="UTC H1"):
        binance_module.klines_to_frame([row], Timeframe.H1)


# -- quotes ---------------------------------------------------------------------------------------


def test_quote_is_best_bid_ask_with_utc_time(fake):
    svc = make_service(fake)
    svc.connect()
    quote = svc.get_current_quote()
    assert quote.status is QuoteStatus.VALID
    assert quote.ask - quote.bid == pytest.approx(SPREAD)
    assert quote.quote_time == fake.now - pd.Timedelta(seconds=1)
    assert quote.source == "binance_book_ticker"
    fake.tick_lag = pd.Timedelta(seconds=30)  # no new book update for 30 s
    assert svc.get_current_quote().status is QuoteStatus.STALE


# -- reconnect / retry / errors -------------------------------------------------------------------


def test_transient_failures_are_retried_with_reconnect(fake):
    svc = make_service(fake)
    svc.connect()
    fake.failures = [503, BinanceConnectionError("reset")]
    series = svc.get_latest_closed_candles(Timeframe.H1, 5)
    assert len(series.frame) == 5
    assert sum("/ping" in c for c in fake.calls) >= 2  # reconnected after the failures


def test_malformed_answer_is_retried(fake):
    svc = make_service(fake)
    svc.connect()
    fake.failures = [b"not json"]
    assert len(svc.get_latest_closed_candles(Timeframe.H4, 3).frame) == 3


class Monotonic:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def limited_service(fake: FakeBinance, **source_kwargs):  # noqa: ANN003, ANN201
    mono = Monotonic()
    source = BinanceFuturesMarketDataSource(http_get=fake, monotonic=mono, **source_kwargs)
    svc = MarketDataService(source, binance_settings(), now=lambda: fake.now, sleep=lambda s: None)
    svc.connect()
    return svc, source, mono


def test_rate_limit_is_never_retried_and_no_request_is_sent_until_retry_after(fake):
    """Live incident 2026-12-05: a 429 retried 2 s later (data call + reconnect ping) became
    an IP ban (418). Now: one request, then nothing reaches Binance until Retry-After."""
    svc, source, mono = limited_service(fake)
    before = len(fake.calls)
    fake.failures = [HttpResponse(429, b"{}", {"Retry-After": "30"})]
    with pytest.raises(BinanceRateLimitError, match="30 s"):
        svc.get_latest_closed_candles(Timeframe.H1, 5)
    assert len(fake.calls) - before == 1  # no retry, no reconnect ping
    assert source.cooldown_remaining() == pytest.approx(30.0)
    mono.t += 29
    for call in (
        lambda: svc.get_current_quote(),
        lambda: svc.get_latest_closed_candles(Timeframe.H4, 3),
        lambda: svc.connect(),
    ):
        with pytest.raises(BinanceRateLimitError, match="request not sent"):
            call()
    assert not source.is_alive()
    assert len(fake.calls) - before == 1  # refused locally, never on the network
    mono.t += 1.5
    assert source.cooldown_remaining() == 0.0
    assert len(svc.get_latest_closed_candles(Timeframe.H1, 5).frame) == 5


def test_ip_ban_without_retry_after_uses_a_long_default(fake):
    svc, source, _ = limited_service(fake)
    fake.failures = [418]
    with pytest.raises(BinanceRateLimitError, match="HTTP 418"):
        svc.get_current_quote()
    assert source.cooldown_remaining() == pytest.approx(600.0)


def test_rate_limit_during_a_reconnect_stops_at_once(fake):
    """A transient error triggers a reconnect; a 429 on its ping ends the call (no more)."""
    svc, source, _ = limited_service(fake)
    before = len(fake.calls)
    fake.failures = [503, HttpResponse(429, b"{}", {"retry-after": "120"})]
    with pytest.raises(BinanceRateLimitError):
        svc.get_latest_closed_candles(Timeframe.H1, 5)
    assert len(fake.calls) - before == 2 and "/ping" in fake.calls[-1]
    assert source.cooldown_remaining() == pytest.approx(120.0)


@pytest.mark.parametrize(
    ("header", "expected"),
    [("abc", 60.0), ("-5", 60.0), ("nan", 60.0), ("0", 60.0), ("999999999", 3 * 24 * 3600.0)],
)
def test_unreadable_or_extreme_retry_after_is_bounded(fake, header, expected):
    _, source, _ = limited_service(fake)
    fake.failures = [HttpResponse(429, b"{}", {"Retry-After": header})]
    with pytest.raises(BinanceRateLimitError):
        source.resolve_symbol(SYMBOL)
    assert source.cooldown_remaining() == pytest.approx(expected)


def test_ip_weight_near_the_limit_pauses_before_binance_answers_429(fake):
    """The weight header counts every client of the IP: at the soft limit the answer is
    still used, then nothing is sent for 60 s."""
    svc, source, mono = limited_service(fake, weight_soft_limit=1200)
    fake.weight = 1199
    assert len(svc.get_latest_closed_candles(Timeframe.H1, 5).frame) == 5
    assert source.cooldown_remaining() == 0.0
    fake.weight = 1200
    assert len(svc.get_latest_closed_candles(Timeframe.H1, 5).frame) == 5
    assert source.cooldown_remaining() == pytest.approx(60.0)
    before = len(fake.calls)
    with pytest.raises(BinanceRateLimitError):
        svc.get_current_quote()
    assert len(fake.calls) == before
    mono.t += 60.5
    fake.weight = 10
    assert svc.get_current_quote().status is QuoteStatus.VALID


@pytest.mark.parametrize("bad", [0, 2400, -1, True, 1200.5])
def test_weight_soft_limit_is_validated(bad):
    with pytest.raises(ValueError, match="weight_soft_limit"):
        BinanceFuturesMarketDataSource(weight_soft_limit=bad)


def test_rate_limit_becomes_a_data_unavailable_cycle_in_the_paper_run():
    from gold_forecast.runtime import paper

    assert issubclass(BinanceRateLimitError, paper._DATA_ERRORS)


def test_persistent_outage_is_bounded_and_never_becomes_data(fake):
    svc = make_service(fake)
    svc.connect()
    before = len(fake.calls)
    fake.failures = [500] * 50
    with pytest.raises(MarketDataUnavailableError):
        svc.get_latest_closed_candles(Timeframe.H1, 5)
    attempts = svc.settings.max_attempts
    assert 1 <= sum("/klines" in c for c in fake.calls[before:]) <= attempts
    assert len(fake.calls) - before <= 2 * attempts  # data calls + reconnect pings, bounded


def test_client_error_is_not_retried(fake):
    svc = make_service(fake)
    svc.connect()
    before = len(fake.calls)
    fake.failures = [400]
    with pytest.raises(BinanceRequestError):
        svc.get_latest_closed_candles(Timeframe.H1, 5)
    assert len(fake.calls) - before == 1


def test_clock_skew_is_refused_on_connect(fake):
    fake.server_offset = pd.Timedelta(seconds=30)
    with pytest.raises(BinanceClockError):
        make_service(fake).connect()


@pytest.mark.parametrize("error", [URLError("refused"), TimeoutError("slow"), OSError("reset")])
def test_network_error_of_the_stdlib_transport_is_transient(monkeypatch, error):
    def fail(request, timeout):  # noqa: ANN001, ANN202
        assert request.get_method() == "GET" and not request.has_header("X-mbx-apikey")
        raise error

    monkeypatch.setattr(binance_module._OPENER, "open", fail)
    with pytest.raises(BinanceConnectionError):
        binance_module.urllib_http_get(BASE + "/fapi/v1/ping", 1.0)


# -- ATR: native validation replaces the MT5 parity gate ------------------------------------------


def test_native_atr_validation_sets_the_manifest_gate(fake):
    svc = make_service(fake)
    spec = svc.connect()
    series = svc.get_historical_candles(Timeframe.H1, fake.frames[Timeframe.H1].index[0])
    assert validate_native_atr(series, 14) == "PASSED"
    assert (
        validate_native_atr(series.frame.iloc[:14], 14, symbol=SYMBOL, timeframe="H1") == "FAILED"
    )
    manifest = provision_swing_manifest(
        series,
        analysis_start_utc=series.frame.index[0],
        settings=SwingSettings(warmup_bars=20),
        spec=spec,
        broker_timezone="UTC",
        broker_time_offset_hours=0,
        created_at=fake.now,
    )
    assert manifest.atr_parity_status is AtrParityStatus.PASSED and manifest.live_alerts_allowed
    assert manifest.broker_timezone == "UTC" and manifest.broker_server == "binance-usdm"


# -- end to end: Binance -> Swing -> Dow -> Trendline -> Entry -> Risk -> Signal -------------------


def _paper_e2e(tmp_path: Path, fake: FakeBinance, steps: int, restart_every: int | None):  # noqa: ANN202
    h1 = fake.frames[Timeframe.H1]
    first = len(h1) - steps
    fake.now = h1.index[first]
    svc = make_service(fake)
    spec = svc.connect()
    s1 = svc.get_historical_candles(Timeframe.H1, h1.index[0])
    h4_start = fake.frames[Timeframe.H4].index[0]
    s4 = svc.get_historical_candles(Timeframe.H4, h4_start)
    swing = SwingSettings(warmup_bars=20)
    manifests = [
        provision_swing_manifest(
            s,
            analysis_start_utc=s.frame.index[0],
            settings=swing,
            spec=spec,
            broker_timezone="UTC",
            broker_time_offset_hours=0,
            created_at=fake.now,
        )
        for s in (s1, s4)
    ]
    config = LivePipelineConfig(
        spec=spec,
        h1_manifest=manifests[0],
        h4_manifest=manifests[1],
        swing_settings=swing,
        gap_policy=GapPolicy.from_market_data_settings(svc.settings),
        dow_settings=load_dow_settings(),
        trendline_settings=load_trendline_settings(),
        entry_settings=load_entry_settings(),
    )
    fetch_series, fetch_quote = market_data_fetchers(svc, h1_start=h1.index[0], h4_start=h4_start)

    def make() -> PaperRunner:
        return PaperRunner(
            symbol=SYMBOL,
            fetch_series=fetch_series,
            fetch_quote=fetch_quote,
            analyze=lambda a, b: analyze_live(a, b, config),
            missing_hours=missing_hours_checker(svc.settings),
            risk_settings=load_risk_settings(),  # Q-108: taker 0.05 % per side
            signal_settings=SIM_SIGNAL,  # simulated quote age limit (TEST ONLY)
            leverage_settings=LEVERAGE,
            signal_store=SignalStore(tmp_path),
            clock=lambda: fake.now,
        )

    runner, reports = make(), []
    for k, t in enumerate(h1.index[first:]):
        if restart_every and k and k % restart_every == 0:
            runner = make()
        for sec in (62, 64):
            fake.now = t + pd.Timedelta(seconds=sec)
            reports.append(runner.run_cycle())
    return runner.ledger, reports, spec


def test_e2e_btcusdt_paper_run_closed_bars_restart_and_no_duplicates(tmp_path, fake):
    ledger, reports, spec = _paper_e2e(tmp_path / "a", fake, 40, None)
    again, _, _ = _paper_e2e(tmp_path / "b", fake, 40, 9)
    assert {r.status for r in reports} == {CycleStatus.OK}
    seen = [d.decision_id for r in reports for d in r.decisions]
    assert len(seen) == len(set(seen)) == len(ledger.decisions) > 0
    for d in ledger.decisions:
        assert d.structure_as_of == d.observed_at.floor("h")  # latest closed H1 bar
        assert d.observed_at <= d.processed_at
        s = d.signal
        if s is None:
            continue
        assert s.price_basis == "last"
        buy = s.side.value == "BUY"
        assert (
            (s.sl_price < s.entry_low <= s.entry_high < s.tp_price)
            if buy
            else (s.tp_price < s.entry_low <= s.entry_high < s.sl_price)
        )
        worst = s.entry_high if buy else s.entry_low
        expected = LEVERAGE.target_loss_usdt / (
            LEVERAGE.margin_usdt * abs(worst - s.sl_price) / worst
        )
        assert s.leverage.leverage_theoretical == pytest.approx(expected, rel=1e-9)
        for price in (s.sl_price, s.tp_price):
            assert abs(price / spec.trade_tick_size - round(price / spec.trade_tick_size)) < 1e-6
    assert [d.to_dict() for d in again.decisions] == [d.to_dict() for d in ledger.decisions]


# -- shared IP guard (a restart / another process never sends during a ban) -------------------


class Wall:
    def __init__(self) -> None:
        self.t = 1_800_000_000.0

    def __call__(self) -> float:
        return self.t


def test_ip_ban_is_shared_through_the_guard_file_with_a_restarted_process(fake, tmp_path):
    """A 418 received by one process is on disk: a new process (restart, dashboard,
    provisioning) refuses locally without any request until the ban ends."""
    wall = Wall()
    guard_file = tmp_path / "runtime" / "binance_ip_guard.json"
    first = binance_module.BinanceIpGuard(guard_file, wall=wall)
    svc, _, _ = limited_service(fake, ip_guard=first)
    fake.failures = [HttpResponse(418, b"{}", {"Retry-After": "1375"})]
    with pytest.raises(BinanceRateLimitError, match="HTTP 418"):
        svc.get_current_quote()
    stored = json.loads(guard_file.read_text(encoding="utf-8"))
    assert stored["http_status"] == 418 and stored["until_epoch"] == wall.t + 1375
    calls = len(fake.calls)
    wall.t += 1000
    restarted = BinanceFuturesMarketDataSource(
        http_get=fake, ip_guard=binance_module.BinanceIpGuard(guard_file, wall=wall)
    )
    with pytest.raises(BinanceRateLimitError, match="IP ban recorded"):
        restarted.connect()
    assert len(fake.calls) == calls  # nothing reached Binance
    assert restarted.cooldown_remaining() == pytest.approx(375.0)
    wall.t += 376
    other = BinanceFuturesMarketDataSource(
        http_get=fake, ip_guard=binance_module.BinanceIpGuard(guard_file, wall=wall)
    )
    other.connect()  # the ban is over: requests go out again
    assert len(fake.calls) == calls + 1


def test_ip_guard_never_shortens_an_active_ban(tmp_path):
    wall = Wall()
    guard = binance_module.BinanceIpGuard(tmp_path / "g.json", wall=wall)
    guard.record(1375, 418, "/fapi/v1/klines")
    guard.record(30, 429, "/fapi/v1/ping")
    assert guard.remaining() == pytest.approx(1375.0)
    guard.record(10**9, 418, "/fapi/v1/ping")
    assert guard.remaining() == pytest.approx(3 * 24 * 3600.0)  # bounded like Retry-After


@pytest.mark.parametrize("content", ["not json", "{}", '{"until_epoch": "x"}', "[1]"])
def test_unreadable_ip_guard_blocks_without_a_request(fake, tmp_path, content):
    """Fail closed: a damaged guard file refuses every request until an operator deletes it."""
    path = tmp_path / "binance_ip_guard.json"
    path.write_text(content, encoding="utf-8")
    source = BinanceFuturesMarketDataSource(http_get=fake, ip_guard=path)
    with pytest.raises(BinanceRateLimitError, match="IP guard"):
        source.connect()
    assert fake.calls == []


def test_production_sources_share_the_runtime_ip_guard_file():
    base, market = load_config(), load_market_data_config()
    settings = MarketDataSettings.from_config(base, market)
    expected = Path(base["paths"]["runtime_dir"]).name
    assert settings.binance_ip_guard_path is not None
    assert settings.binance_ip_guard_path.name == "binance_ip_guard.json"
    assert settings.binance_ip_guard_path.parent.name == expected
    source = build_market_data_source(settings)
    assert source.ip_guard is not None
    assert source.ip_guard.path == settings.binance_ip_guard_path
