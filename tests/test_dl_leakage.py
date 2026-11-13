"""Look-ahead and leakage checks for the sequence pipeline and the fair comparison."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fakes import make_dl_settings
from gold_forecast.data.dataset import read_frame
from gold_forecast.evaluation.compare_dl import common_samples, compare_on_common_samples
from gold_forecast.models.deep_learning.dataset import SequenceContext, SequencePreprocessor
from gold_forecast.models.inputs import feature_columns_for, load_schema, load_split


@pytest.fixture(scope="module")
def setup(synthetic_project):
    from gold_forecast.models.deep_learning.pipeline import feature_lists

    settings = make_dl_settings(synthetic_project)
    schema = load_schema(settings.base)
    features, nullable = feature_lists(settings, schema)
    raw = read_frame(settings.base.dataset_paths()["features"])
    train = load_split(settings.base, "train")
    pre = SequencePreprocessor.fit(train, features, nullable)
    return settings, schema, features, nullable, raw, train, pre


def test_window_at_t_unchanged_when_future_bars_are_added(setup) -> None:
    settings, _, features, nullable, raw, _, pre = setup
    length = 8
    t_pos = len(raw) // 2
    t = raw.index[t_pos]

    def window_at_t(frame: pd.DataFrame) -> tuple[np.ndarray, bool]:
        ctx = SequenceContext.build(
            frame, features, nullable, settings.base.gap_rules, settings.allowed_gap_categories
        )
        pos = ctx.index.get_loc(t)
        valid, _ = ctx.validity(length)
        matrix = pre.transform(ctx.frame)
        return matrix[pos - length + 1 : pos + 1], bool(valid[pos])

    truncated, valid_t = window_at_t(raw.loc[:t])  # data only up to T
    full, valid_f = window_at_t(raw)  # data after T added
    assert valid_t == valid_f
    np.testing.assert_array_equal(truncated, full)
    # and the window really is the bars up to T, not after
    future_row = pre.transform(raw.iloc[[t_pos + 1]])
    assert not any(np.array_equal(future_row[0], r) for r in full)


def test_feature_set_contains_no_target_or_metadata(setup) -> None:
    _, schema, features, nullable, _, _, pre = setup
    forbidden = set(schema.target_columns + schema.target_metadata_columns)
    assert not forbidden & set(features)
    assert not [c for c in pre.input_columns if c.startswith(("target_", "use_", "split"))]
    assert features == feature_columns_for(schema, "scale_free")


def test_scaler_statistics_ignore_later_rows(setup) -> None:
    settings, _, features, nullable, raw, train, pre = setup
    valid = load_split(settings.base, "validation")
    # the context covers validation bars too, yet the statistics come from train rows only
    assert pre.fitted_on["last_index"] == str(train.index.max())
    shifted = valid.copy()
    shifted[features] = shifted[features] * 1000.0
    np.testing.assert_array_equal(
        pre.transform(train), SequencePreprocessor.fit(train, features, nullable).transform(train)
    )
    assert np.abs(pre.transform(shifted)).max() > np.abs(pre.transform(valid)).max()


def _frame(name: str, origins: list[int], actual: float = 2000.0) -> pd.DataFrame:
    base = pd.Timestamp("2024-01-08 10:00", tz="UTC")
    o = pd.DatetimeIndex([base + pd.Timedelta(hours=k) for k in origins])
    n = len(o)
    pred = np.full(n, actual + 1.0)
    return pd.DataFrame(
        {
            "prediction_origin": o,
            "target_time": o + pd.Timedelta(hours=1),
            "horizon": 1,
            "current_close": np.full(n, actual - 1.0),
            "actual_close": np.full(n, actual),
            "predicted_close": pred,
            "actual_return": np.full(n, 1 / (actual - 1)),
            "predicted_return": pred / (actual - 1) - 1,
            "error": pred - actual,
            "absolute_error": np.abs(pred - actual),
            "model_name": name,
            "objective": "future_return",
            "split": "validation",
        }
    )


def test_comparison_uses_sample_intersection() -> None:
    dl = {"lstm_1h": _frame("lstm_1h", [0, 1, 2, 3, 4]), "gru_1h": _frame("gru_1h", [2, 3, 4, 5])}
    refs = {"xgb_return_1h": _frame("xgb_return_1h", list(range(10)))}
    cmp, preds, report = compare_on_common_samples(dl, refs)
    assert report[1]["n_common"] == 3 and set(cmp["n"]) == {3}
    assert report[1]["n_own"]["xgb_return_1h"] == 10
    assert {p["model_name"].iloc[0] for p in preds} >= {"naive_1h", "lstm_1h", "gru_1h"}
    naive = cmp[cmp["model_name"] == "naive_1h"].iloc[0]
    assert naive["mae"] == pytest.approx(1.0) and naive["improvement_vs_baseline_pct"] == 0


def test_comparison_refuses_disagreeing_actuals() -> None:
    a = _frame("lstm_1h", [0, 1, 2])
    b = _frame("gru_1h", [0, 1, 2], actual=2001.0)
    with pytest.raises(ValueError, match="disagrees"):
        common_samples({"lstm_1h": a, "gru_1h": b})
