"""Settings of Trendline V1 (DEC-STRAT-007 frozen spec, deployed by DEC-STRAT-008).

Every value of section ``trendline_v1`` of ``configs/strategy.yaml`` restates the frozen
Trendline V1 specification (``TRENDLINE_V1`` of ``scripts/18_m15_lab.py``) and is **verified,
not chosen**: a different value is refused, because it would be another variant and never a
new Trendline V1 (DEC-STRAT-007 §1). Only the symbol list of the M30 run (TLV1-010, owner
decision) is configurable. The structure parameters are those of section
``trendline_strategy`` (TL2-001...019), run on M30 bars (TLV1-002).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config
from gold_forecast.market_data.models import Timeframe
from gold_forecast.strategy.tl.settings import TlStrategySettings

RULE_VERSION = "TLV1-1.0"
ALGORITHM_ID = "trendline_v1_m30_h1dow_vol"
SECTION = "trendline_v1"

LOCKED_TIMEFRAME = Timeframe.M30  # TLV1-001
LOCKED_STRUCTURE = "trendline_strategy"  # TLV1-002: TL2-001...019 on M30 bars
LOCKED_DIRECTION_TIMEFRAME = Timeframe.H1  # TLV1-003
LOCKED_DIRECTION_SOURCE = "closed_m30_resampled"  # TLV1-003
LOCKED_MEDIAN_WINDOW_DAYS = 30  # TLV1-004
LOCKED_MEDIAN_MIN_DAYS = 10  # TLV1-004
LOCKED_MIN_RATIO = 1.0  # TLV1-004
LOCKED_STOP_ATR_MULT = 2.5  # TLV1-005
LOCKED_TARGET_NET_RR = 4.0  # TLV1-006
LOCKED_MAX_OPEN_SIGNALS = None  # TLV1-007: no limit (every first touch is independent)
_SYMBOL = re.compile(r"^[A-Z0-9]{2,20}$")


class TlV1ConfigError(ValueError):
    """Invalid or non-LOCKED Trendline V1 configuration."""


def _locked(name: str, value: Any, expected: Any, rule: str) -> None:  # noqa: ANN401
    if value != expected or type(value) is bool:
        raise TlV1ConfigError(
            f"{SECTION}.{name} = {value!r} differs from the frozen Trendline V1 value "
            f"{expected!r} ({rule}, DEC-STRAT-007); another value is another variant"
        )


@dataclass(frozen=True)
class TlV1Settings:
    """Validated parameters of Trendline V1 (one M30 run, several symbols)."""

    structure: TlStrategySettings = field(
        default_factory=lambda: TlStrategySettings(timeframe=LOCKED_TIMEFRAME)
    )
    symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")
    timeframe: Timeframe = LOCKED_TIMEFRAME
    direction_timeframe: Timeframe = LOCKED_DIRECTION_TIMEFRAME
    direction_source: str = LOCKED_DIRECTION_SOURCE
    median_window_days: int = LOCKED_MEDIAN_WINDOW_DAYS
    median_min_days: int = LOCKED_MEDIAN_MIN_DAYS
    min_ratio: float = LOCKED_MIN_RATIO
    stop_atr_mult: float = LOCKED_STOP_ATR_MULT
    target_net_rr: float = LOCKED_TARGET_NET_RR
    max_open_signals: int | None = LOCKED_MAX_OPEN_SIGNALS
    rule_version: str = RULE_VERSION
    algorithm_id: str = ALGORITHM_ID

    def __post_init__(self) -> None:
        if not isinstance(self.structure, TlStrategySettings):
            raise TlV1ConfigError("structure must be TlStrategySettings")
        if self.structure.timeframe is not LOCKED_TIMEFRAME:
            raise TlV1ConfigError("the Trendline V1 structure runs on M30 bars (TLV1-002)")
        _locked("timeframe", self.timeframe, LOCKED_TIMEFRAME, "TLV1-001")
        _locked(
            "direction_filter.timeframe",
            self.direction_timeframe,
            LOCKED_DIRECTION_TIMEFRAME,
            "TLV1-003",
        )
        _locked(
            "direction_filter.source", self.direction_source, LOCKED_DIRECTION_SOURCE, "TLV1-003"
        )
        _locked(
            "volatility_filter.median_window_days",
            self.median_window_days,
            LOCKED_MEDIAN_WINDOW_DAYS,
            "TLV1-004",
        )
        _locked(
            "volatility_filter.median_min_days",
            self.median_min_days,
            LOCKED_MEDIAN_MIN_DAYS,
            "TLV1-004",
        )
        _locked("volatility_filter.min_ratio", self.min_ratio, LOCKED_MIN_RATIO, "TLV1-004")
        _locked("stop_atr_mult", self.stop_atr_mult, LOCKED_STOP_ATR_MULT, "TLV1-005")
        _locked("target_net_rr", self.target_net_rr, LOCKED_TARGET_NET_RR, "TLV1-006")
        if self.max_open_signals is not LOCKED_MAX_OPEN_SIGNALS:
            raise TlV1ConfigError(
                f"{SECTION}.max_open_signals must be null (TLV1-007, owner: no limit)"
            )
        symbols = tuple(self.symbols)
        if not symbols or any(not isinstance(s, str) or not _SYMBOL.match(s) for s in symbols):
            raise TlV1ConfigError(f"{SECTION}.symbols must be upper-case symbols, got {symbols!r}")
        if len(set(symbols)) != len(symbols):
            raise TlV1ConfigError(f"{SECTION}.symbols has duplicates: {symbols!r}")
        object.__setattr__(self, "symbols", symbols)
        object.__setattr__(self, "min_ratio", float(self.min_ratio))
        object.__setattr__(self, "stop_atr_mult", float(self.stop_atr_mult))
        object.__setattr__(self, "target_net_rr", float(self.target_net_rr))

    @property
    def bars_per_day(self) -> int:
        return int(round(1440 / self.timeframe.minutes))

    @property
    def median_window_bars(self) -> int:
        return self.median_window_days * self.bars_per_day

    @property
    def median_min_bars(self) -> int:
        return self.median_min_days * self.bars_per_day

    @property
    def direction_structure(self) -> TlStrategySettings:
        """The same TL2 structure on the H1 bars of the direction filter (TLV1-003)."""
        return self.structure.for_timeframe(self.direction_timeframe)

    def identity(self) -> dict[str, Any]:
        """Parameters that determine the signals (the symbol list does not)."""
        return {
            "rule_version": self.rule_version,
            "algorithm_id": self.algorithm_id,
            "structure": self.structure.to_dict(),
            "timeframe": self.timeframe.value,
            "direction_timeframe": self.direction_timeframe.value,
            "direction_source": self.direction_source,
            "median_window_days": self.median_window_days,
            "median_min_days": self.median_min_days,
            "min_ratio": self.min_ratio,
            "stop_atr_mult": self.stop_atr_mult,
            "target_net_rr": self.target_net_rr,
            "max_open_signals": self.max_open_signals,
        }

    @property
    def params_hash(self) -> str:
        """Identity of the Trendline V1 parameters (part of every plan id)."""
        text = json.dumps(self.identity(), sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> TlV1Settings:
        section = config.get(SECTION)
        if not isinstance(section, dict):
            raise TlV1ConfigError(f"configs/strategy.yaml has no '{SECTION}' section")
        required = (
            "timeframe",
            "structure",
            "direction_filter",
            "volatility_filter",
            "stop_atr_mult",
            "target_net_rr",
            "max_open_signals",
            "symbols",
        )
        missing = [k for k in required if k not in section]
        if missing:
            raise TlV1ConfigError(f"{SECTION}: missing keys {missing}")
        direction = section["direction_filter"]
        vol = section["volatility_filter"]
        if not isinstance(direction, dict) or not isinstance(vol, dict):
            raise TlV1ConfigError(f"{SECTION}.direction_filter / volatility_filter: mappings")
        if section["structure"] != LOCKED_STRUCTURE:
            raise TlV1ConfigError(
                f"{SECTION}.structure must be {LOCKED_STRUCTURE!r} (TLV1-002, DEC-STRAT-007)"
            )
        symbols = section["symbols"]
        if not isinstance(symbols, list):
            raise TlV1ConfigError(f"{SECTION}.symbols must be a list")
        try:
            timeframe = Timeframe.parse(section["timeframe"])
            direction_tf = Timeframe.parse(direction.get("timeframe"))
        except ValueError as exc:
            raise TlV1ConfigError(str(exc)) from exc
        structure = TlStrategySettings.from_config(config).for_timeframe(LOCKED_TIMEFRAME)
        return cls(
            structure=structure,
            symbols=tuple(symbols),
            timeframe=timeframe,
            direction_timeframe=direction_tf,
            direction_source=direction.get("source"),
            median_window_days=vol.get("median_window_days"),
            median_min_days=vol.get("median_min_days"),
            min_ratio=vol.get("min_ratio"),
            stop_atr_mult=section["stop_atr_mult"],
            target_net_rr=section["target_net_rr"],
            max_open_signals=section["max_open_signals"],
        )


def load_tlv1_settings(path: str | Path | None = None) -> TlV1Settings:
    """Load and validate ``configs/strategy.yaml`` (or ``path``) section ``trendline_v1``."""
    return TlV1Settings.from_config(load_strategy_config(path))
