"""Technical indicators: trend (SMA, EMA), momentum (RSI, MACD, ROC), volatility (TR, ATR).

Conventions (all causal: the value at bar T uses bars <= T only):

- Periods count **bars** (observed candles), as in trading platforms; a 14-bar window
  spans more than 14 hours when it contains a break or a weekend.
- **SMA(n)**: mean of the last n closes; NaN for the first n - 1 bars.
- **EMA(n)**: alpha = 2 / (n + 1); seeded with the SMA of the first n values (at bar
  n - 1), then ``EMA_t = alpha * x_t + (1 - alpha) * EMA_(t-1)``. NaN before the seed.
  Seeding with an SMA (TA-Lib convention) means EMA values do not depend on future data
  and only depend on where the history starts during the first few multiples of n.
- **Wilder smoothing(n)**: same recursion with alpha = 1 / n, seeded with an SMA.
- **RSI(n)** (Wilder): gains/losses of close-to-close changes, Wilder-smoothed;
  ``RSI = 100 - 100 / (1 + avg_gain / avg_loss)``. avg_loss = 0 -> 100 (only gains);
  avg_gain = avg_loss = 0 -> 50 (no movement at all). First value at bar n.
- **MACD**: EMA(fast) - EMA(slow); signal = EMA(signal) of the MACD line;
  histogram = MACD - signal. ``*_norm`` versions divide by close (scale-free).
- **ROC(n)**: close_T / close_(T-n bars) - 1. n bars may span a gap; the real distance
  is available as ``elapsed_hours_lag_n`` (lag features).
- **True Range (gap-aware)**: ``max(high - low, |high - prev_close|, |low - prev_close|)``
  only when the previous candle opened exactly one bar earlier. Otherwise (first bar,
  after a weekend, break or missing candle) TR = high - low: the jump across a market
  closure is not volatility within one hour (it is described by ``bar_return`` and the
  gap flags instead).
- **ATR(n)**: Wilder smoothing of the gap-aware TR; ``atr_<n>_pct = ATR / close``.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from gold_forecast.features.base import BlockBuilder, FeatureBlock

ONE_HOUR = pd.Timedelta(hours=1)


# ---------------------------------------------------------------------------
# Primitive indicators (pure functions on Series)
# ---------------------------------------------------------------------------


def sma(values: pd.Series, period: int) -> pd.Series:
    """Simple moving average over the last ``period`` values (right-aligned)."""
    _check_period(period)
    return values.astype("float64").rolling(period, min_periods=period).mean()


def _seeded_recursion(values: pd.Series, period: int, alpha: float) -> pd.Series:
    """``y_t = alpha * x_t + (1 - alpha) * y_(t-1)`` seeded with the SMA of the first
    ``period`` valid values. Leading NaN are allowed (e.g. MACD line); interior NaN are not.
    """
    _check_period(period)
    s = values.astype("float64")
    out = pd.Series(np.nan, index=s.index, dtype="float64")
    valid_mask = s.notna().to_numpy()
    if not valid_mask.any():
        return out
    start = int(np.argmax(valid_mask))
    tail = s.iloc[start:]
    if tail.isna().any():
        raise ValueError("Recursive smoothing does not support NaN after the first value")
    if len(tail) < period:
        return out
    seeded = tail.iloc[period - 1 :].copy()
    seeded.iloc[0] = tail.iloc[:period].mean()
    out.iloc[start + period - 1 :] = seeded.ewm(alpha=alpha, adjust=False).mean().to_numpy()
    return out


def ema(values: pd.Series, period: int) -> pd.Series:
    """Exponential moving average, alpha = 2 / (period + 1), SMA seed."""
    return _seeded_recursion(values, period, 2.0 / (period + 1))


def wilder_smooth(values: pd.Series, period: int) -> pd.Series:
    """Wilder's smoothing (RMA), alpha = 1 / period, SMA seed."""
    return _seeded_recursion(values, period, 1.0 / period)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI in [0, 100]; NaN for the first ``period`` bars."""
    delta = close.astype("float64").diff()
    avg_gain = wilder_smooth(delta.clip(lower=0), period)
    avg_loss = wilder_smooth((-delta).clip(lower=0), period)
    rs = avg_gain / avg_loss.where(avg_loss > 0)
    out = 100.0 - 100.0 / (1.0 + rs)
    out = out.mask((avg_loss == 0) & (avg_gain > 0), 100.0)
    out = out.mask((avg_loss == 0) & (avg_gain == 0), 50.0)
    return out


def macd(
    close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Return ``(macd_line, signal_line, histogram)``."""
    if fast >= slow:
        raise ValueError("MACD fast period must be smaller than the slow period")
    line = ema(close, fast) - ema(close, slow)
    signal_line = ema(line, signal)
    return line, signal_line, line - signal_line


def roc(close: pd.Series, period: int) -> pd.Series:
    """Rate of change over ``period`` bars: close_T / close_(T-period) - 1."""
    _check_period(period)
    c = close.astype("float64")
    return c / c.shift(period) - 1.0


def true_range(df: pd.DataFrame, bar: pd.Timedelta = ONE_HOUR) -> pd.Series:
    """Gap-aware True Range (see module docstring)."""
    h, lo, c = (df[col].astype("float64") for col in ("high", "low", "close"))
    prev_close = c.shift(1)
    consecutive = (df.index.to_series().diff() == bar).to_numpy()
    full = pd.concat([h - lo, (h - prev_close).abs(), (lo - prev_close).abs()], axis=1).max(axis=1)
    return full.where(consecutive, h - lo)


def atr(df: pd.DataFrame, period: int = 14, bar: pd.Timedelta = ONE_HOUR) -> pd.Series:
    """Wilder's Average True Range of the gap-aware TR; NaN for the first period - 1 bars."""
    return wilder_smooth(true_range(df, bar), period)


def _check_period(period: int) -> None:
    if int(period) != period or period < 1:
        raise ValueError(f"period must be a positive integer, got {period}")


# ---------------------------------------------------------------------------
# Feature blocks
# ---------------------------------------------------------------------------


def trend_features(
    df: pd.DataFrame,
    sma_periods: Sequence[int] = (20, 50),
    ema_periods: Sequence[int] = (20, 50, 200),
) -> FeatureBlock:
    """SMA/EMA levels and relative distances of close to them."""
    close = df["close"].astype("float64")
    b = BlockBuilder(df.index, "trend")
    smas = {n: sma(close, n) for n in sma_periods}
    emas = {n: ema(close, n) for n in ema_periods}
    for n, values in smas.items():
        b.add(f"sma_{n}", values, "price_level", f"SMA({n}) of close", warmup_bars=n - 1)
    for n, values in emas.items():
        b.add(f"ema_{n}", values, "price_level", f"EMA({n}) of close", warmup_bars=n - 1)
    for n, values in smas.items():
        b.add(
            f"close_sma{n}_distance",
            (close - values) / values,
            "relative",
            f"(close - SMA{n}) / SMA{n}",
            warmup_bars=n - 1,
        )
    for n, values in emas.items():
        b.add(
            f"close_ema{n}_distance",
            (close - values) / values,
            "relative",
            f"(close - EMA{n}) / EMA{n}",
            warmup_bars=n - 1,
        )
    if len(ema_periods) >= 2:
        fast, slow = ema_periods[0], ema_periods[1]
        b.add(
            f"ema{fast}_ema{slow}_distance",
            (emas[fast] - emas[slow]) / emas[slow],
            "relative",
            f"(EMA{fast} - EMA{slow}) / EMA{slow}",
            warmup_bars=slow - 1,
        )
    return b.build()


def momentum_features(
    df: pd.DataFrame,
    rsi_period: int = 14,
    macd_fast: int = 12,
    macd_slow: int = 26,
    macd_signal: int = 9,
    roc_periods: Sequence[int] = (1, 4, 12, 24),
) -> FeatureBlock:
    """RSI, MACD (absolute and normalised by close) and ROC."""
    close = df["close"].astype("float64")
    b = BlockBuilder(df.index, "momentum")
    b.add(
        f"rsi_{rsi_period}",
        rsi(close, rsi_period),
        "relative",
        f"Wilder RSI({rsi_period}), 0-100",
        warmup_bars=rsi_period,
    )
    line, signal, hist = macd(close, macd_fast, macd_slow, macd_signal)
    w_line, w_signal = macd_slow - 1, macd_slow + macd_signal - 2
    spec = f"({macd_fast},{macd_slow},{macd_signal})"
    b.add("macd_line", line, "price_level", f"MACD{spec} line (USD)", warmup_bars=w_line)
    b.add("macd_signal", signal, "price_level", f"MACD{spec} signal (USD)", warmup_bars=w_signal)
    b.add("macd_hist", hist, "price_level", f"MACD{spec} histogram (USD)", warmup_bars=w_signal)
    b.add("macd_line_norm", line / close, "relative", "MACD line / close", warmup_bars=w_line)
    b.add(
        "macd_signal_norm", signal / close, "relative", "MACD signal / close", warmup_bars=w_signal
    )
    b.add(
        "macd_hist_norm", hist / close, "relative", "MACD histogram / close", warmup_bars=w_signal
    )
    for n in roc_periods:
        b.add(
            f"roc_{n}",
            roc(close, n),
            "relative",
            f"close / close {n} bars earlier - 1",
            warmup_bars=n,
        )
    return b.build()


def volatility_features(
    df: pd.DataFrame, atr_period: int = 14, bar: pd.Timedelta = ONE_HOUR
) -> FeatureBlock:
    """Gap-aware True Range, ATR and ATR / close."""
    close = df["close"].astype("float64")
    tr = true_range(df, bar)
    atr_values = wilder_smooth(tr, atr_period)
    b = BlockBuilder(df.index, "volatility")
    b.add(
        "true_range",
        tr,
        "price_level",
        "max(H-L, |H-prev C|, |L-prev C|); H-L when the previous candle is not 1 bar earlier",
    )
    b.add(
        f"atr_{atr_period}",
        atr_values,
        "price_level",
        f"Wilder ATR({atr_period}) of the gap-aware TR (USD)",
        warmup_bars=atr_period - 1,
    )
    b.add(
        f"atr_{atr_period}_pct",
        atr_values / close,
        "relative",
        f"ATR({atr_period}) / close",
        warmup_bars=atr_period - 1,
    )
    return b.build()
