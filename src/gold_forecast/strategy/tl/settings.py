"""Settings of the Trendline Strategy V2 (DEC-STRAT-002, TL2-001...TL2-020).

Only ``dow_break_pct`` (TL2-007: 0.1 % of the Protected Swing, "configurable after the
backtest") is chosen in ``configs/strategy.yaml`` section ``trendline_strategy``. The minimum
pullback ratio 0.382 (TL2-022, owner DEC-STRAT-003) is verified like the other LOCKED values.
The touch
band half width restates TREND-011 / ENTRY-003 (``max(0.10*ATR14, 2*spread, 2*tick)``) and the
ATR period restates SWING-016 / RISK-013: they are **verified, not chosen** - a different
value is refused (changed only through STRATEGY_RULES §9).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config
from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES, Timeframe

RULE_VERSION = "TL2-1.3"
ALGORITHM_ID = "tl2_body3_structure_pullback0382_v2"
SECTION = "trendline_strategy"

LOCKED_SWING = "body_3_bar"  # TL2-001...003
LOCKED_SEQUENCE = "confirmed_by_close_beyond_extreme"  # TL2-021...024 (replaces TL2-004)
LOCKED_PULLBACK_MIN_RATIO = 0.382  # TL2-022 (owner: Fibonacci 0.382 of the leg)
LOCKED_TARGET_MIN_NET_RR = 3.0  # TL2-025 (owner: "phải là 1:3 hoặc 1:4", no upper limit)
LOCKED_TARGET_ZONE = "nearest_confirmed_extreme_beyond_leg_top"  # TL2-026 (owner)
LOCKED_TARGET_OFFSET_ATR_MULT = 0.10  # TL2-027 (owner: below the body edge of the old high)
LOCKED_TARGET_MAX_NET_RR = 4.0  # TL2-028 (owner: "vẫn ưu tiên RR 1:4", zone capped at 4R)
LOCKED_TARGET_NO_ZONE = "max_net_rr"  # TL2-028: no zone beyond the leg top -> TP at net 4R
LOCKED_LINE_TRIGGER = "close_beyond_middle_swing"  # TL2-010 (owner: "phá được đỉnh là nối")
LOCKED_AXIS = "real_bar_index"  # TREND-003 kept: real observed bars
LOCKED_TOUCH_ATR_MULT = 0.10  # TREND-011 / ENTRY-003
LOCKED_TOUCH_SPREAD_MULT = 2.0
LOCKED_TOUCH_TICK_MULT = 2.0
LOCKED_ATR_PERIOD = 14  # SWING-016 / RISK-013
MAX_DOW_BREAK_PCT = 0.05


class TlConfigError(ValueError):
    """Invalid or non-LOCKED trendline strategy configuration."""


def _locked(name: str, value: Any, expected: Any, rule: str) -> None:  # noqa: ANN401
    if value != expected:
        raise TlConfigError(
            f"{SECTION}.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


@dataclass(frozen=True)
class TlStrategySettings:
    """Validated parameters of the trendline strategy (one execution timeframe)."""

    timeframe: Timeframe = Timeframe.M15
    dow_break_pct: float = 0.001
    swing: str = LOCKED_SWING
    sequence: str = LOCKED_SEQUENCE
    pullback_min_ratio: float = LOCKED_PULLBACK_MIN_RATIO
    target_min_net_rr: float = LOCKED_TARGET_MIN_NET_RR
    target_zone: str = LOCKED_TARGET_ZONE
    target_offset_atr_mult: float = LOCKED_TARGET_OFFSET_ATR_MULT
    target_max_net_rr: float = LOCKED_TARGET_MAX_NET_RR
    target_no_zone: str = LOCKED_TARGET_NO_ZONE
    line_trigger: str = LOCKED_LINE_TRIGGER
    axis: str = LOCKED_AXIS
    touch_atr_mult: float = LOCKED_TOUCH_ATR_MULT
    touch_spread_mult: float = LOCKED_TOUCH_SPREAD_MULT
    touch_tick_mult: float = LOCKED_TOUCH_TICK_MULT
    atr_period: int = LOCKED_ATR_PERIOD
    rule_version: str = RULE_VERSION
    algorithm_id: str = ALGORITHM_ID

    def __post_init__(self) -> None:
        if not isinstance(self.timeframe, Timeframe) or self.timeframe not in EXECUTION_TIMEFRAMES:
            raise TlConfigError(f"timeframe must be an execution timeframe, got {self.timeframe!r}")
        pct = self.dow_break_pct
        if isinstance(pct, bool) or not isinstance(pct, int | float):
            raise TlConfigError("dow_break_pct must be a number")
        if not 0 <= float(pct) < MAX_DOW_BREAK_PCT:
            raise TlConfigError(f"dow_break_pct must be in [0, {MAX_DOW_BREAK_PCT}), got {pct!r}")
        object.__setattr__(self, "dow_break_pct", float(pct))
        _locked("swing", self.swing, LOCKED_SWING, "TL2-001...003")
        _locked("sequence", self.sequence, LOCKED_SEQUENCE, "TL2-021...024")
        _locked("pullback_min_ratio", self.pullback_min_ratio, LOCKED_PULLBACK_MIN_RATIO, "TL2-022")
        _locked("targets.min_net_rr", self.target_min_net_rr, LOCKED_TARGET_MIN_NET_RR, "TL2-025")
        _locked("targets.zone", self.target_zone, LOCKED_TARGET_ZONE, "TL2-026")
        _locked(
            "targets.offset_atr_mult",
            self.target_offset_atr_mult,
            LOCKED_TARGET_OFFSET_ATR_MULT,
            "TL2-027",
        )
        _locked("targets.max_net_rr", self.target_max_net_rr, LOCKED_TARGET_MAX_NET_RR, "TL2-028")
        _locked("targets.no_zone", self.target_no_zone, LOCKED_TARGET_NO_ZONE, "TL2-028")
        _locked("line_trigger", self.line_trigger, LOCKED_LINE_TRIGGER, "TL2-010")
        _locked("axis", self.axis, LOCKED_AXIS, "TREND-003")
        _locked(
            "touch_half_width.atr_mult", self.touch_atr_mult, LOCKED_TOUCH_ATR_MULT, "TREND-011"
        )
        _locked(
            "touch_half_width.spread_mult",
            self.touch_spread_mult,
            LOCKED_TOUCH_SPREAD_MULT,
            "TREND-011",
        )
        _locked(
            "touch_half_width.tick_mult", self.touch_tick_mult, LOCKED_TOUCH_TICK_MULT, "TREND-011"
        )
        _locked("atr_period", self.atr_period, LOCKED_ATR_PERIOD, "SWING-016 / RISK-013")

    def for_timeframe(self, timeframe: Timeframe) -> TlStrategySettings:
        """Same parameters on another execution timeframe."""
        return replace(self, timeframe=timeframe)

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["timeframe"] = self.timeframe.value
        return out

    @property
    def params_hash(self) -> str:
        """Identity of the strategy parameters (part of every plan id via the Entry hash)."""
        text = json.dumps(self.to_dict(), sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> TlStrategySettings:
        section = config.get(SECTION)
        if not isinstance(section, dict):
            raise TlConfigError(f"configs/strategy.yaml has no '{SECTION}' section")
        required = (
            "dow_break_pct",
            "swing",
            "sequence",
            "pullback_min_ratio",
            "line_trigger",
            "axis",
        )
        nested = ("touch_half_width", "atr_period", "targets")
        missing = [k for k in (*required, *nested) if k not in section]
        if missing:
            raise TlConfigError(f"{SECTION}: missing keys {missing}")
        band = section["touch_half_width"]
        if not isinstance(band, dict):
            raise TlConfigError(f"{SECTION}.touch_half_width must be a mapping")
        targets = section["targets"]
        if not isinstance(targets, dict):
            raise TlConfigError(f"{SECTION}.targets must be a mapping")
        return cls(
            dow_break_pct=section["dow_break_pct"],
            swing=section["swing"],
            sequence=section["sequence"],
            pullback_min_ratio=section["pullback_min_ratio"],
            line_trigger=section["line_trigger"],
            axis=section["axis"],
            touch_atr_mult=band.get("atr_mult"),
            touch_spread_mult=float(band.get("spread_mult", float("nan"))),
            touch_tick_mult=float(band.get("tick_mult", float("nan"))),
            atr_period=section["atr_period"],
            target_min_net_rr=targets.get("min_net_rr"),
            target_zone=targets.get("zone"),
            target_offset_atr_mult=targets.get("offset_atr_mult"),
            target_max_net_rr=targets.get("max_net_rr"),
            target_no_zone=targets.get("no_zone"),
        )


def load_tl_settings(path: str | Path | None = None) -> TlStrategySettings:
    """Load and validate ``configs/strategy.yaml`` (or ``path``) for M15."""
    return TlStrategySettings.from_config(load_strategy_config(path))
