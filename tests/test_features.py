"""Feature tests: definitions, alignment, causality (SYNTHETIC TEST DATA only)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fakes import make_candles, make_random_walk_candles
from gold_forecast.features.base import FeatureBlock, FeatureInfo
from gold_forecast.features.build_features import FeatureSettings, build_features
from gold_forecast.features.lag_features import lag_features
from gold_forecast.features.price_action import price_action_features
from gold_forecast.features.rolling_features import rolling_features
from gold_forecast.features.time_features import prediction_origin, time_features


def one_candle(o: float, h: float, lo: float, c: float) -> pd.DataFrame:
    df = make_candles(pd.DatetimeIndex(["2024-01-09 09:00"], tz="UTC"))
    df[["open", "high", "low", "close"]] = [o, h, lo, c]
    return df


# --- Price action ---------------------------------------------------------------


def test_candle_body_and_wicks() -> None:
    f = price_action_features(one_candle(100.0, 110.0, 95.0, 104.0)).frame.iloc[0]
    assert f["candle_body"] == 4.0 and f["candle_body_abs"] == 4.0
    assert f["candle_range"] == 15.0
    assert f["upper_wick"] == 6.0  # 110 - max(100, 104)
    assert f["lower_wick"] == 5.0  # min(100, 104) - 95
    assert f["body_to_range"] == pytest.approx(4 / 15)
    assert f["upper_wick_ratio"] == pytest.approx(6 / 15)
    assert f["close_position"] == pytest.approx(9 / 15)
    assert f["candle_direction"] == 1.0
    bear = price_action_features(one_candle(104.0, 110.0, 95.0, 100.0)).frame.iloc[0]
    assert bear["candle_body"] == -4.0 and bear["candle_direction"] == -1.0


def test_flat_candle_ratios_are_nan_not_inf() -> None:
    block = price_action_features(one_candle(100.0, 100.0, 100.0, 100.0))
    f = block.frame.iloc[0]
    for col in ("body_to_range", "upper_wick_ratio", "lower_wick_ratio", "close_position"):
        assert np.isnan(f[col])
    assert f["candle_direction"] == 0.0 and f["candle_range"] == 0.0
    assert not np.isinf(block.frame.to_numpy()).any()
    nullable = {i.name for i in block.infos if i.nullable}
    assert nullable == {"body_to_range", "upper_wick_ratio", "lower_wick_ratio", "close_position"}


# --- Lags -------------------------------------------------------------------------


def gapped_candles() -> pd.DataFrame:
    """Fri 18:00-21:00, then Sunday 22:00 onwards (weekend gap)."""
    times = pd.date_range("2024-01-12 18:00", periods=4, freq="1h", tz="UTC").append(
        pd.date_range("2024-01-14 22:00", periods=6, freq="1h", tz="UTC")
    )
    return (
        make_random_walk_candles(days=1)
        .iloc[: len(times)]
        .set_axis(pd.DatetimeIndex(times, name="time").as_unit("ns"))
    )


def test_lag_alignment_and_elapsed_hours() -> None:
    df = gapped_candles()
    f = lag_features(df, lags=(1, 2)).frame
    np.testing.assert_array_equal(f["close_lag_2"].iloc[2:], df["close"].iloc[:-2])
    assert f["close_lag_1"].iloc[:1].isna().all()
    first_after = df.index[4]  # Sunday 22:00
    assert f.loc[first_after, "elapsed_hours_lag_1"] == 49.0  # Fri 21:00 -> Sun 22:00
    assert f.loc[first_after, "elapsed_hours_lag_2"] == 50.0
    assert np.isnan(f.loc[first_after, "return_1h"])  # weekend change is not a 1h return
    assert not np.isnan(f.loc[first_after, "bar_return"])
    assert np.isnan(f.loc[df.index[5], "return_lag_1"])  # lag of that invalid return
    assert f.loc[df.index[6], "return_lag_1"] == pytest.approx(
        df["close"].iloc[5] / df["close"].iloc[4] - 1
    )


def test_lag_rejects_non_positive() -> None:
    with pytest.raises(ValueError):
        lag_features(gapped_candles(), lags=(0, 1))


# --- Rolling -------------------------------------------------------------------------


def test_rolling_uses_past_and_current_only() -> None:
    df = make_random_walk_candles(days=4)
    f = rolling_features(df, windows=(6,)).frame
    i = 30
    assert f["close_mean_6"].iloc[i] == pytest.approx(df["close"].iloc[i - 5 : i + 1].mean())
    assert f["close_max_6"].iloc[i] == df["close"].iloc[i - 5 : i + 1].max()
    assert f["close_mean_6"].iloc[:5].isna().all()  # min_periods = window
    changed = df.copy()
    changed.iloc[i + 1 :, changed.columns.get_loc("close")] *= 2  # alter the future only
    f2 = rolling_features(changed, windows=(6,)).frame
    pd.testing.assert_frame_equal(f.iloc[: i + 1], f2.iloc[: i + 1])


def test_rolling_return_stats_skip_gap_returns() -> None:
    df = gapped_candles()
    f = rolling_features(df, windows=(4,)).frame
    r = df["close"] / df["close"].shift(1) - 1
    valid = r.copy()
    valid.iloc[4] = np.nan  # Sunday 22:00 return crosses the weekend
    t = df.index[6]
    window = valid.loc[df.index[3] : t]
    assert window.notna().sum() == 3  # 4 bars, one return crosses the weekend
    assert f.loc[t, "return_mean_4"] == pytest.approx(window.mean())


# --- Time ------------------------------------------------------------------------


def test_time_features_use_prediction_origin_utc() -> None:
    idx = pd.DatetimeIndex(["2024-01-08 09:00", "2024-01-14 23:00"], tz="UTC")  # Mon, Sun
    df = make_candles(idx)
    f = time_features(df).frame
    assert list(prediction_origin(idx)) == list(idx + pd.Timedelta(hours=1))
    assert f["hour_utc"].tolist() == [10.0, 0.0]  # Sun 23:00 candle closes Mon 00:00
    assert f["day_of_week"].tolist() == [0.0, 0.0]
    assert f["hour_sin"].iloc[0] == pytest.approx(np.sin(2 * np.pi * 10 / 24))
    assert f["day_cos"].iloc[0] == pytest.approx(1.0)
    assert f["is_after_gap"].tolist()[1] == 1.0 and np.isnan(f["is_after_gap"].iloc[0])


def test_time_features_reject_naive_index() -> None:
    with pytest.raises(ValueError):
        prediction_origin(pd.DatetimeIndex(["2024-01-08 09:00"]))


# --- Whole feature set ------------------------------------------------------------


def test_build_features_metadata_and_no_inf() -> None:
    df = make_random_walk_candles(days=30)
    block = build_features(df)
    assert block.frame.columns.tolist() == block.names
    assert (block.frame.dtypes == "float64").all()
    assert not np.isinf(block.frame.to_numpy()).any()
    assert not any(name.startswith("target") for name in block.names)
    after_warmup = block.frame.iloc[250:]
    required = [i.name for i in block.infos if not i.nullable]
    assert after_warmup[required].notna().all().all()


def test_build_features_does_not_modify_input_and_validates() -> None:
    df = make_random_walk_candles(days=12)
    before = df.copy(deep=True)
    build_features(df)
    pd.testing.assert_frame_equal(df, before)
    with pytest.raises(ValueError):
        build_features(df.iloc[::-1])
    naive = df.copy()
    naive.index = naive.index.tz_localize(None)
    with pytest.raises(ValueError):
        build_features(naive)


def test_settings_from_config_file() -> None:
    from gold_forecast.config import load_feature_config

    settings = FeatureSettings.from_config(load_feature_config())
    assert settings.lags == (1, 2, 3, 4, 6, 12, 24)
    assert settings.rolling_windows == (6, 12, 24, 48)
    assert settings.ema_periods == (20, 50, 200)


def test_feature_info_requires_documented_nan_reason() -> None:
    with pytest.raises(ValueError):
        FeatureInfo("x", "lag", "relative", "x", nullable=True)
    with pytest.raises(ValueError):
        FeatureInfo("x", "unknown_group", "relative", "x")
    with pytest.raises(ValueError):
        FeatureBlock(pd.DataFrame({"a": [1.0]}), [FeatureInfo("b", "raw", "relative", "b")])


# --- Look-ahead (the key causality test) ------------------------------------------------


@pytest.mark.parametrize("cutoff", [260, 400, 611])
def test_no_lookahead_appending_future_data_changes_nothing(cutoff: int) -> None:
    """Features of candles up to T must be identical with or without data after T."""
    full = make_random_walk_candles(days=40, seed=11)
    past = full.iloc[: cutoff + 1]
    f_past = build_features(past).frame
    f_full = build_features(full).frame.iloc[: cutoff + 1]
    pd.testing.assert_frame_equal(f_past, f_full, check_exact=False, rtol=1e-12, atol=0)


def test_no_lookahead_changing_future_values_changes_nothing() -> None:
    full = make_random_walk_candles(days=30, seed=5)
    cutoff = 300
    shocked = full.copy()
    shocked.iloc[cutoff + 1 :, :4] *= 1.5  # very different future prices
    a = build_features(full).frame.iloc[: cutoff + 1]
    b = build_features(shocked).frame.iloc[: cutoff + 1]
    pd.testing.assert_frame_equal(a, b)
