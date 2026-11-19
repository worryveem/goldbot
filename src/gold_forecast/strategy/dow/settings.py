"""Dow Engine configuration (``configs/strategy.yaml`` section ``dow``), checked on load.

ENG-14: parameters live in YAML. The Dow V1.1 rules have no tunable threshold: the values
below restate LOCKED rules and are **verified, not chosen** (a different value is refused,
ENG-52). The only real choice is ``same_bar_order`` - the order of a pivot confirmation and
the close check on the same bar (D-014; the owner accepted ``updated_protection`` on
2026-11-17, Q-101). It has no default in code (ENG-15): the YAML must state it.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config
from gold_forecast.strategy.swing.models import SwingLevel

ALGORITHM_ID = "dow_fsm/v1.1"  # DOW-01...06, DOW-11...22
RULE_VERSION = "V1.1"
LOCKED_PIVOT_LEVEL = SwingLevel.STRUCTURAL  # SWING-013: only Structural pivots change Dow
LOCKED_CLOSE_BREAK = "strict"  # DOW-14 / DOW-15 / DOW-17: strict close, equality is no break
LOCKED_BREAK_BUFFER_ATR = 0  # DOW-17 / DOW-06: no ATR break buffer
LOCKED_EQUAL_CLASSIFICATION = "swing_equal_tolerance"  # DOW-11 -> SWING-009 / SWING-019
LOCKED_REACTION_REFERENCE = (Fraction(1, 3), Fraction(1, 2), Fraction(2, 3))  # DOW-04, ENTRY-001


class DowConfigError(ValueError):
    """Invalid or non-LOCKED Dow configuration."""


class SameBarOrder(StrEnum):
    """How a bar that confirms a Structural pivot and also closes beyond a level is handled.

    In both modes the pivot event is processed first (it is part of the same closed bar),
    then the close is checked. They differ only in the protected level used for that check:

    ``UPDATED_PROTECTION``: the protection in force **after** the bar's pivot event (all
    information of the bar is known at its close; a level designated at ``T`` is usable at
    ``T``, DATA_CONTRACTS §10). More conservative: a trend confirmed on a bar whose close is
    already beyond the new protection enters TRANSITION on that same bar.
    ``PRIOR_PROTECTION``: the protection in force **before** the bar (TECHNICAL_SPEC §6.2
    first proposal); a newly designated level is checked from the next bar on.

    Owner choice (D-014, Q-101 closed 2026-11-17): ``updated_protection``; changing it is a
    decision change (STRATEGY_RULES §9).
    """

    UPDATED_PROTECTION = "updated_protection"
    PRIOR_PROTECTION = "prior_protection"


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise DowConfigError(
            f"dow.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


def _fraction(value: Any) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, str | int):
        raise DowConfigError(f"dow.reaction_reference entries are 'p/q' strings, got {value!r}")
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise DowConfigError(f"dow.reaction_reference: invalid fraction {value!r}") from exc


@dataclass(frozen=True)
class DowSettings:
    """Validated Dow parameters. Construct with ``from_config`` or directly (tests).

    ``same_bar_order`` has no default on purpose (ENG-15, Q-101).
    """

    same_bar_order: SameBarOrder
    pivot_level: SwingLevel = LOCKED_PIVOT_LEVEL
    close_break: str = LOCKED_CLOSE_BREAK
    break_buffer_atr: float = LOCKED_BREAK_BUFFER_ATR
    equal_classification: str = LOCKED_EQUAL_CLASSIFICATION
    reaction_reference: tuple[Fraction, ...] = LOCKED_REACTION_REFERENCE
    algorithm_id: str = ALGORITHM_ID
    rule_version: str = RULE_VERSION

    def __post_init__(self) -> None:
        try:
            object.__setattr__(self, "same_bar_order", SameBarOrder(self.same_bar_order))
        except ValueError as exc:
            choices = ", ".join(o.value for o in SameBarOrder)
            raise DowConfigError(
                f"dow.same_bar_order = {self.same_bar_order!r}; expected one of {choices} "
                "(PROPOSED, D-014 / Q-101)"
            ) from exc
        _locked(SwingLevel(self.pivot_level), LOCKED_PIVOT_LEVEL, "pivot_level", "SWING-013")
        _locked(self.close_break, LOCKED_CLOSE_BREAK, "close_break", "DOW-14/15/17")
        _locked(self.break_buffer_atr, LOCKED_BREAK_BUFFER_ATR, "break_buffer_atr", "DOW-17")
        _locked(
            self.equal_classification,
            LOCKED_EQUAL_CLASSIFICATION,
            "equal_classification",
            "DOW-11",
        )
        _locked(
            tuple(self.reaction_reference),
            LOCKED_REACTION_REFERENCE,
            "reaction_reference",
            "DOW-04 / DOW-19 / ENTRY-001",
        )
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "DOW-21")
        _locked(self.rule_version, RULE_VERSION, "rule_version", "DEC-PACK")

    def identity(self) -> dict[str, Any]:
        """Parameters that determine the output (hashed into ``params_hash``)."""
        return {
            "algorithm_id": self.algorithm_id,
            "rule_version": self.rule_version,
            "pivot_level": SwingLevel(self.pivot_level).value,
            "close_break": self.close_break,
            "break_buffer_atr": self.break_buffer_atr,
            "equal_classification": self.equal_classification,
            "same_bar_order": self.same_bar_order.value,
            "reaction_reference": [str(f) for f in self.reaction_reference],
        }

    @property
    def params_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of ``identity()`` = ``config_hash`` of the outputs."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> DowSettings:
        """Build from the strategy config dict (the whole file or its ``dow`` section)."""
        section = config.get("dow", config)
        if not isinstance(section, dict) or not section:
            raise DowConfigError("Missing 'dow' section in the strategy configuration")
        _locked(section.get("algorithm"), "dow_fsm", "algorithm", "DOW-21")
        if "same_bar_order" not in section:
            raise DowConfigError(
                "dow.same_bar_order is required (no default: PROPOSED choice, D-014 / Q-101)"
            )
        level = section.get("pivot_level")
        try:
            pivot_level = SwingLevel(level)
        except ValueError as exc:
            raise DowConfigError(f"dow.pivot_level = {level!r} is not a swing level") from exc
        reference = section.get("reaction_reference")
        if not isinstance(reference, list):
            raise DowConfigError("dow.reaction_reference must be a list such as ['1/3', ...]")
        rule_version = config.get("rule_version", RULE_VERSION) if "dow" in config else RULE_VERSION
        return cls(
            same_bar_order=section["same_bar_order"],
            pivot_level=pivot_level,
            close_break=section.get("close_break"),
            break_buffer_atr=section.get("break_buffer_atr"),
            equal_classification=section.get("equal_classification"),
            reaction_reference=tuple(_fraction(v) for v in reference),
            rule_version=rule_version,
        )


def load_dow_settings(path: str | Path | None = None) -> DowSettings:
    """Load and validate ``configs/strategy.yaml`` (or ``path``)."""
    return DowSettings.from_config(load_strategy_config(path))
