"""Metrics, comparison, selection and volatility regimes (hand-computed SYNTHETIC values)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.evaluation.compare import (
    assign_regime,
    compare_models,
    comparison_markdown,
    error_by_regime,
    select_best_by_mae,
    volatility_thresholds,
)
from gold_forecast.evaluation.metrics import (
    direction,
    directional_accuracy,
    directional_metrics,
    evaluate_forecast,
    mae,
    mae_improvement,
    mape,
    return_metrics,
    rmse,
)


def test_mae_rmse_mape_known_values() -> None:
    y, p = [100.0, 102.0, 98.0], [101.0, 100.0, 98.0]
    assert mae(y, p) == pytest.approx(1.0)
    assert rmse(y, p) == pytest.approx(np.sqrt(5 / 3))
    assert mape(y, p) == pytest.approx((1 / 100 + 2 / 102) / 3 * 100)
    out = evaluate_forecast(y, p)
    assert out["n"] == 3 and out["mae"] == pytest.approx(1.0)


def test_metrics_refuse_nan_empty_and_mismatched() -> None:
    with pytest.raises(ValueError):
        mae([1.0, np.nan], [1.0, 2.0])
    with pytest.raises(ValueError):
        mae([], [])
    with pytest.raises(ValueError):
        rmse([1.0, 2.0], [1.0])
    with pytest.raises(ValueError):
        mape([0.0, 1.0], [1.0, 1.0])


def test_direction_zero_and_tolerance() -> None:
    np.testing.assert_array_equal(direction([0.5, -0.5, 0.0]), [1, -1, 0])
    np.testing.assert_array_equal(direction([0.5, -0.5, 0.0], 0.5), [0, 0, 0])


def test_directional_accuracy_handles_flat_actual_and_no_call() -> None:
    current = np.full(6, 100.0)
    actual = np.array([101, 99, 101, 100, 99, 101.0])  # row 3: flat actual -> excluded
    pred = np.array([102, 98, 99, 101, 100, 100.0])  # rows 4, 5: no call (pred change 0)
    m = directional_metrics(current, actual, pred)
    assert m["n_flat_actual"] == 1
    assert m["n_no_call"] == 2
    assert m["n_evaluated"] == 3  # rows 0, 1, 2
    assert m["directional_accuracy"] == pytest.approx(2 / 3)
    assert m["coverage"] == pytest.approx(3 / 5)
    # up: predicted up on rows 0 (and 3, flat -> ignored); actual up rows 0, 2, 5
    assert m["precision_up"] == pytest.approx(1.0)
    assert m["recall_up"] == pytest.approx(1 / 3)  # no-call row 5 counts as a miss
    assert m["precision_down"] == pytest.approx(1 / 2)
    assert m["recall_down"] == pytest.approx(1 / 2)
    assert directional_accuracy(current, actual, pred) == pytest.approx(2 / 3)


def test_flat_prediction_is_never_counted_as_up() -> None:
    current = np.full(3, 100.0)
    actual = np.array([101.0, 102.0, 103.0])
    assert directional_accuracy(current, actual, current) is None


def test_mae_improvement() -> None:
    assert mae_improvement(2.0, 1.5) == pytest.approx(25.0)
    assert mae_improvement(2.0, 2.5) == pytest.approx(-25.0)
    assert mae_improvement(2.0, 2.0) == 0.0
    assert mae_improvement(0.0, 1.0) is None  # division by zero is undefined, not inf
    with pytest.raises(ValueError):
        mae_improvement(-1.0, 1.0)


def test_return_metrics() -> None:
    out = return_metrics([0.001, -0.002], [0.0, 0.0])
    assert out["return_mae"] == pytest.approx(0.0015)


def _pred(model: str, objective: str, horizon: int, preds: list[float], split="validation"):
    origin = pd.date_range("2024-01-08 01:00", periods=4, freq="1h", tz="UTC")
    current = np.array([100.0, 101.0, 102.0, 101.0])
    actual = np.array([101.0, 102.0, 101.0, 101.5])
    p = np.asarray(preds, dtype=float)
    return pd.DataFrame(
        {
            "prediction_origin": origin,
            "target_time": origin + pd.Timedelta(hours=horizon),
            "horizon": horizon,
            "current_close": current,
            "actual_close": actual,
            "predicted_close": p,
            "actual_return": actual / current - 1,
            "predicted_return": p / current - 1,
            "error": p - actual,
            "absolute_error": np.abs(p - actual),
            "model_name": model,
            "objective": objective,
            "split": split,
        }
    )


def test_compare_models_improvement_and_na_direction() -> None:
    naive = _pred("naive_1h", "persistence", 1, [100.0, 101.0, 102.0, 101.0])
    xgb = _pred("xgb_return_1h", "future_return", 1, [100.5, 101.5, 101.5, 101.2])
    cmp = compare_models([naive, xgb])
    by = cmp.set_index("model_name")
    assert by.loc["naive_1h", "improvement_vs_baseline_pct"] == 0.0
    assert pd.isna(by.loc["naive_1h", "directional_accuracy"])  # N/A (NaN in the table)
    base = 0.875  # (1 + 1 + 1 + 0.5) / 4
    assert by.loc["naive_1h", "mae"] == pytest.approx(base)
    expected = (base - mae(xgb["actual_close"], xgb["predicted_close"])) / base * 100
    assert by.loc["xgb_return_1h", "improvement_vs_baseline_pct"] == pytest.approx(expected)
    md = comparison_markdown(cmp)
    assert "N/A" in md and "+" in md


def test_compare_models_requires_same_samples() -> None:
    naive = _pred("naive_1h", "persistence", 1, [100.0, 101.0, 102.0, 101.0])
    xgb = _pred("xgb_return_1h", "future_return", 1, [100.5, 101.5, 101.5, 101.2]).iloc[1:]
    with pytest.raises(ValueError, match="same samples"):
        compare_models([naive, xgb])


def test_horizons_are_reported_separately() -> None:
    frames = [
        _pred("naive_1h", "persistence", 1, [100.0, 101.0, 102.0, 101.0]),
        _pred("naive_4h", "persistence", 4, [100.0, 101.0, 102.0, 101.0]),
    ]
    assert sorted(compare_models(frames)["horizon"]) == [1, 4]


def test_selection_uses_validation_only() -> None:
    naive = _pred("naive_1h", "persistence", 1, [100.0, 101.0, 102.0, 101.0])
    xgb = _pred("xgb_direct_1h", "direct_close", 1, [101.0, 102.0, 101.0, 101.5])  # perfect
    sel = select_best_by_mae(compare_models([naive, xgb]))
    assert sel[1]["best_model"] == "xgb_direct_1h"
    test_cmp = compare_models([_pred("naive_1h", "persistence", 1, [1, 2, 3, 4.0], "test")])
    with pytest.raises(ValueError, match="validation"):
        select_best_by_mae(test_cmp)


def test_volatility_regimes_from_train_thresholds() -> None:
    train = pd.Series(np.arange(1.0, 10.0))
    t = volatility_thresholds(train, (1 / 3, 2 / 3))
    assert t == pytest.approx([train.quantile(1 / 3), train.quantile(2 / 3)])
    labels = assign_regime(pd.Series([0.0, 4.0, 100.0, np.nan]), t)
    assert labels.tolist() == ["low", "medium", "high", "unknown"]
    naive = _pred("naive_1h", "persistence", 1, [100.0, 101.0, 102.0, 101.0])
    regime = pd.Series(["low", "low", "high", "medium"], index=naive["prediction_origin"])
    table = error_by_regime([naive], regime)
    assert set(table["regime"]) == {"low", "medium", "high"}
    assert table.set_index("regime").loc["low", "n"] == 2
