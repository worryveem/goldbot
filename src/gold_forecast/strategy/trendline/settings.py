"""Trendline Engine configuration (``configs/strategy.yaml`` section ``trendline``).

ENG-14: parameters live in YAML. Trendline V1.1 has no tunable threshold: every value below
restates a LOCKED rule (TREND-001...011) and is **verified, not chosen** - a different value
is refused (ENG-52), it is never "tuned" (TP-06). The touch band is not a number here: it is
the Entry half-width ``h`` of ENTRY-003, computed and frozen by the Entry layer at setup
creation (TREND-011), so this file only names its source.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config
from gold_forecast.strategy.swing.models import SwingLevel

ALGORITHM_ID = "trendline/v1.1"  # TL-01...06, TREND-001...011
RULE_VERSION = "V1.1"
LOCKED_ANCHOR_LEVEL = SwingLevel.STRUCTURAL  # TREND-001: anchors are confirmed Structural swings
LOCKED_ANCHOR_RELATION = "dow_label"  # TREND-008: L2 must be HL, H2 must be LH (DOW-11)
LOCKED_BREAK_PREREQUISITE = "strict_close"  # TREND-007: Close > H1 / Close < L1, strict
LOCKED_AXIS = "real_bar_index"  # TREND-003: real observed bars, no fabricated bars
LOCKED_LINE_BREAK = "strict_close_normalized_tick"  # TREND-002, TREND-010
LOCKED_DOW_GATING = "matching_at_birth"  # TREND-004, TREND-009
LOCKED_TOUCH_BAND = "entry_half_width"  # TREND-011: h of ENTRY-003
LOCKED_MAX_ACTIVE = 1  # TREND-004: one active line per symbol / timeframe / direction


class TrendlineConfigError(ValueError):
    """Invalid or non-LOCKED trendline configuration."""


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise TrendlineConfigError(
            f"trendline.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


@dataclass(frozen=True)
class TrendlineSettings:
    """Validated trendline parameters (all LOCKED). Construct with ``from_config`` or directly."""

    anchor_level: SwingLevel = LOCKED_ANCHOR_LEVEL
    anchor_relation: str = LOCKED_ANCHOR_RELATION
    break_prerequisite: str = LOCKED_BREAK_PREREQUISITE
    axis: str = LOCKED_AXIS
    line_break: str = LOCKED_LINE_BREAK
    dow_gating: str = LOCKED_DOW_GATING
    touch_band: str = LOCKED_TOUCH_BAND
    max_active_per_direction: int = LOCKED_MAX_ACTIVE
    algorithm_id: str = ALGORITHM_ID
    rule_version: str = RULE_VERSION

    def __post_init__(self) -> None:
        try:
            level = SwingLevel(self.anchor_level)
        except ValueError as exc:
            raise TrendlineConfigError(
                f"trendline.anchor_level = {self.anchor_level!r} is not a swing level"
            ) from exc
        _locked(level, LOCKED_ANCHOR_LEVEL, "anchor_level", "TREND-001, SWING-013")
        _locked(self.anchor_relation, LOCKED_ANCHOR_RELATION, "anchor_relation", "TREND-008")
        _locked(
            self.break_prerequisite,
            LOCKED_BREAK_PREREQUISITE,
            "break_prerequisite",
            "TREND-001 / TREND-007",
        )
        _locked(self.axis, LOCKED_AXIS, "axis", "TREND-003")
        _locked(self.line_break, LOCKED_LINE_BREAK, "line_break", "TREND-002 / TREND-010")
        _locked(self.dow_gating, LOCKED_DOW_GATING, "dow_gating", "TREND-004 / TREND-009")
        _locked(self.touch_band, LOCKED_TOUCH_BAND, "touch_band", "TREND-011")
        _locked(
            self.max_active_per_direction,
            LOCKED_MAX_ACTIVE,
            "max_active_per_direction",
            "TREND-004",
        )
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "TREND-001...011")
        _locked(self.rule_version, RULE_VERSION, "rule_version", "DEC-PACK")

    def identity(self) -> dict[str, Any]:
        """Parameters that determine the output (hashed into ``params_hash``)."""
        return {
            "algorithm_id": self.algorithm_id,
            "rule_version": self.rule_version,
            "anchor_level": SwingLevel(self.anchor_level).value,
            "anchor_relation": self.anchor_relation,
            "break_prerequisite": self.break_prerequisite,
            "axis": self.axis,
            "line_break": self.line_break,
            "dow_gating": self.dow_gating,
            "touch_band": self.touch_band,
            "max_active_per_direction": self.max_active_per_direction,
        }

    @property
    def params_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of ``identity()`` = ``config_hash`` of the outputs."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> TrendlineSettings:
        """Build from the strategy config dict (the whole file or its ``trendline`` section)."""
        section = config.get("trendline", config)
        if not isinstance(section, dict) or not section:
            raise TrendlineConfigError("Missing 'trendline' section in the strategy configuration")
        _locked(section.get("algorithm"), "trendline", "algorithm", "TREND-001...011")
        required = (
            "anchor_level",
            "anchor_relation",
            "break_prerequisite",
            "axis",
            "line_break",
            "dow_gating",
            "touch_band",
            "max_active_per_direction",
        )
        missing = [key for key in required if key not in section]
        if missing:
            raise TrendlineConfigError(f"trendline section is missing {missing} (ENG-15)")
        rule_version = (
            config.get("rule_version", RULE_VERSION) if "trendline" in config else RULE_VERSION
        )
        return cls(
            anchor_level=section["anchor_level"],
            anchor_relation=section["anchor_relation"],
            break_prerequisite=section["break_prerequisite"],
            axis=section["axis"],
            line_break=section["line_break"],
            dow_gating=section["dow_gating"],
            touch_band=section["touch_band"],
            max_active_per_direction=section["max_active_per_direction"],
            rule_version=rule_version,
        )


def load_trendline_settings(path: str | Path | None = None) -> TrendlineSettings:
    """Load and validate ``configs/strategy.yaml`` (or ``path``)."""
    return TrendlineSettings.from_config(load_strategy_config(path))
