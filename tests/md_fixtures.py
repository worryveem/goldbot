"""Hand-built fixtures for the Market Data Engine tests (TEST DATA ONLY).

Broker model used throughout (same as the real MetaQuotes-Demo configuration in
``configs/base.yaml``): server clock ``Europe/Athens`` (UTC+2 in winter, UTC+3 in
summer); schedule since 2026-03-30: daily break 16:00-18:00 New York (= server 23:00 and
00:00 hours), week closes Friday 16:00 New York (server 23:00), reopens Sunday 18:00 New
York (server Monday 01:00). So a trading weekday has H1 bars at server hours 01..22 and
H4 bars at server 00/04/08/12/16/20. The schedule is written by hand here, not derived
from the code under test.

Reference week: Monday 2026-01-12 (winter: server = UTC+2, New York = UTC-5).
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from fakes import make_rates
from gold_forecast.data.mt5_client import BrokerClock, rates_to_frame
from gold_forecast.data.quality import GapRules
from gold_forecast.market_data.models import Timeframe
from gold_forecast.market_data.settings import MarketDataSettings

CLOCK = BrokerClock("Europe/Athens")
RULES = GapRules(
    market_timezone="America/New_York",
    daily_break_hours=(16, 17),
    weekly_close_hour=16,
    weekly_open_hour=18,
)
MONDAY = "2026-01-12"


def h1_server_times(monday: str = MONDAY, days: int = 5) -> pd.DatetimeIndex:
    """Naive server times of the H1 bars of a trading week (hours 01..22 each weekday)."""
    start = pd.Timestamp(monday)
    return pd.DatetimeIndex(
        [start + pd.Timedelta(days=d, hours=h) for d in range(days) for h in range(1, 23)]
    )


def h4_server_times(monday: str = MONDAY, days: int = 5) -> pd.DatetimeIndex:
    """Naive server times of the H4 bars of a trading week (00/04/.../20 each weekday)."""
    start = pd.Timestamp(monday)
    return pd.DatetimeIndex(
        [start + pd.Timedelta(days=d, hours=h) for d in range(days) for h in range(0, 24, 4)]
    )


def candles_from_server(server_times: Sequence[str] | pd.DatetimeIndex) -> pd.DataFrame:
    """Canonical UTC candles for naive server times (via the MT5 conversion path)."""
    return rates_to_frame(make_rates(pd.DatetimeIndex(server_times)), CLOCK)


def utc(ts: str) -> pd.Timestamp:
    """UTC timestamp shortcut."""
    return pd.Timestamp(ts, tz="UTC")


def ohlc_frame(rows: Sequence[tuple[str, float, float, float, float]]) -> pd.DataFrame:
    """Canonical candles from ``(utc_open_time, open, high, low, close)`` rows."""
    index = pd.DatetimeIndex([utc(r[0]) for r in rows], name="time").as_unit("ns")
    data = np.array([r[1:] for r in rows], dtype="float64")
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


def make_settings(**overrides) -> MarketDataSettings:
    """Settings for tests: Athens clock, hand schedule, 5 s quote age, no real sleeps."""
    kwargs = dict(
        symbol="XAUUSD",
        timeframes=(Timeframe.H1, Timeframe.H4),
        latest_bars={Timeframe.H1: 10, Timeframe.H4: 5},
        broker_timezone="Europe/Athens",
        broker_time_offset_hours=0,
        gap_rules=RULES,
        max_unexpected_gap_hours=3.0,
        max_attempts=3,
        retry_delay_seconds=0.0,
        verify_broker_clock=False,
        quote_max_age_seconds=5.0,
    )
    kwargs.update(overrides)
    return MarketDataSettings(**kwargs)


def mt5_market_config() -> dict:
    """Repository market config switched to the legacy MT5 source (research stage, Q-108)."""
    from gold_forecast.config import load_market_data_config

    md = dict(load_market_data_config())
    for key in ("binance", "sessions"):
        md.pop(key, None)
    connection = dict(md.get("connection") or {})
    connection["verify_broker_clock"] = connection.pop("verify_clock", True)
    return {**md, "source": "mt5", "symbol": None, "connection": connection}
