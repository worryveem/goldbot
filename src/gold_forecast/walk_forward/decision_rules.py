"""Pre-registered decision gate: PASS / FAIL / INCONCLUSIVE for the primary candidate.

Evaluated **only** for the primary candidate at the primary horizon (chosen from existing
validation results before the run). Secondary models never replace it.

INCONCLUSIVE (no statement about forecasting ability, no optimization) when:
    - the experiment is incomplete (a scheduled fold was not attempted for the primary);
    - a scheduled fold failed for a technical reason (re-run with ``--resume``);
    - fewer than ``minimum_valid_folds`` valid folds;
    - the Diebold-Mariano test is invalid (too few samples, zero variance);
    - the pooled improvement is undefined (naive MAE = 0).

Otherwise PASS iff all three hold, else FAIL:
    1. ``wins / valid_folds >= minimum_fold_win_rate`` (exact fraction, no rounding);
    2. pooled one-sided DM p-value ``< maximum_p_value``;
    3. pooled MAE improvement ``> 0`` (when required).

PASS only allows the controlled optimization step; it never deploys a model, changes the
dashboard selection or claims a profitable trading strategy.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from gold_forecast.walk_forward.config import DecisionRuleSettings
from gold_forecast.walk_forward.metrics import meets_win_rate


class DecisionStatus(StrEnum):
    """Outcome of the decision gate."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class CandidateEvidence:
    """Everything the gate needs about the primary candidate."""

    model_name: str
    horizon: int
    scheduled_folds: int
    attempted_folds: int
    technical_failures: int
    valid_folds: int
    winning_folds: int
    pooled_improvement_pct: float | None
    dm_valid: bool
    dm_p_value: float | None
    dm_reason: str = "ok"
    unavailable_folds: int = 0


@dataclass(frozen=True)
class Condition:
    """One rule with its observed value and outcome."""

    name: str
    observed: Any
    threshold: Any
    passed: bool


@dataclass(frozen=True)
class Decision:
    """Gate result (written to ``decision.json``)."""

    status: DecisionStatus
    model_name: str
    horizon: int
    conditions: list[Condition] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    optimization_allowed: bool = False

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready."""
        data = asdict(self)
        data["status"] = str(self.status)
        return data


def evaluate_decision(rules: DecisionRuleSettings, ev: CandidateEvidence) -> Decision:
    """Apply the locked rules (see module docstring) without any adjustment."""
    reasons: list[str] = []
    win_ok = meets_win_rate(ev.winning_folds, ev.valid_folds, rules.minimum_fold_win_rate)
    p_ok = bool(ev.dm_valid and ev.dm_p_value is not None and ev.dm_p_value < rules.maximum_p_value)
    imp_ok = ev.pooled_improvement_pct is not None and ev.pooled_improvement_pct > 0
    conditions = [
        Condition(
            "fold_win_rate",
            f"{ev.winning_folds}/{ev.valid_folds}",
            f">= {rules.minimum_fold_win_rate:.2f}",
            win_ok,
        ),
        Condition("dm_p_value", ev.dm_p_value, f"< {rules.maximum_p_value}", p_ok),
        Condition(
            "pooled_mae_improvement_pct",
            ev.pooled_improvement_pct,
            "> 0" if rules.require_positive_mae_improvement else "not required",
            imp_ok or not rules.require_positive_mae_improvement,
        ),
    ]
    if ev.horizon != rules.primary_horizon:
        reasons.append(f"primary horizon is {rules.primary_horizon}h, evidence is {ev.horizon}h")
    if ev.attempted_folds < ev.scheduled_folds - ev.unavailable_folds:
        reasons.append(
            f"experiment incomplete: {ev.attempted_folds} of "
            f"{ev.scheduled_folds - ev.unavailable_folds} available folds attempted"
        )
    if ev.technical_failures:
        reasons.append(f"{ev.technical_failures} fold(s) failed for technical reasons")
    if ev.valid_folds < rules.minimum_valid_folds:
        reasons.append(f"only {ev.valid_folds} valid folds (< {rules.minimum_valid_folds})")
    if not ev.dm_valid:
        reasons.append(f"Diebold-Mariano test invalid ({ev.dm_reason})")
    if ev.pooled_improvement_pct is None:
        reasons.append("pooled MAE improvement undefined")
    if reasons:
        return Decision(DecisionStatus.INCONCLUSIVE, ev.model_name, ev.horizon, conditions, reasons)
    passed = all(c.passed for c in conditions)
    if passed:
        return Decision(
            DecisionStatus.PASS,
            ev.model_name,
            ev.horizon,
            conditions,
            ["all pre-registered conditions hold"],
            optimization_allowed=True,
        )
    failed = [c.name for c in conditions if not c.passed]
    return Decision(
        DecisionStatus.FAIL,
        ev.model_name,
        ev.horizon,
        conditions,
        [f"condition(s) not met: {', '.join(failed)}"],
    )
