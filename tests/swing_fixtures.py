"""Hand-built fixtures for the Swing Engine tests (TEST DATA ONLY).

Bar times follow the broker model of ``md_fixtures`` (server clock Europe/Athens,
schedule since 2026-03-30: H1 bars at server hours 01..22 each weekday, H4 bars at server
00/04/.../20). Prices are either written by hand (state-machine cases, expected results
computed by hand in the tests) or come from a closed-form deterministic formula used only
for properties that do not need hand values (batch = replay, no look-ahead, alternation).
Nothing is random and nothing imitates real market data.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from gold_forecast.market_data.models import (
    CandleSeries,
    PriceSource,
    SymbolSpecification,
    Timeframe,
)
from gold_forecast.market_data.validation import validate_candles
from gold_forecast.strategy.swing import (
    GapPolicy,
    InputMode,
    SwingSettings,
    detect_swings,
    provision_swing_manifest,
)
from md_fixtures import CLOCK, MONDAY, RULES

SYMBOL = "XAUUSD"
SERVER = "Test-Server"
GAP_POLICY = GapPolicy(RULES, 3.0)
CREATED = pd.Timestamp("2026-11-17 00:00", tz="UTC")


def server_hours(monday: str, hours: Sequence[int], days: int = 5) -> pd.DatetimeIndex:
    """Naive server times: ``hours`` of each of ``days`` weekdays from ``monday``."""
    start = pd.Timestamp(monday)
    return pd.DatetimeIndex(
        [start + pd.Timedelta(days=d, hours=h) for d in range(days) for h in hours]
    )


def h1_weeks(weeks: int, monday: str = MONDAY) -> pd.DatetimeIndex:
    """UTC open times of ``weeks`` consecutive trading weeks of H1 bars (server 01..22)."""
    start = pd.Timestamp(monday)
    server = server_hours(str(start.date()), range(1, 23))
    for w in range(1, weeks):
        server = server.append(
            server_hours(str((start + pd.Timedelta(weeks=w)).date()), range(1, 23))
        )
    return CLOCK.server_to_utc(server)


def h4_weeks(weeks: int, monday: str = MONDAY) -> pd.DatetimeIndex:
    """UTC open times of ``weeks`` trading weeks of H4 bars (server 00/04/.../20)."""
    start = pd.Timestamp(monday)
    server = server_hours(str(start.date()), range(0, 24, 4))
    for w in range(1, weeks):
        server = server.append(
            server_hours(str((start + pd.Timedelta(weeks=w)).date()), range(0, 24, 4))
        )
    return CLOCK.server_to_utc(server)


def frame_from_rows(
    times: Sequence[pd.Timestamp] | pd.DatetimeIndex,
    rows: Sequence[tuple[float, float, float, float]],
) -> pd.DataFrame:
    """Canonical candle frame from UTC open times and ``(open, high, low, close)`` rows."""
    if len(times) != len(rows):
        raise ValueError(f"{len(times)} times for {len(rows)} rows")
    index = pd.DatetimeIndex(times, name="time").as_unit("ns")
    if index.tz is None:
        index = index.tz_localize("UTC")
    data = np.array(rows, dtype="float64").reshape(len(rows), 4)
    return pd.DataFrame(
        {
            "open": data[:, 0],
            "high": data[:, 1],
            "low": data[:, 2],
            "close": data[:, 3],
            "tick_volume": np.full(len(rows), 100, dtype="int64"),
            "spread": np.full(len(rows), 12, dtype="int64"),
            "real_volume": np.zeros(len(rows), dtype="int64"),
        },
        index=index,
    )


def formula_rows(n: int, *, amplitude: float = 15.0, base: float = 2000.0) -> list[tuple]:
    """Deterministic closed-form waves (two sines + drift); valid OHLC by construction."""
    i = np.arange(n)
    close = base + amplitude * np.sin(i / 6.0) + 0.5 * amplitude * np.sin(i / 17.0) + 0.05 * i
    open_ = np.concatenate([[base], close[:-1]])
    high = np.maximum(open_, close) + 0.6 + (i % 4) * 0.2
    low = np.minimum(open_, close) - 0.5 - (i % 3) * 0.25
    return [
        (float(o), float(h), float(lo), float(c))
        for o, h, lo, c in zip(open_, high, low, close, strict=True)
    ]


def make_series(
    frame: pd.DataFrame,
    timeframe: str = "H1",
    *,
    as_of: pd.Timestamp | None = None,
    symbol: str = SYMBOL,
) -> CandleSeries:
    """Validate ``frame`` with the hand broker schedule and wrap it in a ``CandleSeries``."""
    tf = Timeframe.parse(timeframe)
    as_of = as_of if as_of is not None else frame.index[-1] + tf.duration
    quality = validate_candles(
        frame,
        symbol=symbol,
        timeframe=tf,
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3.0,
        as_of=as_of,
    )
    return CandleSeries(symbol, tf, frame, as_of, quality)


def make_spec(
    tick_size: float = 0.01, symbol: str = SYMBOL, digits: int = 2
) -> SymbolSpecification:
    """Symbol specification with an explicit tick size (never assumed by the engine)."""
    return SymbolSpecification(
        symbol=symbol,
        broker_server=SERVER,
        digits=digits,
        point=0.01,
        trade_tick_size=tick_size,
        price_source=PriceSource.BID,
        retrieved_at=CREATED,
    )


def provision(series: CandleSeries, *, warmup: int, anchor: pd.Timestamp | None = None, spec=None):  # noqa: ANN001, ANN201
    """Settings + manifest anchored at ``anchor`` (default: first bar of ``series``)."""
    settings = SwingSettings(warmup_bars=warmup)
    manifest = provision_swing_manifest(
        series,
        analysis_start_utc=anchor if anchor is not None else series.frame.index[0],
        settings=settings,
        spec=spec or make_spec(),
        broker_timezone="Europe/Athens",
        broker_time_offset_hours=0,
        created_at=CREATED,
    )
    return settings, manifest


def run(series: CandleSeries, settings: SwingSettings, manifest, spec=None, **kwargs):  # noqa: ANN001, ANN003, ANN201
    """Batch run with the hand gap policy; ``mode`` defaults to HISTORICAL in tests only."""
    kwargs.setdefault("mode", InputMode.HISTORICAL)
    return detect_swings(
        series,
        manifest=manifest,
        settings=settings,
        spec=spec or make_spec(),
        gap_policy=GAP_POLICY,
        **kwargs,
    )
