"""Unit tests for analysis.statistics and analysis.eda (SYNTHETIC TEST DATA only)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from fakes import make_candles, make_random_walk_candles
from gold_forecast.analysis.eda import (
    EdaSettings,
    candle_features,
    dataset_overview,
    hourly_profile,
    run_eda,
    save_eda_outputs,
    to_jsonable,
    weekday_profile,
    write_json,
    yearly_summary,
)
from gold_forecast.analysis.statistics import (
    clock_autocorrelation,
    describe_series,
    hourly_returns,
    iqr_bounds,
    period_volatility,
    robust_zscore,
    rolling_robust_zscore,
    rolling_volatility,
    sign_frequencies,
)


def candles_with_closes(times: list[str], closes: list[float]) -> pd.DataFrame:
    df = make_candles(pd.DatetimeIndex(times, tz="UTC"))
    df["close"] = closes
    df["open"] = closes
    df["high"] = np.array(closes) + 1
    df["low"] = np.array(closes) - 1
    return df


# --- Returns -------------------------------------------------------------------------


def test_hourly_return_only_for_consecutive_candles() -> None:
    df = candles_with_closes(
        ["2024-01-09 00:00", "2024-01-09 01:00", "2024-01-09 04:00", "2024-01-09 05:00"],
        [100.0, 110.0, 99.0, 99.99],
    )
    r = hourly_returns(df)
    assert np.isnan(r["return"].iloc[0]) and np.isnan(r["gap_return"].iloc[0])
    assert r["return"].iloc[1] == pytest.approx(0.10)
    assert np.isnan(r["return"].iloc[2])  # 3 hours apart: not a 1h return
    assert r["gap_return"].iloc[2] == pytest.approx(-0.10)
    assert r["gap_hours"].iloc[2] == 3
    assert r["return"].iloc[3] == pytest.approx(0.01)
    assert np.isnan(r["gap_return"].iloc[3])


def test_hourly_returns_require_sorted_unique_index() -> None:
    df = make_candles(pd.date_range("2024-01-09", periods=3, freq="1h", tz="UTC"))
    with pytest.raises(ValueError):
        hourly_returns(df.iloc[::-1])


def test_hourly_returns_do_not_modify_input() -> None:
    df = make_random_walk_candles(days=7)
    before = df.copy(deep=True)
    hourly_returns(df)
    candle_features(df)
    pd.testing.assert_frame_equal(df, before)


# --- Descriptive statistics ---------------------------------------------------------------


def test_describe_series_matches_numpy_and_scipy() -> None:
    values = pd.Series(np.random.default_rng(1).standard_t(df=5, size=5000))
    d = describe_series(values)
    assert d["count"] == 5000
    assert d["mean"] == pytest.approx(values.mean())
    assert d["median"] == pytest.approx(values.median())
    assert d["std"] == pytest.approx(values.std(ddof=1))
    assert d["quantiles"]["0.99"] == pytest.approx(values.quantile(0.99))
    assert d["skewness"] == pytest.approx(stats.skew(values, bias=False))
    assert d["excess_kurtosis"] == pytest.approx(stats.kurtosis(values, bias=False))
    assert d["excess_kurtosis"] > 1  # Student-t(5) has fat tails


def test_describe_series_ignores_nan_and_handles_empty() -> None:
    assert describe_series(pd.Series([1.0, np.nan, 3.0]))["mean"] == 2.0
    assert describe_series(pd.Series([], dtype="float64")) == {"count": 0}


def test_sign_frequencies() -> None:
    f = sign_frequencies(pd.Series([1.0, -1.0, 0.0, 2.0, np.nan]))
    assert f == {"positive": 0.5, "negative": 0.25, "zero": 0.25}


def test_iqr_bounds_and_robust_zscore() -> None:
    s = pd.Series(np.arange(1, 101, dtype="float64"))
    lo, hi = iqr_bounds(s, k=1.5)
    q1, q3 = s.quantile(0.25), s.quantile(0.75)
    assert (lo, hi) == pytest.approx((q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)))
    z = robust_zscore(pd.Series([1.0, 2.0, 3.0, 4.0, 100.0]))
    assert z.iloc[2] == pytest.approx(0.0)
    assert z.iloc[4] > 50
    assert robust_zscore(pd.Series([5.0, 5.0, 5.0])).isna().all()  # MAD = 0


def test_rolling_robust_zscore_uses_past_only() -> None:
    s = pd.Series(np.random.default_rng(3).normal(size=200))
    z = rolling_robust_zscore(s, window=50, min_periods=20)
    assert z.iloc[:20].isna().all()
    changed = s.copy()
    changed.iloc[150] = 1e6  # a future shock must not change earlier scores
    z2 = rolling_robust_zscore(changed, window=50, min_periods=20)
    pd.testing.assert_series_equal(z.iloc[:150], z2.iloc[:150])
    assert z2.iloc[150] > 1000


# --- Autocorrelation and volatility --------------------------------------------------------


def test_clock_autocorrelation_pairs_by_clock_lag() -> None:
    idx = pd.date_range("2024-01-09", periods=40, freq="1h", tz="UTC")
    s = pd.Series(np.tile([1.0, -1.0], 20), index=idx)
    acf = clock_autocorrelation(s, max_lag_hours=2)
    assert acf.loc[0, "acf"] == pytest.approx(-1.0)
    assert acf.loc[1, "acf"] == pytest.approx(1.0)
    assert acf.loc[0, "n_pairs"] == 39
    # Remove a block: pairs across the hole disappear instead of being shifted by row.
    gapped = s.drop(idx[10:13])
    acf_gapped = clock_autocorrelation(gapped, max_lag_hours=1)
    assert acf_gapped.loc[0, "acf"] == pytest.approx(-1.0)
    assert acf_gapped.loc[0, "n_pairs"] == 39 - 4


def test_rolling_volatility_values_and_closure_flag() -> None:
    idx = pd.date_range("2024-01-09", periods=6, freq="1h", tz="UTC")
    idx = idx.append(pd.DatetimeIndex(["2024-01-09 12:00", "2024-01-09 13:00"], tz="UTC"))
    r = pd.Series([0.01, -0.01, 0.02, 0.0, 0.01, -0.02, 0.03, 0.01], index=idx)
    vol = rolling_volatility(r, window=3, long_gap_hours=3)
    assert len(vol) == 6
    assert vol["volatility"].iloc[0] == pytest.approx(np.std([0.01, -0.01, 0.02], ddof=1))
    assert vol["span_hours"].iloc[0] == 3
    assert not vol["crosses_closure"].iloc[3]  # 03:00-05:00
    assert vol["crosses_closure"].iloc[4]  # 04:00, 05:00, 12:00 -> 7h step
    assert vol["span_hours"].iloc[4] == 9


def test_rolling_volatility_ignores_nan_returns() -> None:
    df = make_random_walk_candles(days=10)
    r = hourly_returns(df)["return"]
    vol = rolling_volatility(r, window=24)
    assert len(vol) == r.notna().sum() - 23
    assert vol["volatility"].notna().all()


def test_period_volatility_monthly() -> None:
    idx = pd.DatetimeIndex(
        ["2024-01-31 22:00", "2024-01-31 23:00", "2024-02-01 00:00", "2024-02-01 01:00"], tz="UTC"
    )
    r = pd.Series([0.01, 0.03, -0.02, 0.02], index=idx)
    out = period_volatility(r, "MS")
    assert list(out["n_returns"]) == [2, 2]
    assert out["volatility"].iloc[0] == pytest.approx(np.std([0.01, 0.03], ddof=1))
    assert out["max_abs_return"].iloc[1] == pytest.approx(0.02)


# --- EDA tables -------------------------------------------------------------------------------


def test_candle_features_definitions() -> None:
    df = make_candles(pd.date_range("2024-01-09", periods=3, freq="1h", tz="UTC"))
    f = candle_features(df)
    row = df.iloc[1]
    assert f["range_usd"].iloc[1] == pytest.approx(row.high - row.low)
    assert f["body_pct"].iloc[1] == pytest.approx((row.close - row.open) / row.open)
    assert f["upper_wick_pct"].iloc[1] == pytest.approx(
        (row.high - max(row.open, row.close)) / row.open
    )
    assert f["hour_utc"].tolist() == [0, 1, 2]


def test_dataset_overview_and_yearly_summary() -> None:
    df = make_random_walk_candles(start="2023-12-20 00:00", days=30)
    ov = dataset_overview(df)
    assert ov["n_candles"] == len(df)
    assert ov["close_max"] == pytest.approx(df["close"].max())
    assert ov["start_utc"].endswith("Z")
    assert sum(ov["candles_per_year"].values()) == len(df)
    yearly = yearly_summary(df)
    assert list(yearly.index) == [2023, 2024]
    assert yearly.loc[2023, "high"] == pytest.approx(df.loc["2023", "high"].max())


def test_profiles_group_by_utc_hour_and_weekday() -> None:
    df = make_random_walk_candles(days=14)
    f = candle_features(df)
    hourly = hourly_profile(f)
    assert list(hourly.index) == list(range(24))
    assert hourly.loc[22, "n_candles"] != hourly.loc[22, "n_candles"]  # NaN: no 22:00 bars
    assert hourly["n_candles"].sum() == len(df)
    weekday = weekday_profile(f)
    assert weekday["weekday_name"].tolist() == ["Mon", "Tue", "Wed", "Thu", "Fri"]


def test_run_eda_outputs_and_immutability(tmp_path: Path) -> None:
    df = make_random_walk_candles(days=21)
    before = df.copy(deep=True)
    result = run_eda(df, EdaSettings(rolling_windows=(24, 48), acf_max_lag_hours=10))
    pd.testing.assert_frame_equal(df, before)

    expected_tables = {
        "yearly_summary",
        "monthly_prices",
        "hourly_profile",
        "weekday_profile",
        "hour_weekday_abs_return",
        "correlation_pearson",
        "acf_return",
        "acf_abs_return",
        "monthly_volatility",
        "rolling_volatility_24",
        "rolling_volatility_48",
        "descriptive_statistics",
    }
    assert expected_tables <= result.tables.keys()
    stats_ = result.statistics
    assert stats_["returns"]["hourly_return"]["count"] == result.features["return"].count()
    assert len(stats_["returns"]["acf_return"]["values"]) == 10
    json.dumps(to_jsonable(stats_), allow_nan=False)  # strictly JSON-serialisable

    written = save_eda_outputs(result, tmp_path)
    assert (tmp_path / "statistics.json").is_file()
    assert (tmp_path / "tables" / "hourly_profile.csv").is_file()
    assert len(written) == 1 + len(result.tables)


def test_run_eda_rejects_unsorted_input() -> None:
    df = make_random_walk_candles(days=5)
    with pytest.raises(ValueError):
        run_eda(df.iloc[::-1])


def test_write_json_turns_nan_into_null(tmp_path: Path) -> None:
    path = write_json(
        {"a": float("nan"), "b": np.int64(3), "t": pd.Timestamp("2024-01-01", tz="UTC")},
        tmp_path / "x.json",
    )
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "a": None,
        "b": 3,
        "t": "2024-01-01T00:00:00Z",
    }


def test_eda_settings_from_config() -> None:
    from gold_forecast.config import load_config

    settings = EdaSettings.from_config(load_config())
    assert 24 in settings.rolling_windows
    assert settings.candlestick_bars > 0
