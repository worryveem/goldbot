"""Diebold-Mariano test with a segmented Newey-West (HAC) long-run variance.

Loss differential (absolute-error loss), aligned on the same prediction origins::

    d_t = |e_naive_t| - |e_model_t|,   e = actual_close - predicted_close

``mean(d) > 0``: the model has a lower mean absolute error than the naive forecast.
One-sided hypotheses (pre-registered): ``H0: E[d_t] <= 0`` vs ``H1: E[d_t] > 0``.

Statistic::

    DM = mean(d) / sqrt(LRV / T)

``LRV`` is the Newey-West estimator with Bartlett weights ``w_k = 1 - k / (L + 1)``::

    LRV = gamma_0 + 2 * sum_{k=1..L} w_k * gamma_k
    gamma_k = (1 / T) * sum_s sum_{t, t+k in segment s} (d_t - mean(d)) (d_{t+k} - mean(d))

**Segments** (``segment`` labels, e.g. the fold id): products are formed only between two
observations of the same contiguous segment, so the months that separate two fold test
windows never create a spurious covariance. With one segment this is the textbook
Newey-West estimator (lags counted in observations). Each segment's contribution is a
Bartlett-weighted quadratic form, so ``LRV >= 0``. Errors of an ``h``-step forecast are
MA(h-1) under optimality, and overlapping 4h windows are serially correlated, hence the
pre-registered rule ``L >= h - 1`` (``L = 24`` in ``walk_forward.yaml``).

p-value: Student t with ``T - 1`` degrees of freedom (the normal p-value is reported as
well). The Harvey-Leybourne-Newbold factor
``sqrt((T + 1 - 2h + h(h-1)/T) / T)`` is reported as an auxiliary statistic only (it was
derived for the rectangular ``h - 1`` lag estimator and is ~1 for thousands of samples).

Invalid situations return ``valid=False`` with a reason instead of a number:
fewer than ``min_samples`` observations, identical forecasts (all ``d_t = 0``), or a
non-positive long-run variance. A plain t-test of independent samples is never used.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

VARIANCE_EPS = 1e-18


@dataclass(frozen=True)
class DMResult:
    """Outcome of one Diebold-Mariano test."""

    valid: bool
    reason: str
    n: int
    n_segments: int
    lags: int
    horizon: int
    mean_loss_differential: float | None = None
    long_run_variance: float | None = None
    statistic: float | None = None
    p_value: float | None = None
    p_value_normal: float | None = None
    hln_statistic: float | None = None
    hln_p_value: float | None = None
    distribution: str = "student_t"
    alternative: str = "model_better_than_naive"

    def significant(self, alpha: float) -> bool:
        """``valid`` and ``p_value < alpha`` (strict)."""
        return bool(self.valid and self.p_value is not None and self.p_value < alpha)

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready."""
        return asdict(self)


def loss_differential(
    actual: npt.ArrayLike, pred_model: npt.ArrayLike, pred_naive: npt.ArrayLike
) -> np.ndarray:
    """``|actual - naive| - |actual - model|`` (positive = model more accurate)."""
    a = np.asarray(actual, dtype="float64")
    m = np.asarray(pred_model, dtype="float64")
    n = np.asarray(pred_naive, dtype="float64")
    if not (a.shape == m.shape == n.shape) or a.ndim != 1:
        raise ValueError("actual, model and naive predictions must be aligned 1-D arrays")
    if not (np.isfinite(a).all() and np.isfinite(m).all() and np.isfinite(n).all()):
        raise ValueError("Non-finite values in the forecasts or actuals")
    return np.abs(a - n) - np.abs(a - m)


def _segment_slices(segments: npt.ArrayLike | None, n: int) -> list[slice]:
    """Contiguous runs of equal labels (each label must form one run)."""
    if segments is None:
        return [slice(0, n)]
    labels = np.asarray(segments)
    if len(labels) != n:
        raise ValueError("segments must have one label per observation")
    if n == 0:
        return []
    change = np.flatnonzero(labels[1:] != labels[:-1]) + 1
    starts = np.concatenate([[0], change])
    ends = np.concatenate([change, [n]])
    run_labels = labels[starts]
    if len(set(run_labels.tolist())) != len(run_labels):
        raise ValueError("Each segment must be one contiguous run (sort by fold, then time)")
    return [slice(int(s), int(e)) for s, e in zip(starts, ends, strict=True)]


def newey_west_lrv(d: npt.ArrayLike, lags: int, segments: npt.ArrayLike | None = None) -> float:
    """Segmented Bartlett long-run variance of ``d`` around its pooled mean."""
    x = np.asarray(d, dtype="float64")
    if x.ndim != 1 or len(x) == 0:
        raise ValueError("d must be a non-empty 1-D array")
    if lags < 0:
        raise ValueError("lags must be >= 0")
    t = len(x)
    u = x - x.mean()
    total = float(u @ u)
    for sl in _segment_slices(segments, t):
        seg = u[sl]
        for k in range(1, min(lags, len(seg) - 1) + 1):
            weight = 1.0 - k / (lags + 1.0)
            total += 2.0 * weight * float(seg[k:] @ seg[:-k])
    return total / t


def diebold_mariano(
    d: npt.ArrayLike,
    *,
    lags: int,
    horizon: int,
    segments: npt.ArrayLike | None = None,
    min_samples: int = 100,
    distribution: str = "student_t",
) -> DMResult:
    """One-sided DM test of ``H1: E[d] > 0`` (model more accurate than naive)."""
    from scipy import stats

    if distribution not in ("student_t", "normal"):
        raise ValueError("distribution must be student_t or normal")
    x = np.asarray(d, dtype="float64")
    n = int(len(x))
    n_seg = len(_segment_slices(segments, n)) if n else 0
    base = {"n": n, "n_segments": n_seg, "lags": int(lags), "horizon": int(horizon)}
    base["distribution"] = distribution
    if n and not np.isfinite(x).all():
        raise ValueError("Loss differential contains NaN/Inf")
    if n < max(min_samples, 2):
        return DMResult(valid=False, reason="insufficient_samples", **base)
    mean_d = float(x.mean())
    if np.all(x == x[0]):
        reason = "identical_forecasts" if x[0] == 0 else "zero_variance"
        return DMResult(valid=False, reason=reason, mean_loss_differential=mean_d, **base)
    lrv = newey_west_lrv(x, lags, segments)
    scale = max(float(np.mean(x**2)), 1.0) * VARIANCE_EPS
    if not np.isfinite(lrv) or lrv <= scale:
        return DMResult(
            valid=False,
            reason="non_positive_long_run_variance",
            mean_loss_differential=mean_d,
            long_run_variance=float(lrv),
            **base,
        )
    stat = mean_d / np.sqrt(lrv / n)
    p_normal = float(stats.norm.sf(stat))
    p_t = float(stats.t.sf(stat, df=n - 1))
    h = int(horizon)
    hln_factor_sq = (n + 1 - 2 * h + h * (h - 1) / n) / n
    hln_stat = float(stat * np.sqrt(hln_factor_sq)) if hln_factor_sq > 0 else None
    hln_p = float(stats.t.sf(hln_stat, df=n - 1)) if hln_stat is not None else None
    return DMResult(
        valid=True,
        reason="ok",
        mean_loss_differential=mean_d,
        long_run_variance=float(lrv),
        statistic=float(stat),
        p_value=p_t if distribution == "student_t" else p_normal,
        p_value_normal=p_normal,
        hln_statistic=hln_stat,
        hln_p_value=hln_p,
        **base,
    )


def holm_adjust(p_values: dict[str, float | None]) -> dict[str, float | None]:
    """Holm step-down adjusted p-values (``None`` entries are left out and stay ``None``)."""
    valid = sorted((p, k) for k, p in p_values.items() if p is not None)
    m = len(valid)
    out: dict[str, float | None] = {k: None for k in p_values}
    running = 0.0
    for i, (p, k) in enumerate(valid):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = running
    return out
