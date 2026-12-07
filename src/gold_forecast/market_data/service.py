"""Market Data service: the single strategy-facing entry point for candles and quotes.

Guarantees for every ``CandleSeries`` it returns (fail closed otherwise):
    - only bars closed at the evaluation time ``now`` (ENG-21, ENG-22, DEC-PACK §5);
    - UTC open times on the bar grid of the source clock (UTC for Binance, broker server
      time for MT5; ENG-20, ENG-25, Q-108);
    - no duplicate / conflicting / invalid OHLC rows, nothing repaired (ENG-24, SWING-020);
    - gaps classified and reported, never filled (ENG-23, SWING-011, SWING-023);
    - for "latest" requests, a freshness check: stale data raises (SWING-023).
Data that fails these checks raises ``MarketDataQualityError`` (carrying the full
validation result) instead of being returned as if it were valid.

The evaluation time ``now`` is injectable: live code uses the wall clock, a replay
passes the simulated instant, and both get the same data for the same ``now``.

Data comes read-only through a ``MarketDataSource``: Binance USDⓈ-M public market data
(active, Q-108; ``build_market_data_source``) or MetaTrader 5 (research stage only); this
module never calls an order, account or position function (ARCH-001…008, ENG-53).
Connection problems are retried a bounded number of times and then raised: they never turn
into market data or signals.
"""

from __future__ import annotations

import copy
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TypeVar

import pandas as pd

from gold_forecast.data.mt5_client import MT5ConnectionError, MT5DataError
from gold_forecast.market_data.adapters import MarketDataSource, MT5MarketDataSource
from gold_forecast.market_data.atr import AtrResult, calculate_atr
from gold_forecast.market_data.binance import (
    BinanceConnectionError,
    BinanceDataError,
    BinanceFuturesMarketDataSource,
)
from gold_forecast.market_data.models import (
    Candle,
    CandleSeries,
    CandleValidationResult,
    MarketQuote,
    SymbolSpecification,
    Timeframe,
    require_utc,
)
from gold_forecast.market_data.settings import MarketDataSettings
from gold_forecast.market_data.timeframes import MultiTimeframeView, split_closed, synchronize
from gold_forecast.market_data.validation import (
    drop_identical_duplicates,
    evaluate_quote,
    validate_candles,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

_RETRYABLE: tuple[type[Exception], ...] = (
    MT5ConnectionError,
    MT5DataError,
    BinanceConnectionError,
    BinanceDataError,
)
_RECONNECT: tuple[type[Exception], ...] = (MT5ConnectionError, BinanceConnectionError)


class MarketDataError(RuntimeError):
    """Base class of Market Data service errors."""


class MarketDataUnavailableError(MarketDataError):
    """The data source could not deliver data after the bounded retries."""


class MarketDataQualityError(MarketDataError):
    """Candles failed validation; they are never handed to the strategy engines."""

    def __init__(self, result: CandleValidationResult, frame: pd.DataFrame) -> None:
        super().__init__(f"Market data rejected: {result.summary()}")
        self.result = result
        self.frame = frame


class SymbolSpecificationMismatchError(MarketDataError):
    """Stored data was collected with a different symbol specification (do not mix)."""


def build_market_data_source(settings: MarketDataSettings) -> MarketDataSource:
    """The active runtime source of ``settings`` (Q-108: Binance USDⓈ-M, read-only).

    MT5 is not an active runtime source any more: it is built only by the research-stage
    scripts, never here.
    """
    if not settings.is_binance:
        raise MarketDataError(
            f"source {settings.source!r} is not an active runtime source; "
            "configs/market_data.yaml must use source: binance_usdm (Q-108)"
        )
    return BinanceFuturesMarketDataSource(
        base_url=settings.binance_base_url,
        timeout_seconds=settings.binance_timeout_seconds,
        contract_type=settings.binance_contract_type,
        max_clock_skew_seconds=settings.max_clock_skew_seconds,
        ip_guard=settings.binance_ip_guard_path,
    )


def utc_now() -> datetime:
    """Current UTC time (the only wall-clock read of the engine, at the I/O edge)."""
    return datetime.now(UTC)


class MarketDataService:
    """Connect, fetch, validate and serve market data for one broker symbol."""

    def __init__(
        self,
        source: MarketDataSource,
        settings: MarketDataSettings,
        *,
        now: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.source = source
        self.settings = settings
        self.clock = settings.broker_clock()
        self._now = now
        self._sleep = sleep
        self._symbol: str | None = None
        self._spec: SymbolSpecification | None = None

    # -- connection -----------------------------------------------------------

    @property
    def symbol(self) -> str:
        """Broker symbol resolved by ``connect()``."""
        if self._symbol is None:
            raise MarketDataError("Not connected: call connect() first")
        return self._symbol

    def connect(self) -> SymbolSpecification:
        """Connect (bounded retries), resolve the symbol and read its specification."""
        self._with_retries("connect", self._open, reconnect=False)
        return self.get_symbol_info()

    def _open(self) -> None:
        self.source.connect()
        self._symbol = self.source.resolve_symbol(self.settings.symbol)
        if self.settings.verify_broker_clock:
            self.source.verify_clock(self._symbol, self._eval_time(None))

    def disconnect(self) -> None:
        """Close the data source connection (idempotent)."""
        self.source.disconnect()

    def __enter__(self) -> MarketDataService:
        self.connect()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.disconnect()

    def _with_retries(self, what: str, fn: Callable[[], T], *, reconnect: bool = True) -> T:
        """Run ``fn`` with at most ``max_attempts`` attempts; never loops forever."""
        attempts = self.settings.max_attempts
        last: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                return fn()
            except _RETRYABLE as exc:
                last = exc
                logger.warning("%s failed (attempt %d/%d): %s", what, attempt, attempts, exc)
                if attempt == attempts:
                    break
                self._sleep(self.settings.retry_delay_seconds)
                if reconnect and isinstance(exc, _RECONNECT):
                    try:
                        self.source.disconnect()
                        self._open()
                        logger.info("Reconnected to the market data source")
                    except _RETRYABLE as reconnect_exc:
                        last = reconnect_exc
                        logger.warning("Reconnect failed: %s", reconnect_exc)
        raise MarketDataUnavailableError(
            f"{what} failed after {attempts} attempt(s): {last}"
        ) from last

    def _eval_time(self, now: datetime | None) -> pd.Timestamp:
        return require_utc(now if now is not None else self._now(), "now")

    # -- symbol / quotes ------------------------------------------------------

    def get_symbol_info(self, *, refresh: bool = False) -> SymbolSpecification:
        """Digits, point, tick size and candle price basis (cached after the first read)."""
        if self._spec is None or refresh:
            symbol = self.symbol
            now = self._eval_time(None)
            spec = self._with_retries(
                "symbol_info", lambda: self.source.symbol_specification(symbol, now)
            )
            if self._spec is not None and spec.spec_hash != self._spec.spec_hash:
                logger.warning(
                    "Symbol specification of %s changed: %s -> %s",
                    symbol,
                    self._spec.identity(),
                    spec.identity(),
                )
            self._spec = spec
        return self._spec

    def get_current_quote(self, *, now: datetime | None = None) -> MarketQuote:
        """Live Bid/Ask with an explicit status; only ``VALID`` may be used (RISK-008)."""
        symbol = self.symbol
        tick = self._with_retries("symbol_info_tick", lambda: self.source.latest_tick(symbol))
        quote = evaluate_quote(
            symbol,
            tick,
            received_at=self._eval_time(now),
            max_age_seconds=self.settings.quote_max_age_seconds,
            point=self._spec.point if self._spec else None,
        )
        if not quote.is_valid:
            logger.warning("Quote %s not usable: %s %s", symbol, quote.status, quote.reasons)
        return quote

    # -- candles --------------------------------------------------------------

    def validate_candles(
        self,
        frame: pd.DataFrame,
        timeframe: Timeframe | str,
        *,
        as_of: datetime | None = None,
        min_bars: int = 1,
        check_freshness: bool = False,
    ) -> CandleValidationResult:
        """``validation.validate_candles`` with this service's clock and broker schedule."""
        return validate_candles(
            frame,
            symbol=self._symbol or self.settings.symbol,
            timeframe=timeframe,
            clock=self.clock,
            rules=self.settings.gap_rules,
            max_unexpected_gap_hours=self.settings.max_unexpected_gap_hours,
            as_of=as_of,
            min_bars=min_bars,
            check_freshness=check_freshness,
        )

    def _serve(
        self,
        raw: pd.DataFrame,
        tf: Timeframe,
        now: pd.Timestamp,
        *,
        min_bars: int,
        check_freshness: bool,
        tail: int | None = None,
    ) -> CandleSeries:
        """Drop unclosed bars, validate, and return the series or raise."""
        frame, n_identical = drop_identical_duplicates(raw)
        closed, not_closed = split_closed(frame, tf, now)
        if len(not_closed):
            logger.info(
                "%s %s: %d bar(s) not closed at %s left out (forming bar)",
                self.symbol,
                tf.value,
                len(not_closed),
                now,
            )
        if tail is not None:
            closed = closed.tail(tail)
        result = self.validate_candles(
            closed, tf, as_of=now, min_bars=min_bars, check_freshness=check_freshness
        )
        if n_identical:
            logger.info("%d exact duplicate bar(s) were removed before validation", n_identical)
        if not result.is_usable:
            raise MarketDataQualityError(result, closed)
        return CandleSeries(self.symbol, tf, closed.copy(), now, result)

    def get_historical_candles(
        self,
        timeframe: Timeframe | str,
        start: datetime,
        end: datetime | None = None,
        *,
        now: datetime | None = None,
        min_bars: int = 1,
    ) -> CandleSeries:
        """Closed bars with open time in ``[start, end)``, as visible at ``now``.

        ``end`` defaults to ``now`` and is clamped to it. No freshness check: a historical
        window may legitimately end in the past. Unclassified gaps are accepted and
        reported (SWING-023).
        """
        tf = Timeframe.parse(timeframe)
        now_ts = self._eval_time(now)
        start_ts = require_utc(start, "start")
        end_ts = min(require_utc(end, "end"), now_ts) if end is not None else now_ts
        if start_ts >= end_ts:
            raise ValueError(f"start ({start_ts}) must be before end ({end_ts})")
        symbol = self.symbol
        raw = self._with_retries(
            f"fetch {tf.value} range",
            lambda: self.source.fetch_range(
                symbol, tf, start_ts.to_pydatetime(), end_ts.to_pydatetime()
            ),
        )
        return self._serve(raw, tf, now_ts, min_bars=min_bars, check_freshness=False)

    def get_latest_closed_candles(
        self,
        timeframe: Timeframe | str,
        count: int | None = None,
        *,
        now: datetime | None = None,
        check_freshness: bool = True,
    ) -> CandleSeries:
        """The ``count`` most recent **closed** bars (default: ``history.latest_bars``).

        One extra bar is requested because the source usually returns the forming bar.
        Fewer than ``count`` closed bars -> ``INSUFFICIENT`` (history is never assumed to
        be complete). With ``check_freshness`` (default, live use) data that stopped
        updating while the market should be open raises (SWING-023).
        """
        tf = Timeframe.parse(timeframe)
        n = count if count is not None else self.settings.latest_bars[tf]
        if n < 1:
            raise ValueError("count must be positive")
        now_ts = self._eval_time(now)
        symbol = self.symbol
        raw = self._with_retries(
            f"fetch latest {tf.value}", lambda: self.source.fetch_latest(symbol, tf, n + 1)
        )
        return self._serve(raw, tf, now_ts, min_bars=n, check_freshness=check_freshness, tail=n)

    def get_latest_closed_candle(
        self, timeframe: Timeframe | str, *, now: datetime | None = None
    ) -> Candle:
        """The most recent closed bar (fresh, validated)."""
        series = self.get_latest_closed_candles(timeframe, 1, now=now)
        latest = series.latest()
        if latest is None:  # pragma: no cover - INSUFFICIENT raises before
            raise MarketDataError("No closed candle available")
        return latest

    def get_multi_timeframe_view(
        self,
        *,
        now: datetime | None = None,
        h1_count: int | None = None,
        h4_count: int | None = None,
    ) -> MultiTimeframeView:
        """Closed H1 and H4 bars visible at the same instant ``now`` (ENTRY-006/008)."""
        now_ts = self._eval_time(now)
        h1 = self.get_latest_closed_candles(Timeframe.H1, h1_count, now=now_ts)
        h4 = self.get_latest_closed_candles(Timeframe.H4, h4_count, now=now_ts)
        return synchronize(h1, h4, now_ts)

    # -- indicators -----------------------------------------------------------

    def calculate_atr(self, series: CandleSeries, period: int | None = None) -> AtrResult:
        """ATR (SWING-016) of ``series``, computed from that timeframe's bars only."""
        return calculate_atr(
            series, period or self.settings.atr_period, method=self.settings.atr_method
        )

    # -- stored history (MT5 only) --------------------------------------------

    def sync_history(self, timeframe: Timeframe | str, *, now: datetime | None = None) -> Any:
        """Incrementally update ``data/raw/<symbol>_<tf>.*`` from MT5 (closed bars only).

        Reuses ``data.collect.collect`` (overlap re-download, merge that never drops stored
        bars, de-duplication, quality validation with the server-time grid, atomic writes).
        A lost connection is retried within ``connection.max_attempts`` (reconnect between
        attempts); after that ``MarketDataUnavailableError`` is raised and nothing is written.
        The symbol specification is stored next to the data; a different specification
        than the stored one is refused (data from different price grids is not mixed).
        """
        from gold_forecast.data.collect import CollectionSettings, collect
        from gold_forecast.data.storage import (
            RawPaths,
            dataset_stem,
            read_metadata,
            write_metadata,
        )

        if not isinstance(self.source, MT5MarketDataSource):
            raise MarketDataError("sync_history needs the MT5 data source")
        if not self.settings.base_config:
            raise MarketDataError("sync_history needs settings built with from_config()")
        tf = Timeframe.parse(timeframe)
        now_ts = self._eval_time(now)
        spec = self.get_symbol_info(refresh=True)
        config = copy.deepcopy(self.settings.base_config)
        config["data"]["timeframe"] = tf.value
        settings = CollectionSettings.from_config(
            config, now_ts.to_pydatetime(), symbol=self.symbol
        )
        paths = RawPaths.for_dataset(settings.raw_dir, self.symbol, tf.value)
        spec_path = paths.metadata.with_name(f"{dataset_stem(self.symbol, tf.value)}.symbol.json")
        stored = read_metadata(spec_path)
        if stored is not None and stored.get("spec_hash") != spec.spec_hash:
            raise SymbolSpecificationMismatchError(
                f"{spec_path.name} was collected with {stored}; the broker now reports "
                f"{spec.to_dict()}. Use a separate data directory or a full refresh."
            )
        # ``collect`` writes only after the whole download validated (atomic writes) and
        # re-reads the stored files on every call, so a bounded retry after a lost
        # connection cannot duplicate or drop stored bars. The spec sidecar is written only
        # after a successful sync.
        source = self.source
        result = self._with_retries(
            f"sync {tf.value} history",
            lambda: collect(source.client, settings, now_ts.to_pydatetime()),
        )
        write_metadata(spec.to_dict(), spec_path)
        return result
