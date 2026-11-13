"""Chronological split, purge and train-only preprocessing (SYNTHETIC TEST DATA only)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.data.preprocessing import FitOnNonTrainDataError, TrainOnlyScaler
from gold_forecast.data.splits import (
    SplitSettings,
    assign_splits,
    compute_boundaries,
    split_dataset,
    split_summary,
    use_column_name,
)
from gold_forecast.data.targets import make_targets


def supervised_frame(periods: int = 200, drop: tuple[int, ...] = ()) -> pd.DataFrame:
    """Hourly candles with targets; every row is feature complete."""
    times = pd.date_range("2024-01-01", periods=periods, freq="1h", tz="UTC")
    times = times.delete(list(drop)) if drop else times
    df = pd.DataFrame({"close": np.linspace(100, 200, len(times))}, index=times)
    df.index.name = "time"
    out = make_targets(df, horizons_hours=[1, 4])
    out["feature_complete"] = True
    out["x"] = np.arange(len(out), dtype="float64")
    return out


def test_split_is_ordered_with_purge_gap() -> None:
    result = split_dataset(supervised_frame(), SplitSettings())
    train, valid, test = result.train, result.validation, result.test
    assert train.index.max() < valid.index.min() < test.index.min()
    assert valid.index.min() - train.index.max() > pd.Timedelta(hours=4)
    assert test.index.min() - valid.index.max() > pd.Timedelta(hours=4)
    assert result.passed, result.checks


def test_split_never_shuffles_and_keeps_rows_unique() -> None:
    result = split_dataset(supervised_frame(), SplitSettings())
    for frame in result.frames().values():
        assert frame.index.is_monotonic_increasing
    all_idx = pd.concat([f for f in result.frames().values()]).index
    assert all_idx.is_unique


def test_purged_samples_are_those_whose_horizon_crosses_a_boundary() -> None:
    frame = supervised_frame()
    settings = SplitSettings()
    result = split_dataset(frame, settings)
    b1 = result.boundaries.validation_start
    purged = result.assignment[result.assignment == "purged"]
    assert len(purged) == 8  # 4 origins before each of the two boundaries
    origins = frame.loc[purged.index, "prediction_origin"]
    near_b1 = origins[origins < b1]
    assert (near_b1 >= b1 - pd.Timedelta(hours=4)).all()
    # Every kept train label is observed strictly before validation starts.
    for h in (1, 4):
        used = result.train[result.train[use_column_name(h)]]
        assert used[f"target_time_{h}h"].max() < result.validation["prediction_origin"].min()
        used_v = result.validation[result.validation[use_column_name(h)]]
        assert used_v[f"target_time_{h}h"].max() < result.test["prediction_origin"].min()


def test_use_flags_keep_1h_samples_without_4h_target() -> None:
    frame = supervised_frame(drop=(50,))  # missing candle -> some 4h targets unavailable
    result = split_dataset(frame, SplitSettings())
    train = result.train
    only_1h = train[train["use_1h"] & ~train["use_4h"]]
    assert len(only_1h) >= 3  # rows 46-48 keep their 1h sample
    assert (train["use_4h"] <= train["target_available_4h"]).all()


def test_ratios_are_close_to_targets() -> None:
    result = split_dataset(supervised_frame(1000), SplitSettings())
    summary = split_summary(result, SplitSettings())
    shares = {k: v["share_of_labelled"] for k, v in summary["splits"].items()}
    assert shares["train"] == pytest.approx(0.70, abs=0.01)
    assert shares["validation"] == pytest.approx(0.15, abs=0.01)
    assert summary["purged_samples"] == 8
    assert summary["leakage_checks_passed"]


def test_unlabelled_rows_are_not_split() -> None:
    frame = supervised_frame()
    frame.loc[frame.index[10:20], "feature_complete"] = False
    settings = SplitSettings()
    b = compute_boundaries(frame["prediction_origin"], settings)
    labels = assign_splits(frame, b, settings)
    assert (labels.iloc[10:20] == "unlabelled").all()
    result = split_dataset(frame, settings)
    assert not result.train.index.isin(frame.index[10:20]).any()


def test_settings_validation() -> None:
    with pytest.raises(ValueError):
        SplitSettings(purge_gap_hours=2, horizons_hours=(1, 4))
    with pytest.raises(ValueError):
        SplitSettings(train_ratio=0.8, validation_ratio=0.15, test_ratio=0.15)
    base = {
        "split": {
            "method": "random",
            "train_ratio": 0.7,
            "validation_ratio": 0.15,
            "test_ratio": 0.15,
            "purge_gap_hours": 4,
        },
        "target": {"horizons_hours": [1, 4]},
    }
    with pytest.raises(ValueError):
        SplitSettings.from_config(base)
    base["split"]["method"] = "chronological"
    base["split"]["shuffle"] = True
    with pytest.raises(ValueError):
        SplitSettings.from_config(base)


def test_split_rejects_unsorted_frame() -> None:
    with pytest.raises(ValueError):
        split_dataset(supervised_frame().iloc[::-1], SplitSettings())


# --- Train-only preprocessing -----------------------------------------------------------


def test_scaler_refuses_validation_and_test_rows() -> None:
    result = split_dataset(supervised_frame(), SplitSettings())
    with pytest.raises(FitOnNonTrainDataError):
        TrainOnlyScaler(["x"]).fit(result.validation)
    with pytest.raises(FitOnNonTrainDataError):
        TrainOnlyScaler(["x"]).fit(pd.concat([result.train, result.test]))
    with pytest.raises(FitOnNonTrainDataError):
        TrainOnlyScaler(["x"]).fit(result.train.drop(columns="split"))


def test_scaler_uses_train_statistics_only() -> None:
    result = split_dataset(supervised_frame(), SplitSettings())
    scaler = TrainOnlyScaler(["x"], model_name="lstm").fit(result.train)
    mean, std = result.train["x"].mean(), result.train["x"].std(ddof=0)
    before = result.test.copy()
    out = scaler.transform(result.test)
    pd.testing.assert_frame_equal(result.test, before)  # input untouched
    np.testing.assert_allclose(out["x"], (result.test["x"] - mean) / std)
    assert out["x"].mean() > 1  # test is not re-centred on its own statistics
    restored = TrainOnlyScaler.from_dict(scaler.to_dict())
    pd.testing.assert_frame_equal(restored.transform(result.test), out)
    assert scaler.to_dict()["fitted_on"]["model"] == "lstm"
