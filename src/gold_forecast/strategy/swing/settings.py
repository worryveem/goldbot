"""Swing Engine configuration (``configs/strategy.yaml`` section ``swing``), checked on load.

ENG-14: parameters live in YAML. The values below are LOCKED by STRATEGY_RULES and are
**verified, not chosen** here: a config that differs from a LOCKED value is refused
instead of being "tuned" (ENG-52, TP-06). Only ``warmup_bars`` is configurable
(SWING-015: "Warm-up mặc định: 250 nến thực, có thể cấu hình").
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config
from gold_forecast.market_data.atr import ATR_METHOD
from gold_forecast.strategy.swing.models import SwingLevel

ALGORITHM_ID = "zigzag_atr/v1.1"  # SWING-001...023 (SWG-01: one algorithm everywhere)
LOCKED_ATR_PERIOD = 14  # SWING-016
LOCKED_LEVEL_K = {SwingLevel.MINOR: 1.5, SwingLevel.STRUCTURAL: 3.0}  # SWING-003
LOCKED_EQUAL_TICK_MULT = 2.0  # SWING-009 / SWING-019
LOCKED_EQUAL_ATR_MULT = 0.02  # SWING-009 / SWING-019
LOCKED_EQUAL_ATR_AT = "newer_pivot"  # SWING-019
LOCKED_BOOTSTRAP = "run_high_run_low"  # SWING-021
LOCKED_WARMUP_POSITION = "after_anchor_no_signals"  # SWING-022
DEFAULT_WARMUP_BARS = 250  # SWING-015


class SwingConfigError(ValueError):
    """Invalid or non-LOCKED swing configuration."""


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise SwingConfigError(f"swing.{name} must be a finite number, got {value!r}")
    return float(value)


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise SwingConfigError(
            f"swing.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


@dataclass(frozen=True)
class SwingSettings:
    """Validated swing parameters. Construct with ``from_config`` or directly (tests)."""

    warmup_bars: int = DEFAULT_WARMUP_BARS
    atr_period: int = LOCKED_ATR_PERIOD
    atr_method: str = ATR_METHOD
    minor_k: float = LOCKED_LEVEL_K[SwingLevel.MINOR]
    structural_k: float = LOCKED_LEVEL_K[SwingLevel.STRUCTURAL]
    equal_tick_mult: float = LOCKED_EQUAL_TICK_MULT
    equal_atr_mult: float = LOCKED_EQUAL_ATR_MULT
    algorithm_id: str = ALGORITHM_ID

    def __post_init__(self) -> None:
        if isinstance(self.warmup_bars, bool) or not isinstance(self.warmup_bars, int):
            raise SwingConfigError("swing.warmup_bars must be an integer")
        if self.warmup_bars < 1:
            raise SwingConfigError("swing.warmup_bars must be >= 1 (SWING-015)")
        _locked(self.atr_period, LOCKED_ATR_PERIOD, "atr.period", "SWING-016")
        _locked(self.atr_method, ATR_METHOD, "atr.method", "SWING-016 (no Wilder RMA)")
        _locked(self.minor_k, LOCKED_LEVEL_K[SwingLevel.MINOR], "levels.minor", "SWING-003")
        _locked(
            self.structural_k,
            LOCKED_LEVEL_K[SwingLevel.STRUCTURAL],
            "levels.structural",
            "SWING-003",
        )
        _locked(
            self.equal_tick_mult, LOCKED_EQUAL_TICK_MULT, "equal_tolerance.tick_mult", "SWING-009"
        )
        _locked(self.equal_atr_mult, LOCKED_EQUAL_ATR_MULT, "equal_tolerance.atr_mult", "SWING-009")
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "SWING-001")

    def k(self, level: SwingLevel) -> float:
        """Reversal multiplier of ``level`` (SWING-003)."""
        return self.minor_k if level is SwingLevel.MINOR else self.structural_k

    @property
    def atr_id(self) -> str:
        """ATR identity recorded in the manifest (method + period)."""
        return f"{self.atr_method}/{self.atr_period}"

    def identity(self) -> dict[str, Any]:
        """Parameters that determine the output (hashed into ``params_hash``)."""
        return {
            "algorithm_id": self.algorithm_id,
            "atr_method": self.atr_method,
            "atr_period": self.atr_period,
            "minor_k": self.minor_k,
            "structural_k": self.structural_k,
            "warmup_bars": self.warmup_bars,
            "equal_tick_mult": self.equal_tick_mult,
            "equal_atr_mult": self.equal_atr_mult,
            "equal_atr_at": LOCKED_EQUAL_ATR_AT,
            "bootstrap": LOCKED_BOOTSTRAP,
            "warmup_position": LOCKED_WARMUP_POSITION,
        }

    @property
    def params_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of ``identity()``; stable across runs."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> SwingSettings:
        """Build from the strategy config dict (the whole file or its ``swing`` section)."""
        section = config.get("swing", config)
        if not isinstance(section, dict) or not section:
            raise SwingConfigError("Missing 'swing' section in the strategy configuration")
        _locked(section.get("algorithm"), "zigzag_atr", "algorithm", "SWING-001")
        atr = section.get("atr") or {}
        levels = section.get("levels") or {}
        equal = section.get("equal_tolerance") or {}
        _locked(equal.get("atr_at"), LOCKED_EQUAL_ATR_AT, "equal_tolerance.atr_at", "SWING-019")
        _locked(section.get("bootstrap"), LOCKED_BOOTSTRAP, "bootstrap", "SWING-021")
        _locked(
            section.get("warmup_position"),
            LOCKED_WARMUP_POSITION,
            "warmup_position",
            "SWING-022",
        )
        if "warmup_bars" not in section:
            raise SwingConfigError("swing.warmup_bars is required (SWING-015)")
        period = atr.get("period")
        if isinstance(period, bool) or not isinstance(period, int):
            raise SwingConfigError(f"swing.atr.period must be an integer, got {period!r}")
        return cls(
            warmup_bars=section["warmup_bars"],
            atr_period=period,
            atr_method=atr.get("method"),
            minor_k=_number(levels.get("minor"), "levels.minor"),
            structural_k=_number(levels.get("structural"), "levels.structural"),
            equal_tick_mult=_number(equal.get("tick_mult"), "equal_tolerance.tick_mult"),
            equal_atr_mult=_number(equal.get("atr_mult"), "equal_tolerance.atr_mult"),
        )


def load_swing_settings(path: str | Path | None = None) -> SwingSettings:
    """Load and validate ``configs/strategy.yaml`` (or ``path``)."""
    return SwingSettings.from_config(load_strategy_config(path))
