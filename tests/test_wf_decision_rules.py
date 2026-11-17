"""Pre-registered decision gate: PASS, FAIL and INCONCLUSIVE."""

from __future__ import annotations

from dataclasses import replace

import pytest

from gold_forecast.walk_forward.config import DecisionRuleSettings
from gold_forecast.walk_forward.decision_rules import (
    CandidateEvidence,
    DecisionStatus,
    evaluate_decision,
)

RULES = DecisionRuleSettings()
GOOD = CandidateEvidence(
    model_name="gru_4h",
    horizon=4,
    scheduled_folds=14,
    attempted_folds=14,
    technical_failures=0,
    valid_folds=14,
    winning_folds=10,
    pooled_improvement_pct=0.4,
    dm_valid=True,
    dm_p_value=0.01,
)


def test_pass_when_all_conditions_hold() -> None:
    d = evaluate_decision(RULES, GOOD)
    assert d.status == DecisionStatus.PASS
    assert d.optimization_allowed
    assert all(c.passed for c in d.conditions)


@pytest.mark.parametrize(
    "change",
    [
        {"winning_folds": 9},  # 9/14 = 64 %
        {"dm_p_value": 0.05},  # strict p < 0.05
        {"dm_p_value": 0.2},
        {"pooled_improvement_pct": 0.0},
        {"pooled_improvement_pct": -0.1},
    ],
)
def test_fail_when_any_condition_fails(change: dict) -> None:
    d = evaluate_decision(RULES, replace(GOOD, **change))
    assert d.status == DecisionStatus.FAIL
    assert not d.optimization_allowed


def test_win_rate_is_not_rounded_up() -> None:
    ev = replace(GOOD, valid_folds=13, winning_folds=9, scheduled_folds=13, attempted_folds=13)
    assert evaluate_decision(RULES, ev).status == DecisionStatus.FAIL  # 69.2 %


@pytest.mark.parametrize(
    "change",
    [
        {"valid_folds": 9, "winning_folds": 9},  # < 10 valid folds
        {"technical_failures": 1},
        {"attempted_folds": 12},  # incomplete experiment
        {"dm_valid": False, "dm_p_value": None, "dm_reason": "zero_variance"},
        {"pooled_improvement_pct": None},
    ],
)
def test_inconclusive(change: dict) -> None:
    d = evaluate_decision(RULES, replace(GOOD, **change))
    assert d.status == DecisionStatus.INCONCLUSIVE
    assert not d.optimization_allowed
    assert d.reasons


def test_unavailable_folds_do_not_make_experiment_incomplete() -> None:
    ev = replace(
        GOOD,
        scheduled_folds=14,
        unavailable_folds=2,
        attempted_folds=12,
        valid_folds=12,
        winning_folds=9,
    )
    assert evaluate_decision(RULES, ev).status == DecisionStatus.PASS


def test_decision_serialises() -> None:
    data = evaluate_decision(RULES, GOOD).to_dict()
    assert data["status"] == "PASS" and data["model_name"] == "gru_4h"
