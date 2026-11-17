"""Conditional optimization gate (Prompt #8, Phase 6).

Optimization is allowed **only** after a valid PASS of the pre-registered walk-forward:

- ``decision.json`` must exist, say ``PASS`` and carry ``optimization_allowed: true``;
- its ``manifest_sha256`` must equal the locked manifest's content hash, and the manifest
  must verify against itself (not edited after locking);
- the experiment state must be ``completed`` (no partial / interrupted run).

FAIL or INCONCLUSIVE -> ``OptimizationGateError`` with the reason; there is no override
flag (``--retrain-after-test`` does not exist here and is not honoured).

When the gate opens, ``build_optimization_plan`` limits the search to the development
period (prediction origins before ``evaluation_end`` / the holdout start, whichever is
earlier), never the final holdout, with at most ``max_trials_per_model`` trials over the
listed parameters, and writes only under ``experiments/<optimization_id>/``. The search
itself is deliberately **not implemented** in Prompt #8: it is to be built only once a
PASS has actually been recorded (``run_optimization`` raises ``NotImplementedError``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.targets import PREDICTION_ORIGIN
from gold_forecast.models.registry import read_json
from gold_forecast.walk_forward.config import WalkForwardSettings

XGB_SEARCH_PARAMETERS: tuple[str, ...] = (
    "max_depth",
    "learning_rate",
    "min_child_weight",
    "subsample",
    "colsample_bytree",
    "reg_alpha",
    "reg_lambda",
)
GRU_SEARCH_PARAMETERS: tuple[str, ...] = (
    "sequence_length",
    "hidden_size",
    "num_layers",
    "dropout",
    "learning_rate",
    "weight_decay",
)


class OptimizationGateError(RuntimeError):
    """Raised when optimization is requested without a valid PASS."""


class HoldoutAccessError(RuntimeError):
    """Raised when optimization data reaches the final holdout / evaluation end."""


def check_optimization_gate(paths: Any) -> dict[str, Any]:
    """Return the PASS decision, or raise ``OptimizationGateError`` with the reason."""
    from gold_forecast.walk_forward.runner import ManifestMismatchError, read_locked_manifest

    decision = read_json(paths.decision)
    if decision is None:
        raise OptimizationGateError(
            f"No decision report for {paths.experiment_id} ({paths.decision}); run "
            "scripts/07_walk_forward.py --run first"
        )
    try:
        manifest = read_locked_manifest(paths)
    except (ManifestMismatchError, Exception) as exc:
        raise OptimizationGateError(f"Manifest cannot be verified: {exc}") from exc
    if decision.get("manifest_sha256") != manifest["content_sha256"]:
        raise OptimizationGateError("decision.json does not belong to the locked manifest")
    state = read_json(paths.state) or {}
    if state.get("status") != "completed":
        raise OptimizationGateError(
            f"Experiment state is {state.get('status')!r}, not 'completed' (failures or "
            "interrupted run): the decision is not final"
        )
    status = decision.get("status")
    if status != "PASS" or not decision.get("optimization_allowed", False):
        reasons = "; ".join(decision.get("reasons") or []) or "no reason recorded"
        raise OptimizationGateError(
            f"Optimization refused: walk-forward decision is {status} ({reasons}). "
            "Pre-registered rule: no hyper-parameter optimization after FAIL or INCONCLUSIVE."
        )
    return decision


@dataclass(frozen=True)
class OptimizationPlan:
    """Scope of a (future) optimization after a PASS."""

    experiment_id: str
    source_experiment_id: str
    development_end: pd.Timestamp
    max_trials_per_model: int
    models: tuple[str, ...]
    parameters: dict[str, tuple[str, ...]] = field(default_factory=dict)
    uses_final_holdout: bool = False

    def development_rows(self, supervised: pd.DataFrame) -> pd.DataFrame:
        """Samples allowed for optimization: prediction origin AND target before the end."""
        origin = pd.DatetimeIndex(supervised[PREDICTION_ORIGIN])
        keep = np.asarray(origin < self.development_end)
        for col in supervised.columns:
            if col.startswith("target_time_"):
                t = pd.DatetimeIndex(supervised[col])
                keep &= np.asarray(t.isna() | (t < self.development_end))
        rows = supervised.loc[keep]
        assert_no_holdout(rows, self.development_end)
        return rows


def assert_no_holdout(frame: pd.DataFrame, development_end: pd.Timestamp) -> None:
    """Raise ``HoldoutAccessError`` if any origin / target time reaches ``development_end``."""
    origin = pd.DatetimeIndex(frame[PREDICTION_ORIGIN])
    if len(origin) and origin.max() >= development_end:
        raise HoldoutAccessError(f"optimization rows reach {origin.max()} >= {development_end}")
    for col in frame.columns:
        if col.startswith("target_time_"):
            t = pd.DatetimeIndex(frame[col]).dropna()
            if len(t) and t.max() >= development_end:
                raise HoldoutAccessError(f"{col} reaches {t.max()} >= {development_end}")


def build_optimization_plan(
    settings: WalkForwardSettings, decision: dict[str, Any]
) -> OptimizationPlan:
    """Plan after a PASS (``decision`` must come from ``check_optimization_gate``)."""
    if decision.get("status") != "PASS":
        raise OptimizationGateError("An optimization plan requires a PASS decision")
    if settings.optimization.use_final_holdout:
        raise HoldoutAccessError("optimization.use_final_holdout must be false")
    end = settings.evaluation_end
    if settings.holdout_start is not None:
        end = min(end, settings.holdout_start)
    models = tuple(m for m in ("xgboost_return", "gru") if m in settings.models)
    params = {"xgboost_return": XGB_SEARCH_PARAMETERS, "gru": GRU_SEARCH_PARAMETERS}
    return OptimizationPlan(
        experiment_id=settings.optimization.experiment_id,
        source_experiment_id=settings.experiment_id,
        development_end=end,
        max_trials_per_model=settings.optimization.max_trials_per_model,
        models=models,
        parameters={m: params[m] for m in models},
    )


def run_optimization(plan: OptimizationPlan) -> None:
    """Deliberately not implemented before a PASS has been recorded (see module docstring)."""
    raise NotImplementedError(
        "Conditional optimization is only built after a recorded PASS of the walk-forward "
        f"experiment {plan.source_experiment_id}. Implement a nested time-series search on "
        f"origins < {plan.development_end} (max {plan.max_trials_per_model} trials per model), "
        "writing only to artifacts/walk_forward/experiments/"
        f"{plan.experiment_id}/, then evaluate once on a genuinely unused period."
    )
