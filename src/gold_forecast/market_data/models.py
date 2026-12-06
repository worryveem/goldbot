"""Data models of the Market Data Engine (DATA_CONTRACTS §1, §1.1, §1.2).

All objects are immutable values (ENG-11). Prices are float64 and never rounded here;
timestamps are timezone-aware UTC (ENG-20). The in-memory format of a candle series is
the project's canonical candle ``DataFrame`` (``quality.REQUIRED_COLUMNS``, UTC index
named ``time`` = candle *open* time); ``Candle`` is the logical contract of one row.

Two different spreads exist and must not be confused:
    - ``Candle.spread_points``: the per-bar spread stored by MT5 with the historical bar,
      in *points*; it is a bar-level summary, not a tick-accurate spread.
    - ``MarketQuote.spread``: ``ask - bid`` of the current live tick, in price units.

Binance USDⓈ-M klines (Q-108) are last-trade OHLC (``PriceSource.LAST``) and carry no
historical spread: the canonical ``spread`` column is 0 for them and is never read
(``SymbolSpecification.bar_spreads`` returns 0, the entry-zone spread adjustment of Q-108).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.quality import REQUIRED_COLUMNS, TIMEFRAME_MINUTES, bar_duration


class Timeframe(StrEnum):
    """Timeframes served by the Market Data Engine (GEN-02: extensible).

    H4 gives the Dow direction filter, H1 the execution analysis (ENTRY-006, TG-08). M15 is a
    second, independent execution timeframe with no higher-timeframe filter (DEC-M15-001).
    M30 is the execution timeframe of Trendline V1 with an H1 Dow filter (DEC-STRAT-008).
    """

    H1 = "H1"
    H4 = "H4"
    M15 = "M15"
    M30 = "M30"

    @classmethod
    def parse(cls, value: str | Timeframe) -> Timeframe:
        """Return the timeframe for ``value`` (case-insensitive) or raise ``ValueError``."""
        try:
            return cls(str(value).upper())
        except ValueError as exc:
            supported = ", ".join(t.value for t in cls)
            raise ValueError(f"Invalid timeframe {value!r}; supported: {supported}") from exc

    @property
    def duration(self) -> pd.Timedelta:
        """Nominal bar length."""
        return bar_duration(self.value)

    @property
    def minutes(self) -> int:
        """Nominal bar length in minutes."""
        return TIMEFRAME_MINUTES[self.value]


# DEC-M15-001: execution timeframe -> timeframe of its Dow direction filter. H1 keeps the H4
# filter of ENTRY-006; M15 runs alone: its "direction" Dow is its own Dow, which adds no
# condition beyond TREND-005 (the execution Dow already has to be in the side's trend).
# DEC-STRAT-008: M30 (Trendline V1) is filtered by the H1 Dow, computed from the closed M30
# bars of the same run (TLV1-003), so an M30 run needs no H1 manifest (``run_manifests``).
EXECUTION_TIMEFRAMES: dict[Timeframe, Timeframe] = {
    Timeframe.H1: Timeframe.H4,
    Timeframe.M15: Timeframe.M15,
    Timeframe.M30: Timeframe.H1,
}


def run_manifests(timeframe: Timeframe | str) -> tuple[Timeframe, ...]:
    """Manifests a live run of ``timeframe`` needs: (H1, H4) for H1, (M15,) for M15 and
    (M30,) for M30 (its H1 filter is resampled from the M30 bars, DEC-STRAT-008)."""
    tf = Timeframe.parse(timeframe)
    if tf is Timeframe.M30:
        return (tf,)
    return tuple(dict.fromkeys((tf, direction_timeframe_for(tf))))


def direction_timeframe_for(timeframe: Timeframe | str) -> Timeframe:
    """Direction-filter timeframe of an execution timeframe (``ValueError`` if not one)."""
    tf = Timeframe.parse(timeframe)
    if tf not in EXECUTION_TIMEFRAMES:
        supported = ", ".join(t.value for t in EXECUTION_TIMEFRAMES)
        raise ValueError(f"{tf.value} is not an execution timeframe; supported: {supported}")
    return EXECUTION_TIMEFRAMES[tf]


class PriceSource(StrEnum):
    """Price basis of the candles (DOW-18): MT5 ``chart_mode`` or Binance last-trade (Q-108)."""

    BID = "bid"
    LAST = "last"
    UNKNOWN = "unknown"

    @classmethod
    def from_chart_mode(cls, chart_mode: Any) -> PriceSource:
        """MT5 ``SYMBOL_CHART_MODE_BID = 0``, ``SYMBOL_CHART_MODE_LAST = 1``."""
        return {0: cls.BID, 1: cls.LAST}.get(chart_mode, cls.UNKNOWN)


def require_utc(value: datetime | pd.Timestamp, name: str = "timestamp") -> pd.Timestamp:
    """Return ``value`` as a UTC ``pd.Timestamp``; naive values are rejected (ENG-20)."""
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        raise ValueError(f"{name} is timezone-naive; refusing to guess its time zone")
    return ts.tz_convert("UTC")


@dataclass(frozen=True)
class Candle:
    """One OHLC bar. Unique key: ``(symbol, timeframe, open_time)``.

    ``open_time`` (alias ``timestamp_utc``) is the UTC *open* time; ``close_time`` is the
    nominal close (``open_time + bar length``). A Friday bar that stops trading early
    still closes at its nominal time: this only delays its use, it never leaks the future.
    """

    symbol: str
    timeframe: Timeframe
    open_time: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread_points: int
    real_volume: int
    is_closed: bool

    @property
    def timestamp_utc(self) -> pd.Timestamp:
        """Alias of ``open_time`` (UTC open time of the bar)."""
        return self.open_time

    @property
    def close_time(self) -> pd.Timestamp:
        """Nominal close time; the bar may be used only at or after this instant (ENG-21)."""
        return self.open_time + self.timeframe.duration

    @property
    def key(self) -> tuple[str, str, pd.Timestamp]:
        """Unique identity ``(symbol, timeframe, open_time)``."""
        return (self.symbol, self.timeframe.value, self.open_time)


@dataclass(frozen=True)
class SymbolSpecification:
    """Symbol metadata (DATA_CONTRACTS §1.2): MT5 ``symbol_info`` or Binance ``exchangeInfo``.

    ``point`` is not always ``trade_tick_size`` (RISK-010); both are kept. ``spread_points``
    is the terminal's *current* spread in points at retrieval time (informational only).
    For Binance (Q-108) ``trade_tick_size`` is ``PRICE_FILTER.tickSize`` and
    ``quantity_step`` is ``LOT_SIZE.stepSize`` (never inferred from the precision fields);
    ``point`` equals the tick size and ``contract_type`` is e.g. ``PERPETUAL``.
    """

    symbol: str
    broker_server: str | None
    digits: int
    point: float
    trade_tick_size: float
    price_source: PriceSource
    retrieved_at: pd.Timestamp
    trade_tick_value: float | None = None
    trade_contract_size: float | None = None
    currency_base: str | None = None
    currency_profit: str | None = None
    spread_float: bool | None = None
    spread_points: int | None = None
    quantity_step: float | None = None
    contract_type: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.digits, int) or self.digits < 0:
            raise ValueError(f"Invalid digits for {self.symbol}: {self.digits!r}")
        for name in ("point", "trade_tick_size"):
            value = getattr(self, name)
            if value is None or not math.isfinite(value) or value <= 0:
                raise ValueError(f"Invalid {name} for {self.symbol}: {value!r} (must be > 0)")
        step = self.quantity_step
        if step is not None and not (math.isfinite(step) and step > 0):
            raise ValueError(f"Invalid quantity_step for {self.symbol}: {step!r} (must be > 0)")
        object.__setattr__(self, "retrieved_at", require_utc(self.retrieved_at, "retrieved_at"))

    def identity(self) -> dict[str, Any]:
        """Fields that define the price grid; a change means data must not be mixed."""
        return {
            "symbol": self.symbol,
            "broker_server": self.broker_server,
            "digits": self.digits,
            "point": self.point,
            "trade_tick_size": self.trade_tick_size,
            "price_source": self.price_source.value,
        }

    @property
    def spec_hash(self) -> str:
        """SHA-256 of ``identity()`` (stable across runs)."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def points_to_price(self, points: float) -> float:
        """Convert MT5 points (e.g. a bar spread) to price units using ``point``."""
        return float(points) * self.point

    def bar_spreads(self, frame: pd.DataFrame) -> np.ndarray:
        """Historical per-bar spread in price units (ENTRY-009, RISK-017, BT-002).

        Bid candles (MT5): the stored bar spread x ``point``. Last-trade candles (Binance,
        Q-108): no historical spread exists, so the adjustment is 0 - the column is not read
        and nothing is fabricated.
        """
        if self.price_source is PriceSource.LAST:
            return np.zeros(len(frame), dtype="float64")
        return frame["spread"].to_numpy(dtype="float64") * self.point

    def floor_quantity(self, quantity: float) -> float:
        """``quantity`` floored to ``quantity_step`` (display / calculation only, no order)."""
        if self.quantity_step is None:
            raise ValueError(f"No quantity step known for {self.symbol}")
        if not (math.isfinite(quantity) and quantity >= 0):
            raise ValueError(f"quantity must be finite and >= 0, got {quantity!r}")
        step = Decimal(repr(self.quantity_step))
        return float((Decimal(repr(float(quantity))) // step) * step)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable representation (stored next to the raw data)."""
        return {
            **self.identity(),
            "trade_tick_value": self.trade_tick_value,
            "trade_contract_size": self.trade_contract_size,
            "currency_base": self.currency_base,
            "currency_profit": self.currency_profit,
            "spread_float": self.spread_float,
            "spread_points": self.spread_points,
            "quantity_step": self.quantity_step,
            "contract_type": self.contract_type,
            "retrieved_at": self.retrieved_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "spec_hash": self.spec_hash,
        }


@dataclass(frozen=True)
class RawTick:
    """Last tick as delivered by a data source, with its time already converted to UTC."""

    bid: float | None
    ask: float | None
    time_utc: pd.Timestamp | None
    source: str = "mt5_tick"  # "binance_book_ticker" for Binance USDⓈ-M (Q-108)


class QuoteStatus(StrEnum):
    """Validity of a live quote. Only ``VALID`` may be used (RISK-008)."""

    VALID = "VALID"
    MISSING = "MISSING"  # no tick returned (symbol never quoted, market data unavailable)
    INVALID_PRICES = "INVALID_PRICES"  # NaN / non-positive / ask < bid
    STALE = "STALE"  # older than quote.max_age_seconds
    CLOCK_SKEW = "CLOCK_SKEW"  # quote time is ahead of the local clock by > max age
    FRESHNESS_UNKNOWN = "FRESHNESS_UNKNOWN"  # max age not configured (Q-074): fail closed


@dataclass(frozen=True)
class MarketQuote:
    """Live Bid/Ask quote (DATA_CONTRACTS §1.1). Never synthesised: a missing tick stays missing.

    ``quote_time`` is the MT5 tick time converted from broker server time to UTC
    (Q-092); ``received_at`` is the local UTC clock at reception. ``spread`` is
    ``ask - bid`` in price units, ``spread_points`` the same in points.
    """

    symbol: str
    status: QuoteStatus
    received_at: pd.Timestamp
    bid: float | None = None
    ask: float | None = None
    quote_time: pd.Timestamp | None = None
    point: float | None = None
    source: str = "mt5_tick"
    reasons: tuple[str, ...] = ()

    @property
    def is_valid(self) -> bool:
        """True only for a fresh, consistent quote."""
        return self.status is QuoteStatus.VALID

    @property
    def spread(self) -> float | None:
        """``ask - bid`` in price units (None when prices are unavailable)."""
        if self.bid is None or self.ask is None:
            return None
        return self.ask - self.bid

    @property
    def spread_points(self) -> float | None:
        """Spread in points (None without prices or ``point``)."""
        spread = self.spread
        if spread is None or not self.point:
            return None
        return spread / self.point

    @property
    def age_seconds(self) -> float | None:
        """``received_at - quote_time`` in seconds."""
        if self.quote_time is None:
            return None
        return (self.received_at - self.quote_time).total_seconds()


class DataStatus(StrEnum):
    """Outcome of candle validation. Only ``OK`` and ``WARNING`` are usable."""

    OK = "OK"
    WARNING = "WARNING"  # usable; findings recorded (e.g. accepted unclassified gaps)
    EMPTY = "EMPTY"
    INSUFFICIENT = "INSUFFICIENT"  # fewer bars than required
    STALE = "STALE"  # no new closed bar while the market should be open (SWING-023)
    INVALID = "INVALID"  # contract violation: never served to the strategy


USABLE_STATUSES: frozenset[DataStatus] = frozenset({DataStatus.OK, DataStatus.WARNING})


@dataclass(frozen=True)
class QualityIssue:
    """One validation finding. ``blocking`` issues make the data unusable."""

    code: str
    message: str
    blocking: bool
    count: int = 1
    examples: tuple[str, ...] = ()


@dataclass(frozen=True)
class CandleValidationResult:
    """Structured result of ``validate_candles``."""

    symbol: str
    timeframe: Timeframe
    status: DataStatus
    n_rows: int
    issues: tuple[QualityIssue, ...] = ()
    gap_counts: dict[str, int] = field(default_factory=dict)
    first_open_time: pd.Timestamp | None = None
    last_open_time: pd.Timestamp | None = None
    as_of: pd.Timestamp | None = None

    @property
    def is_usable(self) -> bool:
        """True when the data may be given to the strategy engines."""
        return self.status in USABLE_STATUSES

    @property
    def errors(self) -> tuple[QualityIssue, ...]:
        """Blocking issues."""
        return tuple(i for i in self.issues if i.blocking)

    @property
    def warnings(self) -> tuple[QualityIssue, ...]:
        """Non-blocking issues."""
        return tuple(i for i in self.issues if not i.blocking)

    def has(self, code: str) -> bool:
        """True when an issue with ``code`` was found."""
        return any(i.code == code for i in self.issues)

    def summary(self) -> str:
        """One-line description for logs."""
        codes = ", ".join(f"{i.code}({i.count})" for i in self.issues) or "no issues"
        head = f"{self.symbol} {self.timeframe.value}: {self.status.value}"
        return f"{head}, {self.n_rows} bars, {codes}"


@dataclass(frozen=True)
class CandleSeries:
    """Closed, validated candles of one ``(symbol, timeframe)`` as of ``as_of``.

    ``frame`` is the canonical candle ``DataFrame``; every row is closed at ``as_of``
    (``open_time + bar <= as_of``). Accessors return copies so the series stays immutable.
    """

    symbol: str
    timeframe: Timeframe
    frame: pd.DataFrame
    as_of: pd.Timestamp
    quality: CandleValidationResult

    def __post_init__(self) -> None:
        object.__setattr__(self, "as_of", require_utc(self.as_of, "as_of"))
        missing = [c for c in REQUIRED_COLUMNS if c not in self.frame.columns]
        if missing:
            raise ValueError(f"Candle frame is missing columns {missing}")
        idx = self.frame.index
        if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None or str(idx.tz) != "UTC":
            raise ValueError("Candle frame index must be a UTC DatetimeIndex (ENG-20)")
        if not (idx.is_monotonic_increasing and idx.is_unique):
            raise ValueError("Candle open times must be strictly increasing (ENG-24)")
        if self.quality.timeframe is not self.timeframe or self.quality.symbol != self.symbol:
            raise ValueError(
                f"Quality result of {self.quality.symbol} {self.quality.timeframe.value} does "
                f"not describe {self.symbol} {self.timeframe.value}"
            )
        if not self.quality.is_usable:
            raise ValueError(
                f"Candles with quality {self.quality.status.value} must not be served "
                "(fail closed, SWING-020)"
            )
        if len(self.frame):
            last_close = self.frame.index[-1] + self.timeframe.duration
            if last_close > self.as_of:
                raise ValueError(
                    f"{self.symbol} {self.timeframe.value}: bar {self.frame.index[-1]} is not "
                    f"closed at {self.as_of} (closed-candle policy, ENG-22)"
                )

    def __len__(self) -> int:
        return len(self.frame)

    @property
    def data(self) -> pd.DataFrame:
        """Copy of the candle frame."""
        return self.frame.copy()

    def __iter__(self) -> Iterator[Candle]:
        return iter(self.to_candles())

    def to_candles(self) -> tuple[Candle, ...]:
        """All rows as ``Candle`` objects (``is_closed=True``)."""
        return tuple(
            Candle(
                symbol=self.symbol,
                timeframe=self.timeframe,
                open_time=ts,
                open=float(row.open),
                high=float(row.high),
                low=float(row.low),
                close=float(row.close),
                tick_volume=int(row.tick_volume),
                spread_points=int(row.spread),
                real_volume=int(row.real_volume),
                is_closed=True,
            )
            for ts, row in zip(self.frame.index, self.frame.itertuples(index=False), strict=True)
        )

    def latest(self) -> Candle | None:
        """The most recent closed candle, or None for an empty series."""
        if not len(self.frame):
            return None
        return self.to_candles_tail(1)[0]

    def to_candles_tail(self, n: int) -> tuple[Candle, ...]:
        """The last ``n`` rows as ``Candle`` objects."""
        tail = CandleSeries(
            self.symbol, self.timeframe, self.frame.tail(n), self.as_of, self.quality
        )
        return tail.to_candles()
