"""Entry Zone Engine configuration (``configs/strategy.yaml`` section ``entry``).

ENG-14: parameters live in YAML. Entry V1.1 has no tunable threshold: every value below
restates a LOCKED rule (ENTRY-001...013, RISK-013) and is **verified, not chosen** - a
different value is refused (ENG-52); the numbers are V1.1 defaults that must never be tuned
on backtest results (TP-06) nor read as evidence of profitability (GEN-05).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config
from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES, Timeframe
from gold_forecast.strategy.entry.models import EntrySource

ALGORITHM_ID = "entry/v1.1"  # ENT-01...08, ENTRY-001...013
RULE_VERSION = "V1.1"
LOCKED_TIMEFRAME = Timeframe.H1  # ENTRY-006, TG-08: H1 = execution-analysis timeframe
LOCKED_DIRECTION_TIMEFRAME = Timeframe.H4  # ENTRY-006: H4 = primary direction filter
LOCKED_SOURCES = tuple(EntrySource)  # ENTRY-008 (order = source-id order of ENTRY-004)
LOCKED_FRACTIONS = (Fraction(1, 3), Fraction(1, 2), Fraction(2, 3))  # ENTRY-001 (not Fibonacci)
LOCKED_HALF_WIDTH = {"atr_mult": 0.10, "spread_mult": 2, "tick_mult": 2}  # ENTRY-003
LOCKED_ATR_PERIOD = 14  # RISK-013 / SWING-016: SMA of 14 TR on H1
LOCKED_SPREAD_SOURCE = "h1_bar_spread"  # ENTRY-009 (DEC-ENTRY-001)
LOCKED_EXPIRY_BARS = 12  # ENTRY-005: closed H1 bars after creation
LOCKED_TOUCH_RULE = "inside_zone"  # ENTRY-010 (DEC-ENTRY-001)
LOCKED_RECREATION = "once_per_reference_and_leg"  # ENTRY-013 (DEC-ENTRY-002, supersedes ENTRY-011)
LOCKED_RETEST_PIVOT = "latest_labeled"  # ENTRY-012 (DEC-ENTRY-001)
LOCKED_STRUCTURAL_LEG = "dow_latest_impulse"  # ENTRY-012 (DEC-ENTRY-001)
LOCKED_CONFLUENCE = "intersection"  # ENTRY-004: never the union


class EntryConfigError(ValueError):
    """Invalid or non-LOCKED entry configuration."""


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise EntryConfigError(
            f"entry.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


def parse_fraction(text: Any) -> Fraction:
    """``"1/3"`` -> ``Fraction(1, 3)`` (exact; floats are refused to avoid early rounding)."""
    if not isinstance(text, str):
        raise EntryConfigError(f"Correction fractions are written as 'p/q' strings, got {text!r}")
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError) as exc:
        raise EntryConfigError(f"Invalid fraction {text!r}") from exc


def fraction_label(value: Fraction) -> str:
    """``Fraction(1, 3)`` -> ``"1/3"`` (stable label used in ids)."""
    return f"{value.numerator}/{value.denominator}"


@dataclass(frozen=True)
class EntrySettings:
    """Validated entry parameters (all LOCKED). Construct with ``from_config`` or directly."""

    timeframe: Timeframe = LOCKED_TIMEFRAME
    direction_timeframe: Timeframe = LOCKED_DIRECTION_TIMEFRAME
    sources: tuple[EntrySource, ...] = LOCKED_SOURCES
    correction_fractions: tuple[Fraction, ...] = LOCKED_FRACTIONS
    half_width: dict[str, float] = field(default_factory=lambda: dict(LOCKED_HALF_WIDTH))
    atr_period: int = LOCKED_ATR_PERIOD
    spread_source: str = LOCKED_SPREAD_SOURCE
    expiry_h1_bars: int = LOCKED_EXPIRY_BARS
    touch_rule: str = LOCKED_TOUCH_RULE
    recreation: str = LOCKED_RECREATION
    retest_pivot: str = LOCKED_RETEST_PIVOT
    structural_leg: str = LOCKED_STRUCTURAL_LEG
    confluence: str = LOCKED_CONFLUENCE
    algorithm_id: str = ALGORITHM_ID
    rule_version: str = RULE_VERSION

    def __post_init__(self) -> None:
        # DEC-M15-001: H1 (H4 direction filter, ENTRY-006) or M15 (independent, no filter)
        timeframe = Timeframe.parse(self.timeframe)
        if timeframe not in EXECUTION_TIMEFRAMES:
            _locked(timeframe, LOCKED_TIMEFRAME, "timeframe", "ENTRY-006, DEC-M15-001")
        _locked(
            Timeframe.parse(self.direction_timeframe),
            EXECUTION_TIMEFRAMES[timeframe],
            "direction_timeframe",
            "ENTRY-006, DEC-M15-001",
        )
        object.__setattr__(self, "timeframe", timeframe)
        object.__setattr__(self, "direction_timeframe", EXECUTION_TIMEFRAMES[timeframe])
        try:
            sources = tuple(EntrySource(s) for s in self.sources)
        except ValueError as exc:
            raise EntryConfigError(f"Unknown entry source in {self.sources!r}") from exc
        _locked(sources, LOCKED_SOURCES, "sources", "ENTRY-008")
        _locked(tuple(self.correction_fractions), LOCKED_FRACTIONS, "fractions", "ENTRY-001")
        _locked(dict(self.half_width), LOCKED_HALF_WIDTH, "half_width", "ENTRY-003")
        _locked(self.atr_period, LOCKED_ATR_PERIOD, "atr_period", "RISK-013, SWING-016")
        _locked(self.spread_source, LOCKED_SPREAD_SOURCE, "spread_source", "ENTRY-009")
        _locked(self.expiry_h1_bars, LOCKED_EXPIRY_BARS, "expiry_h1_bars", "ENTRY-005")
        _locked(self.touch_rule, LOCKED_TOUCH_RULE, "touch_rule", "ENTRY-010")
        _locked(self.recreation, LOCKED_RECREATION, "recreation", "ENTRY-013")
        _locked(self.retest_pivot, LOCKED_RETEST_PIVOT, "retest_pivot", "ENTRY-012")
        _locked(self.structural_leg, LOCKED_STRUCTURAL_LEG, "structural_leg", "ENTRY-012")
        _locked(self.confluence, LOCKED_CONFLUENCE, "confluence", "ENTRY-004")
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "ENTRY-001...013")
        _locked(self.rule_version, RULE_VERSION, "rule_version", "DEC-PACK")
        object.__setattr__(self, "sources", sources)

    def for_timeframe(self, timeframe: Timeframe | str) -> EntrySettings:
        """The same LOCKED rules on another execution timeframe (DEC-M15-001: H1 or M15).

        Bar counts (``expiry_h1_bars``, ATR period) stay bar counts of that timeframe."""
        tf = Timeframe.parse(timeframe)
        return dataclasses.replace(
            self, timeframe=tf, direction_timeframe=EXECUTION_TIMEFRAMES.get(tf, tf)
        )

    @property
    def atr_mult(self) -> float:
        """0.10 of ENTRY-003."""
        return float(self.half_width["atr_mult"])

    @property
    def spread_mult(self) -> float:
        """2 of ENTRY-003."""
        return float(self.half_width["spread_mult"])

    @property
    def tick_mult(self) -> float:
        """2 of ENTRY-003."""
        return float(self.half_width["tick_mult"])

    def identity(self) -> dict[str, Any]:
        """Parameters that determine the output (hashed into ``params_hash``)."""
        return {
            "algorithm_id": self.algorithm_id,
            "rule_version": self.rule_version,
            "timeframe": self.timeframe.value,
            "direction_timeframe": self.direction_timeframe.value,
            "sources": [s.value for s in self.sources],
            "correction_fractions": [fraction_label(f) for f in self.correction_fractions],
            "half_width": dict(sorted(self.half_width.items())),
            "atr_period": self.atr_period,
            "spread_source": self.spread_source,
            "expiry_h1_bars": self.expiry_h1_bars,
            "touch_rule": self.touch_rule,
            "recreation": self.recreation,
            "retest_pivot": self.retest_pivot,
            "structural_leg": self.structural_leg,
            "confluence": self.confluence,
        }

    @property
    def params_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of ``identity()`` = ``config_hash`` of the outputs."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> EntrySettings:
        """Build from the strategy config dict (the whole file or its ``entry`` section)."""
        section = config.get("entry", config)
        if not isinstance(section, dict) or not section:
            raise EntryConfigError("Missing 'entry' section in the strategy configuration")
        _locked(section.get("algorithm"), "entry_zones", "algorithm", "ENTRY-001...013")
        required = (
            "timeframe",
            "direction_timeframe",
            "sources",
            "correction_fractions",
            "half_width",
            "atr_period",
            "spread_source",
            "expiry_h1_bars",
            "touch_rule",
            "recreation",
            "retest_pivot",
            "structural_leg",
            "confluence",
        )
        missing = [key for key in required if key not in section]
        if missing:
            raise EntryConfigError(f"entry section is missing {missing} (ENG-15)")
        rule_version = (
            config.get("rule_version", RULE_VERSION) if "entry" in config else RULE_VERSION
        )
        fractions = section["correction_fractions"]
        if not isinstance(fractions, list):
            raise EntryConfigError("entry.correction_fractions must be a list of 'p/q' strings")
        half_width = section["half_width"]
        if not isinstance(half_width, dict):
            raise EntryConfigError("entry.half_width must be a mapping")
        return cls(
            timeframe=Timeframe.parse(section["timeframe"]),
            direction_timeframe=Timeframe.parse(section["direction_timeframe"]),
            sources=tuple(section["sources"]),
            correction_fractions=tuple(parse_fraction(f) for f in fractions),
            half_width=dict(half_width),
            atr_period=section["atr_period"],
            spread_source=section["spread_source"],
            expiry_h1_bars=section["expiry_h1_bars"],
            touch_rule=section["touch_rule"],
            recreation=section["recreation"],
            retest_pivot=section["retest_pivot"],
            structural_leg=section["structural_leg"],
            confluence=section["confluence"],
            rule_version=rule_version,
        )


def load_entry_settings(path: str | Path | None = None) -> EntrySettings:
    """Load and validate ``configs/strategy.yaml`` (or ``path``)."""
    return EntrySettings.from_config(load_strategy_config(path))
