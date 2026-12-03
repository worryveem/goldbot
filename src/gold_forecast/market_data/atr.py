"""Average True Range as specified by SWING-016 (MT5 ``iATR`` compatible, no Wilder RMA).

    TR_i  = max(H_i - L_i, |H_i - C_{i-1}|, |L_i - C_{i-1}|)
    ATR_i = mean(TR_{i-period+1} ... TR_i)            (simple moving average)

``C_{i-1}`` is the close of the previous **real** bar, also across weekends and gaps
(SWING-011, SWING-023: no synthetic bars). The first bar has no previous close, so its
TR is undefined (NaN) - like MT5's ATR.mq5, which leaves TR[0] out - and the first valid
ATR is on bar index ``period`` (the 15th bar for period 14). Before that the value is
NaN: no ATR is invented during warm-up.

Each window is averaged independently (not with a running sum), so a value depends only
on its own ``period + 1`` bars: the same bars always give bit-identical results,
whatever the start of the dataset, and future bars never change past values.

MT5 parity (SWING-017) is NOT established by this module: results carry
``parity_status = "UNVERIFIED"`` until the parity test against exported ``iATR`` values
passes; live alerts stay disabled meanwhile. For Binance OHLC (Q-108) the MT5 comparison is
replaced by ``validate_native_atr``: the same method and period recomputed independently
from the Binance bars; its result is the manifest's ``atr_parity_status``. ATR of a
timeframe is computed only from bars of that timeframe (an ``AtrResult`` records it).
The engine never rounds ATR.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from gold_forecast.market_data.models import CandleSeries, Timeframe

ATR_METHOD = "sma_true_range"
PARITY_UNVERIFIED = "UNVERIFIED"


class AtrCalculationError(ValueError):
    """Input candles cannot give a trustworthy ATR (SWING-020: fail closed)."""


@dataclass(frozen=True)
class AtrResult:
    """ATR series of one ``(symbol, timeframe)``; index = bar open time (UTC)."""

    symbol: str
    timeframe: Timeframe
    period: int
    method: str
    values: pd.Series
    true_range: pd.Series
    parity_status: str = PARITY_UNVERIFIED

    @property
    def n_valid(self) -> int:
        """Number of bars with a defined ATR."""
        return int(self.values.notna().sum())

    @property
    def is_sufficient(self) -> bool:
        """True when at least one ATR value exists (``len(bars) > period``)."""
        return self.n_valid > 0

    @property
    def first_valid_time(self) -> pd.Timestamp | None:
        """Open time of the first bar with a defined ATR (end of warm-up)."""
        return self.values.first_valid_index()

    def latest(self) -> float | None:
        """ATR of the most recent bar, or None when undefined."""
        if not len(self.values) or pd.isna(self.values.iloc[-1]):
            return None
        return float(self.values.iloc[-1])

    def value_at(self, open_time: pd.Timestamp) -> float | None:
        """ATR of the bar opening at ``open_time`` (None if undefined or absent)."""
        value = self.values.get(open_time)
        return None if value is None or pd.isna(value) else float(value)


def is_usable_atr(value: float | None) -> bool:
    """ATR usable for thresholds: finite and strictly positive (SWING-020: 0 pauses)."""
    return value is not None and bool(np.isfinite(value)) and value > 0


def _check_input(frame: pd.DataFrame) -> None:
    missing = [c for c in ("open", "high", "low", "close") if c not in frame.columns]
    if missing:
        raise AtrCalculationError(f"Missing price columns: {missing}")
    idx = frame.index
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None:
        raise AtrCalculationError("Candles must have a timezone-aware (UTC) DatetimeIndex")
    if not (idx.is_monotonic_increasing and idx.is_unique):
        raise AtrCalculationError("Open times must be strictly increasing (no duplicates)")
    prices = frame[["open", "high", "low", "close"]].to_numpy(dtype="float64")
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise AtrCalculationError("Prices must be finite and > 0")
    o, h, lo, c = prices.T
    if (h < np.maximum(o, c)).any() or (lo > np.minimum(o, c)).any() or (h < lo).any():
        raise AtrCalculationError("Invalid OHLC (high/low inconsistent with open/close)")


def true_range(frame: pd.DataFrame) -> pd.Series:
    """True Range per bar (SWING-016); NaN for the first bar (no previous close)."""
    _check_input(frame)
    high = frame["high"].to_numpy(dtype="float64")
    low = frame["low"].to_numpy(dtype="float64")
    prev_close = frame["close"].shift(1).to_numpy(dtype="float64")
    tr = np.maximum.reduce([high - low, np.abs(high - prev_close), np.abs(low - prev_close)])
    if len(tr):
        tr[0] = np.nan
    return pd.Series(tr, index=frame.index, name="true_range")


def calculate_atr(
    candles: CandleSeries | pd.DataFrame,
    period: int = 14,
    *,
    method: str = ATR_METHOD,
    symbol: str | None = None,
    timeframe: Timeframe | str | None = None,
) -> AtrResult:
    """ATR(period) by SMA of True Range. Implements SWING-016 (data side of SWING-002).

    ``candles`` is preferably a ``CandleSeries`` (closed, validated bars of one
    timeframe). A plain frame needs ``symbol`` and ``timeframe``. With fewer than
    ``period + 1`` bars every value is NaN (``is_sufficient`` is False).
    """
    if method != ATR_METHOD:
        raise ValueError(
            f"ATR method {method!r} is not allowed: SWING-016 requires {ATR_METHOD!r} "
            "(SMA of True Range, MT5-compatible); Wilder RMA is not used"
        )
    if not isinstance(period, int) or isinstance(period, bool) or period < 1:
        raise ValueError(f"ATR period must be a positive integer, got {period!r}")
    if isinstance(candles, CandleSeries):
        frame, sym, tf = candles.frame, candles.symbol, candles.timeframe
        if timeframe is not None and Timeframe.parse(timeframe) is not tf:
            raise ValueError(f"ATR requested for {timeframe} but the candles are {tf.value}")
    else:
        if symbol is None or timeframe is None:
            raise ValueError("symbol and timeframe are required when passing a DataFrame")
        frame, sym, tf = candles, symbol, Timeframe.parse(timeframe)

    tr = true_range(frame)
    atr = np.full(len(tr), np.nan)
    if len(tr) > period:
        windows = np.lib.stride_tricks.sliding_window_view(tr.to_numpy()[1:], period)
        atr[period:] = windows.mean(axis=1)
    values = pd.Series(atr, index=frame.index, name=f"atr_{period}")
    return AtrResult(sym, tf, period, method, values, tr)


def validate_native_atr(
    candles: CandleSeries | pd.DataFrame,
    period: int = 14,
    *,
    symbol: str | None = None,
    timeframe: Timeframe | str | None = None,
    rel_tol: float = 1e-9,
) -> str:
    """Binance-native ATR validation (Q-108; replaces the MT5 ``iATR`` gate of SWING-017).

    Recomputes ATR(period) = SMA of True Range with an independent scalar loop over the
    same OHLC and compares it with ``calculate_atr``: the first ``period`` bars must be
    undefined, every later value finite, >= 0 and equal within ``rel_tol``. Returns
    ``"PASSED"`` or ``"FAILED"`` (also for unusable or too few bars) - never MT5-based.
    """
    try:
        result = calculate_atr(candles, period, symbol=symbol, timeframe=timeframe)
    except (AtrCalculationError, ValueError):
        return "FAILED"
    frame = candles.frame if isinstance(candles, CandleSeries) else candles
    highs = [float(v) for v in frame["high"]]
    lows = [float(v) for v in frame["low"]]
    closes = [float(v) for v in frame["close"]]
    n = len(closes)
    if n <= period:
        return "FAILED"
    ranges = [
        max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        for i in range(1, n)
    ]
    got = result.values.to_numpy(dtype="float64")
    if not np.isnan(got[:period]).all():
        return "FAILED"
    for i in range(period, n):
        expected = sum(ranges[i - period : i]) / period
        value = float(got[i])
        if not (np.isfinite(value) and value >= 0):
            return "FAILED"
        if abs(value - expected) > rel_tol * max(abs(expected), 1e-12):
            return "FAILED"
    return "PASSED"
