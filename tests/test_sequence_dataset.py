"""Sequence windows: shape, alignment, gap policy, required features, scaling (no torch)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fakes import make_dl_settings
from gold_forecast.data.dataset import read_frame
from gold_forecast.data.preprocessing import FitOnNonTrainDataError
from gold_forecast.data.quality import GapRules
from gold_forecast.models.deep_learning.dataset import (
    GoldSequenceDataset,
    SequenceContext,
    SequencePreprocessor,
    TargetScaler,
    build_dataset,
    select_samples,
    step_categories,
    window_validity,
)
from gold_forecast.models.inputs import InputValidationError, load_schema, load_split
from gold_forecast.models.xgboost_model import ModelSpec

H = pd.Timedelta(hours=1)


@pytest.fixture(scope="module")
def prepared(synthetic_project):
    """Schema, splits, context, preprocessor fitted on train (synthetic data)."""
    from gold_forecast.models.deep_learning.pipeline import feature_lists

    settings = make_dl_settings(synthetic_project)
    schema = load_schema(settings.base)
    features, nullable = feature_lists(settings, schema)
    train = load_split(settings.base, "train")
    valid = load_split(settings.base, "validation")
    raw = read_frame(settings.base.dataset_paths()["features"])
    ctx = SequenceContext.build(
        raw, features, nullable, settings.base.gap_rules, settings.allowed_gap_categories
    )
    pre = SequencePreprocessor.fit(train, features, nullable)
    return settings, features, nullable, train, valid, raw, ctx, pre


# ---------------------------------------------------------------------------
# Window validity (hand-made index)
# ---------------------------------------------------------------------------


def _index(hours: list[int]) -> pd.DatetimeIndex:
    base = pd.Timestamp("2024-01-08 00:00", tz="UTC")  # Monday
    return pd.DatetimeIndex([base + h * H for h in hours])


def test_window_does_not_cross_unclassified_gap() -> None:
    # 10:00 UTC Monday = 05:00 New York: a missing 10:00 bar is not a known closure
    idx = _index([6, 7, 8, 9, 11, 12, 13])
    steps = step_categories(idx, GapRules())
    assert steps[4] == "unclassified"
    valid, reason = window_validity(steps, np.ones(len(idx), bool), 3, ("daily_break", "weekend"))
    assert valid.tolist() == [False, False, True, True, False, False, True]
    assert reason[4] == "unclassified_gap_in_window"
    assert reason[0] == "insufficient_history"


def test_window_may_cross_known_daily_break() -> None:
    # 22:00 UTC in January = 17:00 New York = daily break -> allowed, not filled
    idx = _index([20, 21, 23, 24])
    steps = step_categories(idx, GapRules())
    assert steps[2] == "daily_break"
    valid, _ = window_validity(steps, np.ones(4, bool), 3, ("daily_break", "weekend"))
    assert valid.tolist() == [False, False, True, True]
    strict, reason = window_validity(steps, np.ones(4, bool), 3, ())
    assert not strict.any() and reason[2] == "unclassified_gap_in_window"


def test_window_rejected_when_a_bar_lacks_required_features() -> None:
    idx = _index(list(range(6)))
    complete = np.array([True, True, False, True, True, True])
    valid, reason = window_validity(step_categories(idx, GapRules()), complete, 3, ())
    assert valid.tolist() == [False, False, False, False, False, True]
    assert reason[3] == "incomplete_features_in_window"


# ---------------------------------------------------------------------------
# Samples on synthetic processed data
# ---------------------------------------------------------------------------


def test_sequence_shape_and_alignment(prepared) -> None:
    settings, features, nullable, train, _, _, ctx, pre = prepared
    length, h = 8, 4
    samples = select_samples(train, h, "train", ctx, length)
    matrix = pre.transform(ctx.frame)
    col = ModelSpec("future_return", h).target_column
    scaler = TargetScaler.fit(samples.data.target(col), "future_return", col)
    ds = build_dataset(samples, matrix, scaler)
    x, y = ds[0]
    assert x.shape == (length, len(features) + len(nullable))
    xb, yb = ds[np.arange(5)]
    assert xb.shape == (5, length, pre.n_inputs) and yb.shape == (5,)
    for i in (0, len(ds) // 2, len(ds) - 1):
        t = samples.data.index[i]
        window = ctx.window_times(samples.positions[i], length)
        # the window ends exactly at the sample's candle T (no off-by-one) ...
        assert window[-1] == t and len(window) == length
        # ... every bar is known at the prediction origin T + 1h
        assert (window + H <= samples.data.prediction_origin[i]).all()
        np.testing.assert_allclose(ds.inputs(i)[-1], pre.transform(ctx.frame.loc[[t]])[0])
        assert y.dtype == np.float32
        expected = samples.data.frame[col].iloc[i] / scaler.scale
        assert ds.targets[i] == pytest.approx(expected, rel=1e-5)


def test_drop_reasons_are_counted(prepared) -> None:
    _, _, _, train, _, _, ctx, _ = prepared
    rep = select_samples(train, 1, "train", ctx, 8).report
    assert rep["samples"] + rep["dropped"] == rep["labelled_rows"]
    assert rep["dropped"] == sum(rep["dropped_by_reason"].values())


def test_train_targets_do_not_overlap_validation(prepared) -> None:
    _, _, _, train, valid, _, ctx, _ = prepared
    for h in (1, 4):
        tr = select_samples(train, h, "train", ctx, 8)
        va = select_samples(valid, h, "validation", ctx, 8)
        assert tr.data.target_time.max() < va.data.prediction_origin.min()


def test_validation_window_may_use_train_period_history(prepared) -> None:
    _, _, _, _, valid, _, ctx, _ = prepared
    va = select_samples(valid, 1, "validation", ctx, 8)
    starts = [ctx.window_times(p, 8)[0] for p in va.positions[:20]]
    assert min(starts) < valid.index.min()  # context from before the validation period


def test_scaler_fits_on_train_only(prepared) -> None:
    _, features, nullable, train, valid, _, _, _ = prepared
    with pytest.raises(FitOnNonTrainDataError):
        SequencePreprocessor.fit(valid, features, nullable)
    with pytest.raises(FitOnNonTrainDataError):
        SequencePreprocessor.fit(pd.concat([train, valid]), features, nullable)


def test_nullable_features_imputed_with_explicit_indicator(prepared) -> None:
    _, features, nullable, _, _, raw, _, pre = prepared
    assert nullable, "synthetic data should have nullable features (returns across gaps)"
    matrix = pre.transform(raw)
    col = next(c for c in nullable if raw[c].isna().any())  # e.g. return_1h after a gap
    j = features.index(col)
    k = len(features) + pre.nullable_columns.index(col)
    was_nan = raw[col].isna().to_numpy()
    assert (matrix[was_nan, j] == 0).all() and (matrix[was_nan, k] == 1).all()
    assert (matrix[~was_nan, k] == 0).all()


def test_preprocessor_roundtrip_and_inputs_untouched(prepared) -> None:
    _, _, _, _, _, raw, _, pre = prepared
    before = raw.copy()
    again = SequencePreprocessor.from_dict(pre.to_dict())
    np.testing.assert_array_equal(again.transform(raw), pre.transform(raw))
    pd.testing.assert_frame_equal(raw, before)


def test_dataset_refuses_non_finite_windows() -> None:
    matrix = np.ones((10, 2), dtype="float32")
    matrix[3, 1] = np.nan
    with pytest.raises(InputValidationError):
        GoldSequenceDataset(matrix, np.array([4, 9]), 3)
    GoldSequenceDataset(matrix, np.array([9]), 3)  # window 7..9 is clean


def test_missing_feature_column_raises(prepared) -> None:
    _, features, nullable, _, _, raw, _, pre = prepared
    with pytest.raises(InputValidationError):
        pre.transform(raw.drop(columns=[features[0]]))
    with pytest.raises(InputValidationError):
        SequenceContext.build(raw.drop(columns=[features[1]]), features, nullable, GapRules(), ())


def test_target_scaler_inverse_and_return_to_close() -> None:
    scaler = TargetScaler.fit(pd.Series([0.001, -0.002, 0.003]), "future_return", "r")
    assert scaler.center == 0.0
    z = scaler.transform(np.array([0.002]))
    r = scaler.inverse(z)
    assert r[0] == pytest.approx(0.002, rel=1e-6)
    spec = ModelSpec("future_return", 1)
    assert spec.to_close(r, np.array([2000.0]))[0] == pytest.approx(2004.0, rel=1e-6)
    assert spec.to_return(r, np.array([2000.0]))[0] == pytest.approx(0.002, rel=1e-6)
