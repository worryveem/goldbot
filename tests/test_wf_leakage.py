"""No look-ahead: future data cannot change a fold's predictions; scalers refuse non-train rows."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.data.preprocessing import FitOnNonTrainDataError, TrainOnlyScaler
from gold_forecast.data.targets import PREDICTION_ORIGIN
from gold_forecast.walk_forward.data_preparation import WalkForwardData, build_fold_frames
from gold_forecast.walk_forward.fold_generator import generate_folds
from gold_forecast.walk_forward.model_factory import FrozenModelSpec, fit_predict_xgboost
from wf_fixtures import FEATURES, small_settings, synthetic_data, tiny_xgb_params

TARGETS = ["target_close_1h", "target_return_1h", "target_close_4h", "target_return_4h"]


def _perturbed_after(data: WalkForwardData, when: pd.Timestamp) -> WalkForwardData:
    sup = data.supervised.copy()
    late = pd.DatetimeIndex(sup[PREDICTION_ORIGIN]) >= when
    rng = np.random.default_rng(99)
    sup.loc[late, FEATURES[:3]] = rng.normal(size=(late.sum(), 3)) * 50
    sup.loc[late, TARGETS] = sup.loc[late, TARGETS] * 3
    return WalkForwardData(
        sup,
        sup[["close", *FEATURES]].copy(),
        data.feature_sets,
        data.nullable_features,
        data.horizons,
        "perturbed",
    )


def test_future_data_does_not_change_fold_predictions() -> None:
    data = synthetic_data()
    fold = generate_folds(small_settings())[0]
    spec = FrozenModelSpec("xgboost_return", 4, tiny_xgb_params(), "scale_free")
    base = fit_predict_xgboost(spec, build_fold_frames(data.supervised, fold, (1, 4)), data, 42)
    other = _perturbed_after(data, fold.test_end)
    again = fit_predict_xgboost(spec, build_fold_frames(other.supervised, fold, (1, 4)), other, 42)
    pd.testing.assert_frame_equal(base.predictions, again.predictions)


def test_test_labels_do_not_influence_training() -> None:
    """Changing the fold-test targets (labels only) leaves the fitted model unchanged."""
    data = synthetic_data()
    fold = generate_folds(small_settings())[0]
    sup = data.supervised.copy()
    in_test = np.asarray(pd.DatetimeIndex(sup[PREDICTION_ORIGIN]) >= fold.test_start)
    sup.loc[in_test, TARGETS] = sup.loc[in_test, TARGETS] * 5
    other = WalkForwardData(
        sup, data.context, data.feature_sets, data.nullable_features, data.horizons, "labels"
    )
    spec = FrozenModelSpec("xgboost_return", 4, tiny_xgb_params(), "scale_free")
    a = fit_predict_xgboost(spec, build_fold_frames(data.supervised, fold, (1, 4)), data, 42)
    b = fit_predict_xgboost(spec, build_fold_frames(sup, fold, (1, 4)), other, 42)
    np.testing.assert_allclose(a.predictions["predicted_return"], b.predictions["predicted_return"])


def test_internal_validation_uses_only_past_labels() -> None:
    data = synthetic_data()
    for fold in generate_folds(small_settings()):
        fr = build_fold_frames(data.supervised, fold, (1, 4))
        iv_times = pd.DatetimeIndex(fr.internal_validation["target_time_4h"]).dropna()
        assert iv_times.max() < fold.test_start
        assert not set(fr.internal_validation.index) & set(fr.test.index)


def test_scaler_refuses_internal_validation_and_test_rows() -> None:
    data = synthetic_data()
    fr = build_fold_frames(data.supervised, generate_folds(small_settings())[0], (1, 4))
    TrainOnlyScaler(FEATURES).fit(fr.train)  # ok
    for bad in (fr.internal_validation, fr.test, pd.concat([fr.train, fr.test])):
        with pytest.raises(FitOnNonTrainDataError):
            TrainOnlyScaler(FEATURES).fit(bad)


def test_feature_sets_cannot_contain_targets() -> None:
    data = synthetic_data()
    with pytest.raises(ValueError, match="target"):
        WalkForwardData(
            data.supervised, data.context, {"bad": ["f1", "target_close_4h"]}, [], (1, 4), "x"
        )


def test_shared_inputs_are_not_modified_by_a_fold() -> None:
    data = synthetic_data()
    spec = FrozenModelSpec("xgboost_return", 1, tiny_xgb_params(), "scale_free")
    for fold in generate_folds(small_settings()):
        fit_predict_xgboost(spec, build_fold_frames(data.supervised, fold, (1, 4)), data, 42)
    data.assert_unchanged()
