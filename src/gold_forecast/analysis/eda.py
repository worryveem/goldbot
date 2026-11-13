"""Exploratory data analysis of cleaned H1 candles.

``run_eda`` turns canonical candles (UTC index, closed bars, no duplicates) into:

- ``EdaResult.features``  per-candle descriptive variables, all computed from the candle
  itself and the previous one (no future information): gap-aware 1h return, absolute
  return, range, body, wicks, tick volume, spread;
- ``EdaResult.tables``    named DataFrames (yearly summary, monthly prices, volatility
  by month/year, hourly and day-of-week profiles, hour x weekday heatmap, correlations,
  autocorrelation, rolling volatility);
- ``EdaResult.statistics`` a JSON-serialisable dict, written to ``statistics.json``.

All hour / weekday groupings use **UTC**. Statistics describe the full sample for
research; nothing here may be reused as a model input without re-fitting on train only.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.statistics import (
    clock_autocorrelation,
    describe_series,
    hourly_returns,
    normality_test,
    period_volatility,
    rolling_volatility,
    sign_frequencies,
)

logger = logging.getLogger(__name__)

WEEKDAY_NAMES: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# Contemporaneous candle variables used in the correlation matrix.
CORRELATION_COLUMNS: tuple[str, ...] = (
    "return",
    "abs_return",
    "range_pct",
    "body_pct",
    "abs_body_pct",
    "upper_wick_pct",
    "lower_wick_pct",
    "log_tick_volume",
    "spread",
)


@dataclass(frozen=True)
class EdaSettings:
    """Parameters of the EDA (``eda`` section of ``base.yaml``)."""

    rolling_windows: tuple[int, ...] = (24, 168)
    acf_max_lag_hours: int = 48
    candlestick_bars: int = 120
    figure_dpi: int = 130
    long_gap_hours: float = 3.0

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> EdaSettings:
        """Build from ``eda`` (and ``quality.max_unexpected_gap_hours``) in ``base.yaml``."""
        eda = config.get("eda", {}) or {}
        default = cls()
        return cls(
            rolling_windows=tuple(
                int(w) for w in eda.get("rolling_windows", default.rolling_windows)
            ),
            acf_max_lag_hours=int(eda.get("acf_max_lag_hours", default.acf_max_lag_hours)),
            candlestick_bars=int(eda.get("candlestick_bars", default.candlestick_bars)),
            figure_dpi=int(eda.get("figure_dpi", default.figure_dpi)),
            long_gap_hours=float(
                (config.get("quality", {}) or {}).get(
                    "max_unexpected_gap_hours", default.long_gap_hours
                )
            ),
        )


@dataclass
class EdaResult:
    """Output of ``run_eda``."""

    features: pd.DataFrame
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    statistics: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Per-candle variables
# ---------------------------------------------------------------------------


def candle_features(df: pd.DataFrame, bar: pd.Timedelta | None = None) -> pd.DataFrame:
    """Descriptive variables per candle, using only that candle and the previous one.

    Price-relative columns (``*_pct``) are fractions of the candle's open price.
    ``return`` is NaN when the previous candle is not exactly one bar earlier; the change
    across a gap is in ``gap_return``.
    """
    bar = bar or pd.Timedelta(hours=1)
    o, h, lo, c = (df[col].astype("float64") for col in ("open", "high", "low", "close"))
    rets = hourly_returns(df, bar)
    out = pd.DataFrame(index=df.index)
    out["close"] = c
    out["return"] = rets["return"]
    out["abs_return"] = rets["return"].abs()
    out["gap_return"] = rets["gap_return"]
    out["gap_hours"] = rets["gap_hours"]
    out["range_usd"] = h - lo
    out["range_pct"] = (h - lo) / o
    out["body_usd"] = c - o
    out["body_pct"] = (c - o) / o
    out["abs_body_pct"] = (c - o).abs() / o
    out["upper_wick_pct"] = (h - np.maximum(o, c)) / o
    out["lower_wick_pct"] = (np.minimum(o, c) - lo) / o
    out["tick_volume"] = df["tick_volume"].astype("float64")
    out["log_tick_volume"] = np.log1p(out["tick_volume"])
    out["spread"] = df["spread"].astype("float64")
    out["hour_utc"] = df.index.hour
    out["weekday"] = df.index.day_of_week
    return out


# ---------------------------------------------------------------------------
# Analyses
# ---------------------------------------------------------------------------


def dataset_overview(
    df: pd.DataFrame, gaps: pd.DataFrame | None = None, missing_values: int | None = None
) -> dict[str, Any]:
    """Size, time range and Close price summary of the dataset."""
    close = df["close"].astype("float64")
    start, end = df.index[0], df.index[-1]
    years = (end - start) / pd.Timedelta(days=365.25)
    overview: dict[str, Any] = {
        "n_candles": len(df),
        "start_utc": _iso(start),
        "end_utc": _iso(end),
        "span_years": float(years),
        "close_min": float(close.min()),
        "close_min_time_utc": _iso(close.idxmin()),
        "close_max": float(close.max()),
        "close_max_time_utc": _iso(close.idxmax()),
        "close_mean": float(close.mean()),
        "close_median": float(close.median()),
        "close_std": float(close.std(ddof=1)),
        "first_close": float(close.iloc[0]),
        "last_close": float(close.iloc[-1]),
        "total_change_pct": float(close.iloc[-1] / close.iloc[0] - 1),
        "candles_per_year": {int(k): int(v) for k, v in df.groupby(df.index.year).size().items()},
        "missing_values": int(df.isna().sum().sum()) if missing_values is None else missing_values,
    }
    if gaps is not None and not gaps.empty:
        overview["n_gaps"] = len(gaps)
        overview["gaps_by_category"] = {
            k: int(v) for k, v in gaps["category"].value_counts().items()
        }
    else:
        overview["n_gaps"] = 0
        overview["gaps_by_category"] = {}
    return overview


def yearly_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Per calendar year (UTC): first/last close, high, low, range, mean close, change."""
    g = df.groupby(df.index.year)
    out = pd.DataFrame(
        {
            "n_candles": g.size(),
            "first_close": g["close"].first(),
            "last_close": g["close"].last(),
            "high": g["high"].max(),
            "low": g["low"].min(),
            "mean_close": g["close"].mean(),
        }
    )
    out["range_usd"] = out["high"] - out["low"]
    out["range_pct_of_low"] = out["range_usd"] / out["low"]
    out["change_pct"] = out["last_close"] / out["first_close"] - 1
    out.index.name = "year"
    return out


def monthly_prices(df: pd.DataFrame) -> pd.DataFrame:
    """Per month (UTC): mean / min / max close, high, low and candle count."""
    m = df.resample("MS")
    out = pd.DataFrame(
        {
            "n_candles": m["close"].count(),
            "mean_close": m["close"].mean(),
            "last_close": m["close"].last(),
            "high": m["high"].max(),
            "low": m["low"].min(),
        }
    )
    out = out[out["n_candles"] > 0]
    out.index.name = "month"
    return out


def returns_analysis(features: pd.DataFrame, max_lag_hours: int = 48) -> dict[str, Any]:
    """Statistics of valid 1h returns, gap returns, and their clock autocorrelation."""
    r = features["return"]
    acf_r = clock_autocorrelation(r, max_lag_hours)
    acf_abs = clock_autocorrelation(features["abs_return"], max_lag_hours)
    return {
        "definition": "return_t = close_t / close_(t-1) - 1, only when candle t-1 opened "
        "exactly 1h before candle t",
        "hourly_return": {
            **describe_series(r),
            "sign_frequency": sign_frequencies(r),
            "jarque_bera": normality_test(r),
        },
        "abs_hourly_return": describe_series(features["abs_return"]),
        "gap_return": {
            "definition": "close_t / close_prev - 1 when the previous candle is more than 1h "
            "earlier (weekend, daily break, holiday, missing data); NOT a 1h return",
            **describe_series(features["gap_return"]),
        },
        "acf_return": _acf_summary(acf_r),
        "acf_abs_return": _acf_summary(acf_abs),
        "_tables": {"acf_return": acf_r, "acf_abs_return": acf_abs},
    }


def volatility_analysis(
    features: pd.DataFrame, windows: tuple[int, ...] = (24, 168), long_gap_hours: float = 3.0
) -> dict[str, Any]:
    """Rolling, monthly and yearly volatility (std of valid 1h returns, per hour)."""
    r = features["return"]
    rolling = {w: rolling_volatility(r, w, long_gap_hours) for w in windows}
    monthly = period_volatility(r, "MS")
    yearly = period_volatility(r, "YS")
    monthly.index.name, yearly.index.name = "month", "year"
    yearly.index = yearly.index.year
    top = monthly.sort_values("volatility", ascending=False).head(10)
    low = monthly.sort_values("volatility").head(5)
    return {
        "unit": "standard deviation of valid 1h simple returns (fraction per hour, not annualised)",
        "overall_hourly_volatility": float(r.std(ddof=1)),
        "rolling": {
            str(w): {
                "n_windows": len(v),
                "share_crossing_closure": float(v["crosses_closure"].mean()) if len(v) else 0.0,
                "min": float(v["volatility"].min()),
                "median": float(v["volatility"].median()),
                "max": float(v["volatility"].max()),
                "max_time_utc": _iso(v["volatility"].idxmax()),
            }
            for w, v in rolling.items()
        },
        "yearly": _records(yearly, index_name="year"),
        "most_volatile_months": _records(top, index_name="month"),
        "calmest_months": _records(low, index_name="month"),
        "max_to_min_monthly_ratio": float(
            monthly["volatility"].max() / monthly["volatility"].min()
        ),
        "_tables": {
            "monthly_volatility": monthly,
            "yearly_volatility": yearly,
            **{f"rolling_volatility_{w}": v for w, v in rolling.items()},
        },
    }


def _profile(features: pd.DataFrame, key: str) -> pd.DataFrame:
    g = features.groupby(key)
    return pd.DataFrame(
        {
            "n_candles": g.size(),
            "n_returns": g["return"].count(),
            "mean_abs_return": g["abs_return"].mean(),
            "median_abs_return": g["abs_return"].median(),
            "return_std": g["return"].std(),
            "mean_return": g["return"].mean(),
            "mean_range_usd": g["range_usd"].mean(),
            "mean_range_pct": g["range_pct"].mean(),
            "mean_tick_volume": g["tick_volume"].mean(),
            "mean_spread": g["spread"].mean(),
        }
    )


def hourly_profile(features: pd.DataFrame) -> pd.DataFrame:
    """Activity and volatility by candle open hour (UTC, 0-23)."""
    out = _profile(features, "hour_utc").reindex(range(24))
    out.index.name = "hour_utc"
    return out


def weekday_profile(features: pd.DataFrame) -> pd.DataFrame:
    """Activity and volatility by weekday of the candle open time (UTC, 0 = Monday)."""
    out = _profile(features, "weekday")
    out.insert(0, "weekday_name", [WEEKDAY_NAMES[i] for i in out.index])
    out.index.name = "weekday"
    return out


def hour_weekday_table(
    features: pd.DataFrame, value: str = "abs_return", aggfunc: str = "mean"
) -> pd.DataFrame:
    """``aggfunc`` of ``value`` per (weekday, UTC hour) cell; NaN where no candle exists."""
    table = features.pivot_table(index="weekday", columns="hour_utc", values=value, aggfunc=aggfunc)
    table = table.reindex(columns=range(24))
    table.index = [WEEKDAY_NAMES[i] for i in table.index]
    return table


def correlation_analysis(features: pd.DataFrame, df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Pearson / Spearman correlation of contemporaneous candle variables + OHLC levels."""
    cols = list(CORRELATION_COLUMNS)
    data = features[cols].dropna()
    return {
        "pearson": data.corr(method="pearson"),
        "spearman": data.corr(method="spearman"),
        "ohlc_levels": df[["open", "high", "low", "close"]].corr(),
    }


# ---------------------------------------------------------------------------
# Orchestration and output
# ---------------------------------------------------------------------------


def run_eda(
    df: pd.DataFrame,
    settings: EdaSettings | None = None,
    gaps: pd.DataFrame | None = None,
    bar: pd.Timedelta | None = None,
) -> EdaResult:
    """Run every analysis on canonical candles. ``df`` is not modified."""
    settings = settings or EdaSettings()
    if df.empty:
        raise ValueError("Cannot run EDA on an empty dataset")
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        raise ValueError("EDA needs a sorted, unique time index (run the cleaning step first)")
    features = candle_features(df, bar)
    returns = returns_analysis(features, settings.acf_max_lag_hours)
    volatility = volatility_analysis(features, settings.rolling_windows, settings.long_gap_hours)
    hourly = hourly_profile(features)
    weekday = weekday_profile(features)
    corr = correlation_analysis(features, df)
    yearly = yearly_summary(df)

    tables: dict[str, pd.DataFrame] = {
        "yearly_summary": yearly,
        "monthly_prices": monthly_prices(df),
        "hourly_profile": hourly,
        "weekday_profile": weekday,
        "hour_weekday_abs_return": hour_weekday_table(features, "abs_return"),
        "hour_weekday_candles": hour_weekday_table(features, "close", aggfunc="count"),
        "correlation_pearson": corr["pearson"],
        "correlation_spearman": corr["spearman"],
        "correlation_ohlc_levels": corr["ohlc_levels"],
        "descriptive_statistics": descriptive_table(features),
        **returns.pop("_tables"),
        **volatility.pop("_tables"),
    }
    statistics = {
        "generated_at_utc": _iso(datetime.now(UTC)),
        "overview": dataset_overview(df, gaps),
        "price_trend": {
            "yearly": _records(yearly, index_name="year"),
            "note": "Historical description only; past trends do not imply future direction.",
        },
        "returns": returns,
        "volatility": volatility,
        "hourly_profile": {
            "table": _records(hourly, index_name="hour_utc"),
            "most_volatile_hours_utc": _top_index(hourly["mean_abs_return"], 5),
            "calmest_hours_utc": _top_index(hourly["mean_abs_return"], 5, ascending=True),
        },
        "weekday_profile": {"table": _records(weekday, index_name="weekday")},
        "correlation": {
            "pearson": _matrix(corr["pearson"]),
            "spearman": _matrix(corr["spearman"]),
            "ohlc_levels": _matrix(corr["ohlc_levels"]),
            "note": "Near-1 correlation between price levels (OHLC) reflects that they move "
            "together within an hour; it says nothing about predictive power.",
        },
        "descriptive_statistics": _records(tables["descriptive_statistics"], index_name="variable"),
    }
    return EdaResult(features=features, tables=tables, statistics=statistics)


def descriptive_table(features: pd.DataFrame) -> pd.DataFrame:
    """Mean, median, std, min, max, quantiles, skewness, excess kurtosis per variable."""
    cols = [
        "close",
        "return",
        "abs_return",
        "range_usd",
        "range_pct",
        "body_pct",
        "tick_volume",
        "spread",
    ]
    rows = {}
    for col in cols:
        d = describe_series(features[col], quantiles=(0.01, 0.25, 0.5, 0.75, 0.99))
        q = d.pop("quantiles", {})
        rows[col] = {**d, **{f"q{k}": v for k, v in q.items()}}
    return pd.DataFrame(rows).T


def save_eda_outputs(result: EdaResult, report_dir: Path) -> list[Path]:
    """Write ``statistics.json`` and one CSV per table into ``report_dir``."""
    report_dir.mkdir(parents=True, exist_ok=True)
    written = [write_json(result.statistics, report_dir / "statistics.json")]
    tables_dir = report_dir / "tables"
    tables_dir.mkdir(exist_ok=True)
    for name, table in result.tables.items():
        path = tables_dir / f"{name}.csv"
        _to_csv(table, path)
        written.append(path)
    return written


def write_json(data: dict[str, Any], path: Path) -> Path:
    """Write ``data`` as UTF-8 JSON; NaN/Inf become null, timestamps ISO strings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(to_jsonable(data), indent=2, ensure_ascii=False, allow_nan=False)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def to_jsonable(obj: Any) -> Any:
    """Recursively convert numpy / pandas values to JSON-safe Python values."""
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, pd.DataFrame):
        return to_jsonable(obj.to_dict(orient="index"))
    if isinstance(obj, (pd.Timestamp, datetime)):
        return _iso(obj)
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if obj is None or isinstance(obj, str):
        return obj
    if obj is pd.NaT:
        return None
    return str(obj)


def _to_csv(table: pd.DataFrame, path: Path) -> None:
    out = table.copy()
    if isinstance(out.index, pd.DatetimeIndex):
        out.index = out.index.strftime("%Y-%m-%dT%H:%M:%SZ")
    out.to_csv(path, lineterminator="\n")


def _acf_summary(acf: pd.DataFrame) -> dict[str, Any]:
    significant = acf[acf["acf"].abs() > acf["ci95"]]
    return {
        "method": "Pearson correlation of pairs exactly k hours apart (clock lag)",
        "lag1": float(acf.loc[acf["lag_hours"] == 1, "acf"].iloc[0]) if len(acf) else None,
        "max_abs_acf": float(acf["acf"].abs().max()) if len(acf) else None,
        "lags_outside_ci95": [int(k) for k in significant["lag_hours"]],
        "values": {int(r.lag_hours): float(r.acf) for r in acf.itertuples()},
    }


def _records(table: pd.DataFrame, index_name: str) -> list[dict[str, Any]]:
    out = table.copy()
    if isinstance(out.index, pd.DatetimeIndex):
        out.index = out.index.strftime("%Y-%m")
    return to_jsonable(out.reset_index(names=index_name).to_dict(orient="records"))


def _matrix(table: pd.DataFrame) -> dict[str, dict[str, float]]:
    return to_jsonable(table.round(6).to_dict())


def _top_index(series: pd.Series, n: int, ascending: bool = False) -> list[int]:
    return [int(i) for i in series.dropna().sort_values(ascending=ascending).index[:n]]


def _iso(ts: Any) -> str | None:
    if ts is None or (not isinstance(ts, datetime) and pd.isna(ts)):
        return None
    t = pd.Timestamp(ts)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")
