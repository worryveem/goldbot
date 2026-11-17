"""Data sources behind the Market Data Engine: MT5 (read-only) and historical replay.

``MarketDataSource`` is the boundary between the analysis code and the outside world;
analysis never touches the ``MetaTrader5`` package (ENG-12, ENG-55). Implementations:

- ``MT5MarketDataSource``: wraps ``data.mt5_client.MT5Client``. Only data / information
  functions are used (``initialize``, ``shutdown``, ``last_error``, ``account_info``,
  ``terminal_info``, ``symbol_info``, ``symbol_info_tick``, ``symbol_select``,
  ``symbols_get``, ``copy_rates_range``, ``copy_rates_from_pos``) - never an order or
  position function (ARCH-004, ENG-53). Bar and tick times are broker server time and
  are converted to UTC with ``BrokerClock`` (ENG-20, Q-092).
- ``ReplayMarketDataSource``: serves stored candles as they were visible at a simulated
  ``now``: only bars already closed at ``now`` are returned, so a stored (complete) bar
  can never leak its future OHLC. It has no ticks (quotes are ``MISSING``).

Sources may return the still-forming bar (MT5 does); dropping it is the service's job.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Protocol, runtime_checkable

import pandas as pd

from gold_forecast.data.collect import verify_broker_clock
from gold_forecast.data.mt5_client import (
    BrokerClock,
    MT5Client,
    MT5ConnectionError,
    SymbolNotFoundError,
)
from gold_forecast.data.quality import empty_candles, ensure_utc_index, normalize_columns
from gold_forecast.market_data.models import (
    PriceSource,
    RawTick,
    SymbolSpecification,
    Timeframe,
    require_utc,
)
from gold_forecast.market_data.timeframes import closed_as_of

logger = logging.getLogger(__name__)


class SymbolSpecificationError(ValueError):
    """The broker returned unusable symbol metadata (e.g. point or tick size <= 0)."""


@runtime_checkable
class MarketDataSource(Protocol):
    """Read-only market data provider (MT5 terminal, stored history, test double)."""

    @property
    def broker_server(self) -> str | None:
        """Broker server name (None when unknown)."""
        ...

    def connect(self) -> None:
        """Open the connection; raise ``MT5ConnectionError`` on failure."""
        ...

    def disconnect(self) -> None:
        """Close the connection (idempotent)."""
        ...

    def is_alive(self) -> bool:
        """True when connected and answering."""
        ...

    def resolve_symbol(self, symbol: str) -> str:
        """Exact broker symbol name; raise ``SymbolNotFoundError`` (never auto-picked)."""
        ...

    def verify_clock(self, symbol: str, now: datetime) -> None:
        """Check the configured broker clock against live data when possible."""
        ...

    def symbol_specification(self, symbol: str, now: datetime) -> SymbolSpecification:
        """Digits, point, tick size and candle price basis of ``symbol``."""
        ...

    def fetch_range(
        self, symbol: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> pd.DataFrame:
        """Canonical candles with open time in ``[start, end)``; may include a forming bar."""
        ...

    def fetch_latest(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        """Up to ``count`` most recent candles; may include the forming bar."""
        ...

    def latest_tick(self, symbol: str) -> RawTick | None:
        """Last Bid/Ask tick (UTC time) or None when there is none."""
        ...


def specification_from_properties(
    props: Mapping[str, object], broker_server: str | None, now: datetime
) -> SymbolSpecification:
    """Build a ``SymbolSpecification`` from ``symbol_info`` attributes (no defaults invented)."""
    try:
        return SymbolSpecification(
            symbol=str(props["name"]),
            broker_server=broker_server,
            digits=int(props["digits"]),  # type: ignore[arg-type]
            point=float(props["point"]),  # type: ignore[arg-type]
            trade_tick_size=float(props["trade_tick_size"]),  # type: ignore[arg-type]
            price_source=PriceSource.from_chart_mode(props.get("chart_mode")),
            retrieved_at=require_utc(now, "now"),
            trade_tick_value=_opt_float(props.get("trade_tick_value")),
            trade_contract_size=_opt_float(props.get("trade_contract_size")),
            currency_base=_opt_str(props.get("currency_base")),
            currency_profit=_opt_str(props.get("currency_profit")),
            spread_float=None if props.get("spread_float") is None else bool(props["spread_float"]),
            spread_points=None if props.get("spread") is None else int(props["spread"]),  # type: ignore[arg-type]
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise SymbolSpecificationError(
            f"Unusable symbol metadata for {props.get('name')!r}: {exc}"
        ) from exc


def _opt_float(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


def _opt_str(value: object) -> str | None:
    return None if value in (None, "") else str(value)


def tick_from_mt5(tick: object, clock: BrokerClock) -> RawTick:
    """Convert an MT5 tick (server-clock ``time_msc`` / ``time``) to a ``RawTick`` in UTC."""
    msc = getattr(tick, "time_msc", None) or 0
    sec = getattr(tick, "time", None) or 0
    if msc:
        time_utc = clock.server_epoch_to_utc(float(msc) / 1000.0)
    elif sec:
        time_utc = clock.server_epoch_to_utc(float(sec))
    else:
        time_utc = None
    bid = getattr(tick, "bid", None)
    ask = getattr(tick, "ask", None)
    return RawTick(
        bid=None if bid is None else float(bid),
        ask=None if ask is None else float(ask),
        time_utc=time_utc,
    )


class MT5MarketDataSource:
    """``MarketDataSource`` over a read-only ``MT5Client``."""

    def __init__(self, client: MT5Client, clock: BrokerClock, *, chunk_days: int = 30) -> None:
        self.client = client
        self.clock = clock
        self.chunk_days = chunk_days

    @property
    def broker_server(self) -> str | None:
        """Server of the logged-in account (None before connect)."""
        return self.client.broker.server if self.client.broker else None

    def connect(self) -> None:
        """Initialise the terminal (bounded by ``MT5Credentials.timeout_ms``)."""
        self.client.connect()

    def disconnect(self) -> None:
        """Shut the terminal connection down (safe to call twice)."""
        self.client.shutdown()

    def is_alive(self) -> bool:
        """True when the terminal answers."""
        return self.client.is_alive()

    def resolve_symbol(self, symbol: str) -> str:
        """Check the symbol exists and select it in Market Watch if hidden."""
        return self.client.resolve_symbol(symbol)

    def verify_clock(self, symbol: str, now: datetime) -> None:
        """Compare the configured server clock with the latest tick (ENG-20)."""
        verify_broker_clock(self.client, symbol, self.clock, now)

    def symbol_specification(self, symbol: str, now: datetime) -> SymbolSpecification:
        """Read ``symbol_info`` and validate digits / point / tick size."""
        return specification_from_properties(
            self.client.symbol_properties(symbol), self.broker_server, now
        )

    def fetch_range(
        self, symbol: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> pd.DataFrame:
        """Chunked ``copy_rates_range`` converted to UTC."""
        return self.client.fetch_rates(
            symbol, timeframe.value, start, end, self.clock, self.chunk_days
        )

    def fetch_latest(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        """``copy_rates_from_pos(symbol, tf, 0, count)``: includes the forming bar."""
        return self.client.fetch_latest_rates(symbol, timeframe.value, count, self.clock)

    def latest_tick(self, symbol: str) -> RawTick | None:
        """``symbol_info_tick`` converted to UTC (None when no tick)."""
        tick = self.client.latest_tick(symbol)
        return None if tick is None else tick_from_mt5(tick, self.clock)


class ReplayMarketDataSource:
    """Stored candles served as of a simulated ``now`` (historical replay, no look-ahead).

    ``frames`` maps each timeframe to canonical candles of ``symbol`` (closed bars, e.g.
    from ``data/raw``). ``set_now`` moves the replay clock; bars not closed at ``now`` are
    never returned. ``specification`` is optional (the stored symbol metadata).
    """

    def __init__(
        self,
        symbol: str,
        frames: Mapping[Timeframe, pd.DataFrame],
        *,
        now: datetime,
        specification: SymbolSpecification | None = None,
        broker_server: str | None = None,
    ) -> None:
        self.symbol = symbol
        self.frames = {
            Timeframe.parse(tf): ensure_utc_index(normalize_columns(df))
            for tf, df in frames.items()
        }
        self.now = require_utc(now, "now")
        self.specification = specification
        self._broker_server = broker_server
        self._connected = False

    @property
    def broker_server(self) -> str | None:
        """Broker server recorded with the stored data."""
        return self._broker_server

    def set_now(self, now: datetime) -> None:
        """Move the replay clock (may go forward or backward)."""
        self.now = require_utc(now, "now")

    def connect(self) -> None:
        """No external connection: mark connected."""
        self._connected = True

    def disconnect(self) -> None:
        """Mark disconnected."""
        self._connected = False

    def is_alive(self) -> bool:
        """True after ``connect``."""
        return self._connected

    def _require(self) -> None:
        if not self._connected:
            raise MT5ConnectionError("Replay source is not connected; call connect() first")

    def resolve_symbol(self, symbol: str) -> str:
        """Only the stored symbol exists."""
        self._require()
        if symbol != self.symbol:
            raise SymbolNotFoundError(symbol, [self.symbol])
        return symbol

    def verify_clock(self, symbol: str, now: datetime) -> None:
        """Nothing to verify: stored timestamps are already UTC."""

    def symbol_specification(self, symbol: str, now: datetime) -> SymbolSpecification:
        """The stored specification; refuse when none was recorded."""
        self._require()
        if self.specification is None:
            raise SymbolSpecificationError(f"No stored symbol specification for {symbol!r}")
        return self.specification

    def _visible(self, timeframe: Timeframe) -> pd.DataFrame:
        if timeframe not in self.frames:
            return empty_candles()
        return closed_as_of(self.frames[timeframe], timeframe, self.now)

    def fetch_range(
        self, symbol: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> pd.DataFrame:
        """Stored closed bars with open time in ``[start, end)`` visible at ``now``."""
        self.resolve_symbol(symbol)
        df = self._visible(timeframe)
        return df[(df.index >= pd.Timestamp(start)) & (df.index < pd.Timestamp(end))].copy()

    def fetch_latest(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        """The ``count`` most recent stored bars closed at ``now``."""
        self.resolve_symbol(symbol)
        return self._visible(timeframe).tail(count).copy()

    def latest_tick(self, symbol: str) -> RawTick | None:
        """No historical ticks are stored: always None (quote MISSING)."""
        self.resolve_symbol(symbol)
        return None
