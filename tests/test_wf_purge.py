"""Purge gap by real UTC time: no training label reaches the next window (gaps included)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.data.splits import use_column_name
from gold_forecast.data.targets import PREDICTION_ORIGIN, target_time_column_name
from gold_forecast.walk_forward.data_preparation import (
    LeakageError,
    assert_labels_before,
    build_fold_frames,
)
from gold_forecast.walk_forward.fold_generator import generate_folds
from wf_fixtures import small_settings, synthetic_supervised

H = (1, 4)


@pytest.fixture(scope="module")
def frames_list():
    sup = synthetic_supervised(end="2020-08-01", drop_weekends=True)
    return sup, [build_fold_frames(sup, f, H) for f in generate_folds(small_settings())]


def _last_target(frame: pd.DataFrame, h: int) -> pd.Timestamp:
    used = frame[use_column_name(h)].to_numpy(bool)
    return pd.DatetimeIndex(frame[target_time_column_name(h)])[used].max()


def test_purge_gap_is_at_least_four_hours(frames_list) -> None:
    _, frames = frames_list
    for fr in frames:
        f = fr.fold
        last_origin = pd.DatetimeIndex(fr.history[PREDICTION_ORIGIN]).max()
        assert f.test_start - last_origin > pd.Timedelta(hours=4)
        last_gru = pd.DatetimeIndex(fr.train[PREDICTION_ORIGIN]).max()
        assert f.internal_validation_start - last_gru > pd.Timedelta(hours=4)


def test_training_labels_strictly_before_test_window(frames_list) -> None:
    _, frames = frames_list
    for fr in frames:
        for h in H:
            assert _last_target(fr.history, h) < fr.fold.test_start
            assert _last_target(fr.internal_validation, h) < fr.fold.test_start
            assert _last_target(fr.train, h) < fr.fold.internal_validation_start


def test_test_rows_are_inside_their_window(frames_list) -> None:
    _, frames = frames_list
    for fr in frames:
        o = pd.DatetimeIndex(fr.test[PREDICTION_ORIGIN])
        assert o.min() >= fr.fold.test_start and o.max() < fr.fold.test_end
        assert set(fr.test["split"]) == {"test"}
        assert set(fr.train["split"]) == {"train"}
        assert set(fr.internal_validation["split"]) == {"validation"}


def test_purge_uses_clock_time_not_row_count() -> None:
    """Rows before a boundary separated by a weekend gap are kept by clock time."""
    sup = synthetic_supervised(end="2020-08-01", drop_weekends=True)
    fold = generate_folds(small_settings(test_start_months=("2020-06", "2020-07")))[0]
    fr = build_fold_frames(sup, fold, H)
    # 2020-06-01 is a Monday: the last pre-test rows are on Friday, far more than 4 h before
    # -> nothing near the boundary needs to be purged although the rows are adjacent.
    assert fold.test_start.day_of_week == 0
    assert fr.report["purged_before_test"] == 0
    last = pd.DatetimeIndex(fr.history[PREDICTION_ORIGIN]).max()
    assert last.day_of_week == 5  # Friday 23:00 candle -> origin Saturday 00:00
    # weekday boundary: the 4 origins in [boundary - 4h, boundary) are purged
    fold2 = generate_folds(small_settings(test_start_months=("2020-05", "2020-07")))[0]
    assert fold2.test_start.day_of_week == 4  # Friday
    fr2 = build_fold_frames(sup, fold2, H)
    assert fr2.report["purged_before_test"] == 4


def test_unavailable_targets_are_not_used(frames_list) -> None:
    sup, frames = frames_list
    for fr in frames:
        for h in H:
            used = fr.history[use_column_name(h)].to_numpy(bool)
            assert np.isfinite(fr.history.loc[used, f"target_close_{h}h"]).all()
            # no fake target across the weekend gap
            assert not fr.history.loc[~used, f"target_close_{h}h"].notna().any()


def test_assert_labels_before_detects_leak(frames_list) -> None:
    _, frames = frames_list
    fr = frames[0]
    leaky = pd.concat([fr.history, fr.test.assign(split="train")])
    with pytest.raises(LeakageError):
        assert_labels_before(leaky, fr.fold.test_start, H, "leaky")
