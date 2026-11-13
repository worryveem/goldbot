"""Pure statistical helpers for H1 candle series.

Every function is side-effect free (inputs are never modified) and gap-aware:

- A *1h return* exists only for two candles whose open times are exactly one bar apart.
  The change across a weekend, a daily break or missing history is a *gap return*, kept
  in a separate column and never mixed with 1h returns.
- Rolling windows run over valid 1h returns (observations), not over clock time, and
  report how much clock time each window spans so that windows crossing a market closure
  can be identified.
- Autocorrelation is computed by **clock lag**: a pair (r_t, r_{t-k}) is used only when
  both returns exist exactly k hours apart.

Volatility is reported per hour (std of 1h returns); it is never annualised here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd

ONE_HOUR = pd.Timedelta(hours=1)
# 0.6745 = Phi^-1(0.75): makes the MAD a consistent estimator of sigma for normal data.
MAD_SCALE = 0.6744897501960817
DEFAULT_QUANTILES: tuple[float, ...] = (0.001, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 0.999)


# ---------------------------------------------------------------------------
# Returns
# ---------------------------------------------------------------------------


def hourly_returns(
    df: pd.DataFrame, bar: pd.Timedelta = ONE_HOUR, price_column: str = "close"
) -> pd.DataFrame:
    """Return gap-aware simple returns, indexed like ``df``.

    Columns:
        ``return``      ``close_t / close_{t-1} - 1`` when the previous candle opened
                        exactly ``bar`` earlier, else NaN.
        ``gap_return``  the same ratio when the previous candle is *more* than ``bar``
                        earlier (weekend, break, missing data), else NaN.
        ``gap_hours``   hours since the previous candle (NaN for the first row).

    ``df`` must have a sorted, unique ``DatetimeIndex``.
    """
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        raise ValueError("hourly_returns needs a sorted, unique DatetimeIndex")
    price = df[price_column].astype("float64")
    ratio = price / price.shift(1) - 1.0
    delta = df.index.to_series().diff()
    consecutive = (delta == bar).to_numpy()
    after_gap = (delta > bar).to_numpy()
    return pd.DataFrame(
        {
            "return": ratio.where(consecutive),
            "gap_return": ratio.where(after_gap),
            "gap_hours": (delta / ONE_HOUR).to_numpy(),
        },
        index=df.index,
    )


# ---------------------------------------------------------------------------
# Descriptive statistics
# ---------------------------------------------------------------------------


def describe_series(
    values: pd.Series, quantiles: Sequence[float] = DEFAULT_QUANTILES
) -> dict[str, Any]:
    """Descriptive statistics of a numeric series (NaN ignored).

    ``skewness`` and ``excess_kurtosis`` are bias-corrected sample estimates
    (``excess_kurtosis`` = 0 for a normal distribution).
    """
    from scipy import stats

    s = pd.Series(values, dtype="float64").dropna()
    n = len(s)
    out: dict[str, Any] = {"count": int(n)}
    if n == 0:
        return out
    out.update(
        mean=float(s.mean()),
        median=float(s.median()),
        std=float(s.std(ddof=1)) if n > 1 else float("nan"),
        min=float(s.min()),
        max=float(s.max()),
        quantiles={f"{q:g}": float(s.quantile(q)) for q in quantiles},
        skewness=float(stats.skew(s, bias=False)) if n > 2 else float("nan"),
        excess_kurtosis=float(stats.kurtosis(s, fisher=True, bias=False))
        if n > 3
        else float("nan"),
    )
    return out


def sign_frequencies(values: pd.Series) -> dict[str, float]:
    """Share of positive, negative and exactly-zero values (NaN ignored)."""
    s = pd.Series(values, dtype="float64").dropna()
    if s.empty:
        return {"positive": float("nan"), "negative": float("nan"), "zero": float("nan")}
    return {
        "positive": float((s > 0).mean()),
        "negative": float((s < 0).mean()),
        "zero": float((s == 0).mean()),
    }


def normality_test(values: pd.Series) -> dict[str, float]:
    """Jarque-Bera test (H0: skewness 0 and excess kurtosis 0, i.e. normal-like)."""
    from scipy import stats

    s = pd.Series(values, dtype="float64").dropna()
    if len(s) < 8:
        return {"statistic": float("nan"), "p_value": float("nan")}
    result = stats.jarque_bera(s)
    return {"statistic": float(result.statistic), "p_value": float(result.pvalue)}


# ---------------------------------------------------------------------------
# Robust scores (outlier screening)
# ---------------------------------------------------------------------------


def iqr_bounds(values: pd.Series, k: float = 1.5) -> tuple[float, float]:
    """Tukey fences ``(Q1 - k*IQR, Q3 + k*IQR)`` of a series (NaN ignored)."""
    s = pd.Series(values, dtype="float64").dropna()
    q1, q3 = float(s.quantile(0.25)), float(s.quantile(0.75))
    iqr = q3 - q1
    return q1 - k * iqr, q3 + k * iqr


def median_absolute_deviation(values: np.ndarray) -> float:
    """Raw (unscaled) median absolute deviation of an array, NaN ignored."""
    arr = np.asarray(values, dtype="float64")
    arr = arr[~np.isnan(arr)]
    if arr.size == 0:
        return float("nan")
    return float(np.median(np.abs(arr - np.median(arr))))


def robust_zscore(values: pd.Series) -> pd.Series:
    """``0.6745 * (x - median) / MAD`` over the whole series; NaN when MAD is 0."""
    s = pd.Series(values, dtype="float64")
    median = s.median()
    mad = median_absolute_deviation(s.to_numpy())
    if not np.isfinite(mad) or mad == 0:
        return pd.Series(np.nan, index=s.index)
    return MAD_SCALE * (s - median) / mad


def rolling_robust_zscore(values: pd.Series, window: int, min_periods: int) -> pd.Series:
    """Robust z-score against the **previous** ``window`` observations (past-only).

    The current value is excluded from its own median / MAD, so a single shock cannot
    hide itself by inflating the scale. NaN until ``min_periods`` past values exist or
    when the local MAD is 0.
    """
    s = pd.Series(values, dtype="float64")
    past = s.shift(1).rolling(window, min_periods=min_periods)
    median = past.median()
    mad = past.apply(median_absolute_deviation, raw=True)
    score = MAD_SCALE * (s - median) / mad.where(mad > 0)
    return score


# ---------------------------------------------------------------------------
# Autocorrelation and volatility
# ---------------------------------------------------------------------------


def clock_autocorrelation(values: pd.Series, max_lag_hours: int = 48) -> pd.DataFrame:
    """Autocorrelation by clock lag for a time-indexed series (NaN ignored).

    For lag k the Pearson correlation is computed on pairs ``(x_t, x_{t-k hours})`` where
    both values exist. ``ci95`` is the approximate white-noise band ``1.96 / sqrt(n)``.
    """
    s = pd.Series(values, dtype="float64").dropna()
    rows = []
    for k in range(1, max_lag_hours + 1):
        lagged = s.copy()
        lagged.index = lagged.index + pd.Timedelta(hours=k)
        pairs = pd.concat([s.rename("x"), lagged.rename("x_lag")], axis=1, join="inner").dropna()
        n = len(pairs)
        acf = float(pairs["x"].corr(pairs["x_lag"])) if n > 2 else float("nan")
        rows.append(
            {
                "lag_hours": k,
                "acf": acf,
                "n_pairs": n,
                "ci95": 1.96 / np.sqrt(n) if n else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def rolling_volatility(
    returns: pd.Series, window: int, long_gap_hours: float = 3.0
) -> pd.DataFrame:
    """Rolling standard deviation over the last ``window`` valid 1h returns.

    Returns a frame indexed by the time of the last return in each window with:
        ``volatility``       std of the window's returns (fraction per hour);
        ``span_hours``       clock hours covered by the window (``window`` if contiguous);
        ``max_step_hours``   largest time step between consecutive returns in the window;
        ``crosses_closure``  True if that step exceeds ``long_gap_hours`` (weekend,
                             holiday, outage) - the window is then not "N consecutive hours".
    """
    if window < 2:
        raise ValueError("window must be >= 2")
    r = pd.Series(returns, dtype="float64").dropna()
    times = r.index.to_series()
    vol = r.rolling(window, min_periods=window).std()
    first = times.shift(window - 1)
    span = (times - first) / ONE_HOUR + 1
    step = times.diff() / ONE_HOUR
    max_step = step.rolling(window - 1, min_periods=window - 1).max()
    out = pd.DataFrame(
        {
            "volatility": vol,
            "span_hours": span,
            "max_step_hours": max_step,
        },
        index=r.index,
    )
    out["crosses_closure"] = out["max_step_hours"] > long_gap_hours
    return out.dropna(subset=["volatility"])


def period_volatility(returns: pd.Series, freq: str = "MS") -> pd.DataFrame:
    """Per-period statistics of valid 1h returns (``freq``: ``"MS"`` month, ``"YS"`` year).

    Columns: ``n_returns``, ``volatility`` (std, fraction per hour), ``mean_abs_return``,
    ``max_abs_return``. Periods without returns are dropped.
    """
    r = pd.Series(returns, dtype="float64").dropna()
    grouped = r.resample(freq)
    out = pd.DataFrame(
        {
            "n_returns": grouped.count(),
            "volatility": grouped.std(),
            "mean_abs_return": r.abs().resample(freq).mean(),
            "max_abs_return": r.abs().resample(freq).max(),
        }
    )
    return out[out["n_returns"] > 0]
