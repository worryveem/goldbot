"""Walk-forward metrics: naive, MAE, improvement, win rate, correlation, pooled vs averaged."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.walk_forward.metrics import (
    align_with_naive,
    correlation,
    fold_win_rate,
    meets_win_rate,
    sample_metrics,
)


def _pred(origins, actual, predicted, current, name="m_4h", horizon=4) -> pd.DataFrame:
    origins = pd.DatetimeIndex(origins, tz="UTC")
    actual, predicted, current = map(lambda a: np.asarray(a, float), (actual, predicted, current))
    return pd.DataFrame(
        {
            "prediction_origin": origins,
            "target_time": origins + pd.Timedelta(hours=horizon),
            "horizon": horizon,
            "current_close": current,
            "actual_close": actual,
            "predicted_close": predicted,
            "actual_return": actual / current - 1,
            "predicted_return": predicted / current - 1,
            "model_name": name,
        }
    )


ORIGINS = pd.date_range("2022-01-03 01:00", periods=4, freq="h")


def test_naive_mae_and_improvement() -> None:
    current = [100, 100, 100, 100]
    actual = [101, 99, 102, 100]
    model = _pred(ORIGINS, actual, [100.5, 99.5, 101, 100], current)
    naive = _pred(ORIGINS, actual, current, current, name="naive_4h")
    al = align_with_naive(model, naive, "fold_01")
    m = sample_metrics(al, min_corr_samples=3)
    assert m["naive_mae"] == pytest.approx((1 + 1 + 2 + 0) / 4)
    assert m["mae"] == pytest.approx((0.5 + 0.5 + 1 + 0) / 4)
    assert m["improvement_pct"] == pytest.approx((1.0 - 0.5) / 1.0 * 100)
    assert m["win"] is True
    np.testing.assert_allclose(al["loss_differential"], [0.5, 0.5, 1.0, 0.0])


def test_improvement_undefined_when_naive_mae_is_zero() -> None:
    current = [100.0] * 4
    model = _pred(ORIGINS, current, [100.1] * 4, current)
    naive = _pred(ORIGINS, current, current, current, name="naive_4h")
    m = sample_metrics(align_with_naive(model, naive, "f"), min_corr_samples=3)
    assert m["improvement_pct"] is None and m["win"] is False


def test_tie_is_not_a_win() -> None:
    current = [100.0] * 4
    actual = [101.0, 99.0, 101.0, 99.0]
    model = _pred(ORIGINS, actual, [102.0, 98.0, 100.0, 100.0], current)  # abs errors all 1
    naive = _pred(ORIGINS, actual, current, current, name="naive_4h")  # abs errors all 1
    m = sample_metrics(align_with_naive(model, naive, "f"), 3)
    assert m["mae"] == m["naive_mae"] == pytest.approx(1.0)
    assert m["win"] is False and m["improvement_pct"] == pytest.approx(0.0)


def test_alignment_rejects_mismatched_samples() -> None:
    current = [100.0] * 4
    model = _pred(ORIGINS, [101] * 4, [100.2] * 4, current)
    naive = _pred(ORIGINS, [102] * 4, current, current, name="naive_4h")  # other actuals
    with pytest.raises(ValueError, match="actual_close"):
        align_with_naive(model, naive, "f")
    naive_short = _pred(ORIGINS[:2], [101] * 2, [100] * 2, [100] * 2, name="naive_4h")
    with pytest.raises(ValueError, match="no naive"):
        align_with_naive(model, naive_short, "f")


def test_fold_win_rate_and_exact_threshold() -> None:
    wr = fold_win_rate([True, False, True, True])
    assert wr == {
        "valid_folds": 4,
        "winning_folds": 3,
        "win_rate": 0.75,
        "win_rate_fraction": "3/4",
    }
    assert meets_win_rate(10, 14, 0.70)  # 71.4 %
    assert meets_win_rate(7, 10, 0.70)  # exactly 70 %
    assert not meets_win_rate(9, 13, 0.70)  # 69.2 % is never rounded up
    assert not meets_win_rate(699, 1000, 0.70)
    assert not meets_win_rate(0, 0, 0.70)


def test_pearson_matches_numpy_and_guards() -> None:
    rng = np.random.default_rng(0)
    x, y = rng.normal(size=200), rng.normal(size=200)
    y = 0.3 * x + y
    r, status = correlation(x, y, "pearson", 30)
    assert status == "ok" and r == pytest.approx(np.corrcoef(x, y)[0, 1])
    assert correlation(x[:10], y[:10], "pearson", 30) == (None, "insufficient_samples")
    assert correlation(np.zeros(100), y[:100], "pearson", 30) == (None, "zero_variance")
    rho, _ = correlation(x, y, "spearman", 30)
    assert -1 <= rho <= 1


def test_pooled_mae_is_sample_weighted_not_fold_average() -> None:
    o1 = pd.date_range("2022-01-03 01:00", periods=2, freq="h")
    o2 = pd.date_range("2022-05-02 01:00", periods=6, freq="h")
    f1 = align_with_naive(
        _pred(o1, [102] * 2, [100] * 2, [100] * 2),
        _pred(o1, [102] * 2, [100] * 2, [100] * 2, "naive_4h"),
        "f1",
    )
    f2 = align_with_naive(
        _pred(o2, [101] * 6, [100.5] * 6, [100] * 6),
        _pred(o2, [101] * 6, [100] * 6, [100] * 6, "naive_4h"),
        "f2",
    )
    pooled = sample_metrics(pd.concat([f1, f2]), 3)["mae"]
    avg_of_folds = (2.0 + 0.5) / 2
    assert pooled == pytest.approx((2 * 2 + 6 * 0.5) / 8)
    assert pooled != pytest.approx(avg_of_folds)
