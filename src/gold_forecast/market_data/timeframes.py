"""Closed-candle policy, broker bar grid and H1/H4 synchronisation (pure functions).

Closed-candle rule (ENG-21, ENG-22, DEC-PACK §5): a bar opening at ``t`` is closed at
``as_of`` iff ``t + bar_length <= as_of``. The last row of an MT5 response is *not*
assumed to be closed: ``copy_rates_from_pos(..., 0, n)`` returns the forming bar.

Bar grid: MT5 bars are aligned on the broker **server** clock. H4 bars open at
00/04/08/12/16/20 server time, i.e. on a UTC grid shifted by the broker's UTC offset
(22:00Z/02:00Z... in winter for a UTC+2 server). An H4 bar is therefore closed only at
its own server-grid boundary; a new H1 bar alone never proves that an H4 bar closed.

Synchronisation (ENTRY-006, ENTRY-008): at an evaluation time ``T`` (normally the close
of an H1 bar) only H4 bars with ``close_time <= T`` are visible. Live processing and
historical replay call the same functions with the same ``T`` and therefore see the
same data.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from gold_forecast.data.mt5_client import BrokerClock, BrokerTimezoneError
from gold_forecast.market_data.models import CandleSeries, Timeframe, require_utc


def closed_mask(index: pd.DatetimeIndex, timeframe: Timeframe, as_of: datetime) -> np.ndarray:
    """True for bars closed at ``as_of`` (``open_time + bar <= as_of``). Implements ENG-22."""
    as_of_ts = require_utc(as_of, "as_of")
    return np.asarray((pd.DatetimeIndex(index) + timeframe.duration) <= as_of_ts)


def split_closed(
    frame: pd.DataFrame, timeframe: Timeframe, as_of: datetime
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split candles into ``(closed, not_closed)`` at ``as_of``.

    ``not_closed`` holds the forming bar and any bar that opens after ``as_of`` (a sign
    of a wrong clock); neither may reach the analysis engines (ENG-22).
    """
    mask = closed_mask(frame.index, timeframe, as_of)
    return frame[mask], frame[~mask]


def closed_as_of(frame: pd.DataFrame, timeframe: Timeframe, as_of: datetime) -> pd.DataFrame:
    """Rows of ``frame`` that are closed at ``as_of`` (no look-ahead, ENG-31)."""
    return split_closed(frame, timeframe, as_of)[0]


def current_bar_open(now: datetime, timeframe: Timeframe, clock: BrokerClock) -> pd.Timestamp:
    """UTC open time of the bar that contains ``now`` on the broker server-time grid.

    Inside a DST transition of the broker zone (always a weekend for XAUUSD, when no bar
    forms) the server wall-clock is ambiguous; ``now`` itself is returned then.
    """
    now_ts = require_utc(now, "now")
    server = clock.utc_index_to_server(pd.DatetimeIndex([now_ts])).floor(timeframe.duration)
    try:
        return clock.server_to_utc(server)[0]
    except BrokerTimezoneError:
        return now_ts


def latest_close_boundary(now: datetime, timeframe: Timeframe, clock: BrokerClock) -> pd.Timestamp:
    """Latest bar-grid boundary ``<= now``: bars opening before it should be closed."""
    return current_bar_open(now, timeframe, clock)


def truncate_series(series: CandleSeries, as_of: datetime) -> CandleSeries:
    """The part of ``series`` visible at ``as_of`` (closed bars only).

    ``as_of`` must not be later than the series' own ``as_of``: data after that instant
    was never observed. The quality result is carried over with updated row counts; its
    findings describe the source window.
    """
    as_of_ts = require_utc(as_of, "as_of")
    if as_of_ts > series.as_of:
        raise ValueError(
            f"Cannot view {series.symbol} {series.timeframe.value} at {as_of_ts}: the series "
            f"was only observed up to {series.as_of}"
        )
    frame = closed_as_of(series.frame, series.timeframe, as_of_ts)
    quality = dataclasses.replace(
        series.quality,
        n_rows=len(frame),
        first_open_time=frame.index[0] if len(frame) else None,
        last_open_time=frame.index[-1] if len(frame) else None,
        as_of=as_of_ts,
    )
    return CandleSeries(series.symbol, series.timeframe, frame.copy(), as_of_ts, quality)


@dataclass(frozen=True)
class MultiTimeframeView:
    """H1 execution data and H4 direction-filter data visible at one instant ``as_of``."""

    as_of: pd.Timestamp
    h1: CandleSeries
    h4: CandleSeries

    @property
    def latest_h1(self) -> pd.Timestamp | None:
        """Open time of the latest closed H1 bar."""
        return self.h1.frame.index[-1] if len(self.h1) else None

    @property
    def latest_h4(self) -> pd.Timestamp | None:
        """Open time of the latest closed H4 bar."""
        return self.h4.frame.index[-1] if len(self.h4) else None


def synchronize(h1: CandleSeries, h4: CandleSeries, as_of: datetime) -> MultiTimeframeView:
    """Build the H1/H4 view at ``as_of``: only bars closed at ``as_of`` on each timeframe.

    Implements the data side of ENTRY-006 / ENTRY-008 ("Higher-timeframe Dow uses only
    completed H4 bars"). Both series must belong to the same symbol.
    """
    if h1.timeframe is not Timeframe.H1 or h4.timeframe is not Timeframe.H4:
        raise ValueError("synchronize() expects an H1 series and an H4 series")
    if h1.symbol != h4.symbol:
        raise ValueError(f"Symbol mismatch: H1 {h1.symbol!r} vs H4 {h4.symbol!r}")
    as_of_ts = require_utc(as_of, "as_of")
    return MultiTimeframeView(
        as_of_ts, truncate_series(h1, as_of_ts), truncate_series(h4, as_of_ts)
    )


def latest_closed_h4_for_h1(h1_index: pd.DatetimeIndex, h4_index: pd.DatetimeIndex) -> pd.Series:
    """For each H1 bar, the open time of the latest H4 bar closed when that H1 bar closes.

    Vectorised form of ``synchronize`` for replays: H1 bar ``t`` is evaluated at
    ``t + 1h``; the matching H4 bar is the last one with ``open + 4h <= t + 1h``. NaT when
    no H4 bar is closed yet. Both indexes must be sorted and unique.
    """
    h1_close = pd.DatetimeIndex(h1_index) + Timeframe.H1.duration
    h4_close = pd.DatetimeIndex(h4_index) + Timeframe.H4.duration
    if not (h4_close.is_monotonic_increasing and h4_close.is_unique):
        raise ValueError("H4 index must be sorted and unique")
    if not len(h4_close):
        empty = pd.DatetimeIndex([pd.NaT] * len(h1_close), tz="UTC").as_unit("ns")
        return pd.Series(empty, index=pd.DatetimeIndex(h1_index), name="h4_open_time")
    pos = h4_close.searchsorted(h1_close, side="right") - 1
    values = pd.DatetimeIndex(h4_index).take(np.clip(pos, 0, None))
    result = pd.Series(values, index=pd.DatetimeIndex(h1_index), name="h4_open_time")
    result[pos < 0] = pd.NaT
    return result
