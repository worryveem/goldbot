"""Hand scenarios of the Trendline Strategy V2 tests (DEC-STRAT-002).

Bars are built from **centers**: a normal bar has open = m - 0.1, close = m + 0.1 (body
``[m - 0.1, m + 0.1]``) and wicks of 0.5 beyond the body, so body swings follow the centers.
``Bar(open, close, high, low)`` gives a hand bar (wick-only piercing, closes near a level).
16 flat warm-up bars at 100 (equal bodies: no swing) give a usable ATR14 first.

Base scenario (indices from the anchor = first bar):

- H0 104 (bar 17), A 95 (bar 20), B 106 (bar 23, HH), C 98 (bar 26, HL) -> Dow UP at the
  close of bar 27, Protected HL = A (body low 94.9);
- bar 29 closes 107.1 > B body high 106.1 -> bullish line A-C (94.9 at x=20, 97.9 at x=26,
  slope 0.5 / bar), armed at bar 29;
- HH 110 (bar 30, confirmed at 31) -> Protected HL = C (body low 97.9, break level
  ``97.9 * (1 - 0.001) = 97.8021``); bars 31...34 fall to 102.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from gold_forecast.data.mt5_client import BrokerClock
from gold_forecast.data.quality import GapRules
from gold_forecast.market_data.models import (
    CandleSeries,
    MarketQuote,
    PriceSource,
    QuoteStatus,
    SymbolSpecification,
    Timeframe,
)
from gold_forecast.market_data.validation import validate_candles
from gold_forecast.strategy.tl import TlStrategySettings, analyze_tl

SYMBOL = "BTCUSDT"
T0 = pd.Timestamp("2026-01-05 00:00", tz="UTC")
M15 = Timeframe.M15
BAR = M15.duration
SETTINGS = TlStrategySettings()
WARMUP = [100.0] * 16


@dataclass(frozen=True)
class Bar:
    open: float
    close: float
    high: float | None = None
    low: float | None = None

    def row(self) -> tuple[float, float, float, float]:
        top, bottom = max(self.open, self.close), min(self.open, self.close)
        high = top + 0.5 if self.high is None else self.high
        low = bottom - 0.5 if self.low is None else self.low
        return (self.open, high, low, self.close)


def centered(m: float) -> Bar:
    return Bar(m - 0.1, m + 0.1)


BASE = WARMUP + [102, 104, 102, 99, 95, 98, 102, 106, 103, 100, 98, 101, 104, 107, 110, 108, 106]
BASE += [104, 102]  # bars 33 and 34 (last bar of BASE: index 34, center 102)


def bars(items: list) -> list[Bar]:  # noqa: ANN001
    return [x if isinstance(x, Bar) else centered(float(x)) for x in items]


def mirror(items: list[Bar], axis: float = 200.0) -> list[Bar]:
    """Price mirror (UP <-> DOWN): every price p becomes ``axis - p``."""
    out = []
    for b in items:
        top, bottom = max(b.open, b.close), min(b.open, b.close)
        high = top + 0.5 if b.high is None else b.high
        low = bottom - 0.5 if b.low is None else b.low
        out.append(Bar(axis - b.open, axis - b.close, axis - low, axis - high))
    return out


def make_series(items: list, *, as_of: pd.Timestamp | None = None) -> CandleSeries:
    rows = [b.row() for b in bars(items)]
    index = pd.DatetimeIndex([T0 + k * BAR for k in range(len(rows))], name="time").as_unit("ns")
    data = np.array(rows, dtype="float64")
    frame = pd.DataFrame(
        {
            "open": data[:, 0],
            "high": data[:, 1],
            "low": data[:, 2],
            "close": data[:, 3],
            "tick_volume": np.full(len(rows), 100, dtype="int64"),
            "spread": np.zeros(len(rows), dtype="int64"),
            "real_volume": np.zeros(len(rows), dtype="int64"),
        },
        index=index,
    )
    as_of = as_of if as_of is not None else index[-1] + BAR
    quality = validate_candles(
        frame,
        symbol=SYMBOL,
        timeframe=M15,
        clock=BrokerClock("UTC"),
        rules=GapRules.always_open(),
        max_unexpected_gap_hours=0.5,
        as_of=as_of,
    )
    return CandleSeries(SYMBOL, M15, frame, as_of, quality)


def make_spec(tick: float = 0.1) -> SymbolSpecification:
    return SymbolSpecification(
        symbol=SYMBOL,
        broker_server="binance-usdm",
        digits=1,
        point=0.1,
        trade_tick_size=tick,
        price_source=PriceSource.LAST,
        retrieved_at=T0,
        quantity_step=0.001,
        contract_type="PERPETUAL",
    )


def run(items: list, **kwargs):  # noqa: ANN003, ANN201
    series = make_series(items)
    return analyze_tl(
        series,
        make_spec(),
        settings=kwargs.pop("settings", SETTINGS),
        analysis_start_utc=series.frame.index[0],
        atr_parity_status=kwargs.pop("atr_parity_status", "PASSED"),
        **kwargs,
    )


def close_time(i: int) -> pd.Timestamp:
    return T0 + (i + 1) * BAR


def quote(at: pd.Timestamp, bid: float, spread: float = 0.1) -> MarketQuote:
    return MarketQuote(
        symbol=SYMBOL,
        status=QuoteStatus.VALID,
        received_at=at,
        bid=bid,
        ask=bid + spread,
        quote_time=at,
        point=0.1,
    )
