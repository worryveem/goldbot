"""Diebold-Mariano with segmented Newey-West variance: reference values and edge cases."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from gold_forecast.walk_forward.statistical_tests import (
    diebold_mariano,
    holm_adjust,
    loss_differential,
    newey_west_lrv,
)


def brute_force_lrv(d: np.ndarray, lags: int, segments: np.ndarray) -> float:
    """Independent O(n^2) reference: sum over all pairs in the same segment, |i-j| <= L."""
    u = d - d.mean()
    n = len(d)
    total = 0.0
    for i in range(n):
        for j in range(n):
            k = abs(i - j)
            if k <= lags and segments[i] == segments[j]:
                total += (1 - k / (lags + 1)) * u[i] * u[j]
    return total / n


def test_loss_differential_sign() -> None:
    actual = np.array([10.0, 10.0, 10.0])
    model = np.array([10.5, 9.0, 10.0])  # abs errors 0.5, 1.0, 0
    naive = np.array([11.0, 10.0, 12.0])  # abs errors 1.0, 0.0, 2
    d = loss_differential(actual, model, naive)
    np.testing.assert_allclose(d, [0.5, -1.0, 2.0])  # positive = model better


def test_hand_computed_newey_west() -> None:
    d = np.array([1.0, 2.0, 3.0, 4.0])
    u = d - 2.5  # [-1.5, -0.5, 0.5, 1.5]
    g0 = (u @ u) / 4  # 1.25
    g1 = (u[1:] @ u[:-1]) / 4  # (0.75 - 0.25 + 0.75) / 4 = 0.3125
    expected = g0 + 2 * (1 - 1 / 2) * g1
    assert newey_west_lrv(d, 1) == pytest.approx(expected)
    assert expected == pytest.approx(1.5625)


@pytest.mark.parametrize("lags", [0, 1, 3, 7])
def test_segmented_lrv_matches_brute_force(lags: int) -> None:
    rng = np.random.default_rng(3)
    d = rng.normal(0.1, 1, 60)
    seg = np.repeat(["a", "b", "c"], [25, 5, 30])
    assert newey_west_lrv(d, lags, seg) == pytest.approx(brute_force_lrv(d, lags, seg))
    one = np.zeros(60)
    assert newey_west_lrv(d, lags) == pytest.approx(brute_force_lrv(d, lags, one))


def test_no_covariance_across_fold_boundaries() -> None:
    # fold 1 ends with a run of large values and fold 2 starts with one: treated as one
    # contiguous series this creates a spurious positive autocovariance across the gap
    alt = np.tile([1.0, -1.0], 20)
    d = np.r_[alt, np.full(10, 3.0), np.full(10, 3.0), alt]
    seg = np.repeat([1, 2], 50)
    joined = newey_west_lrv(d, 5)
    split = newey_west_lrv(d, 5, seg)
    assert split < joined
    assert split == pytest.approx(brute_force_lrv(d, 5, seg))


def test_segments_must_be_contiguous() -> None:
    with pytest.raises(ValueError, match="contiguous"):
        newey_west_lrv(np.arange(6.0), 1, np.array([1, 1, 2, 2, 1, 1]))


def test_lag_zero_equals_classic_mean_test() -> None:
    rng = np.random.default_rng(1)
    d = rng.normal(0.05, 1.0, 400)
    res = diebold_mariano(d, lags=0, horizon=1, min_samples=10, distribution="normal")
    expected_stat = d.mean() / (d.std(ddof=0) / np.sqrt(len(d)))
    assert res.statistic == pytest.approx(expected_stat)
    assert res.p_value == pytest.approx(stats.norm.sf(expected_stat))


def test_hac_handles_serial_correlation() -> None:
    """MA(3) differential (like overlapping 4h errors): HAC variance near the true LRV."""
    rng = np.random.default_rng(7)
    e = rng.normal(size=200_003)
    d = e[3:] + e[2:-1] + e[1:-2] + e[:-3]  # MA(3), true LRV = (1+1+1+1)^2 = 16
    lrv_hac = newey_west_lrv(d, 24)
    lrv_iid = newey_west_lrv(d, 0)  # = variance = 4
    assert lrv_iid == pytest.approx(4.0, rel=0.03)
    assert lrv_hac == pytest.approx(16.0, rel=0.08)
    # ignoring the dependence would overstate significance by ~2x in the statistic
    res_hac = diebold_mariano(d + 0.02, lags=24, horizon=4)
    res_iid = diebold_mariano(d + 0.02, lags=0, horizon=4)
    assert res_iid.statistic > 1.8 * res_hac.statistic


def test_direction_and_p_value() -> None:
    rng = np.random.default_rng(0)
    better = diebold_mariano(rng.normal(0.5, 1, 500), lags=4, horizon=4)
    worse = diebold_mariano(rng.normal(-0.5, 1, 500), lags=4, horizon=4)
    assert better.valid and better.statistic > 0 and better.p_value < 0.001
    assert worse.valid and worse.statistic < 0 and worse.p_value > 0.999
    assert better.significant(0.05) and not worse.significant(0.05)
    t_p = stats.t.sf(better.statistic, df=499)
    assert better.p_value == pytest.approx(t_p)


def test_zero_variance_and_identical_forecasts() -> None:
    same = diebold_mariano(np.zeros(200), lags=4, horizon=4)
    assert not same.valid and same.reason == "identical_forecasts" and same.p_value is None
    const = diebold_mariano(np.full(200, 0.3), lags=4, horizon=4)
    assert not const.valid and const.reason == "zero_variance"


def test_insufficient_samples() -> None:
    res = diebold_mariano(
        np.random.default_rng(0).normal(size=50), lags=4, horizon=4, min_samples=100
    )
    assert not res.valid and res.reason == "insufficient_samples"
    assert not diebold_mariano(np.array([]), lags=4, horizon=4).valid


def test_hln_auxiliary_is_reported() -> None:
    d = np.random.default_rng(2).normal(0.1, 1, 300)
    res = diebold_mariano(d, lags=24, horizon=4)
    factor = np.sqrt((300 + 1 - 8 + 4 * 3 / 300) / 300)
    assert res.hln_statistic == pytest.approx(res.statistic * factor)


def test_holm_adjustment() -> None:
    adj = holm_adjust({"a": 0.01, "b": 0.04, "c": 0.03, "d": None})
    assert adj["a"] == pytest.approx(0.03)
    assert adj["c"] == pytest.approx(0.06)
    assert adj["b"] == pytest.approx(0.06)  # monotone step-down
    assert adj["d"] is None
