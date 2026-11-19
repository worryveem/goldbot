"""SL / TP / Risk Engine configuration (``configs/strategy.yaml`` sections ``risk`` and
``futures_leverage``).

ENG-14: parameters live in YAML. Almost every value restates a LOCKED rule (RISK-001...018,
DEC-PACK, DEC-AGENT-001, DEC-RISK-001) and is **verified, not chosen** - a different value is
refused (ENG-52). Two values are configurable by the rules themselves:

- ``slippage_ticks_per_side`` (RISK-007: "default 1 tick per side (configurable)");
- ``fees`` (RISK-007, RISK-014): ``null`` means the fee data is absent -> the cost model is
  incomplete and every setup is REJECTED (owner decision DEC-RISK-001); otherwise a mapping
  ``{model: rate_of_price, entry_rate: r_in, exit_rate: r_out}`` (fraction of the price per
  side, the Binance Futures way of charging on notional). No fee value is ever invented here.

The numbers are V1.1 defaults that must never be tuned on backtest results (TP-06) nor read
as evidence of profitability (GEN-05). Leverage parameters (LEV-002) are display-only.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config

ALGORITHM_ID = "risk/v1.1"  # SL-04, TP-01...06, RISK-001...018
RULE_VERSION = "V1.1"
LOCKED_SL_PIVOT_LEVEL = "STRUCTURAL"  # RISK-001, SWING-013
LOCKED_SL_PIVOT_SELECTION = "latest_confirmed_beyond_zone"  # RISK-015 (DEC-RISK-001)
LOCKED_SL_FALLBACK = "active_protected"  # RISK-001
LOCKED_SL_BUFFER = {"atr_mult": 0.25, "spread_mult": 1, "tick_mult": 2}  # RISK-001
LOCKED_WORST_ENTRY = "zone_edge"  # RISK-003: BUY entry_high (Ask), SELL entry_low (Bid)
LOCKED_MIN_NET_RR = 2.0  # RISK-004, TP-01
LOCKED_TP_DEFAULT_R = 2.0  # RISK-006
LOCKED_TP_EXTENSION = {"max_r": 4.0, "min_net_r": 2.5, "offset_atr_mult": 0.10}  # RISK-006/012
LOCKED_SR_LOOKBACK = 300  # RISK-009: completed H1 bars as of setup creation
LOCKED_OBSTACLE_RULE = "structural_pivots_inclusive_tp2r"  # RISK-011
LOCKED_MAX_SL_ATR = 4.0  # RISK-008
LOCKED_MAX_SPREAD_ATR = 0.15  # RISK-008
LOCKED_ROUNDING = "preserve_constraints"  # RISK-016 (DEC-RISK-001)
LOCKED_PRE_ENTRY_CHECK = "closed_bars_since_setup"  # RISK-017 / ENTRY-005 (DEC-RISK-001)
LOCKED_CONFLUENCE_REFERENCE = "latest_created_member"  # RISK-018 (DEC-RISK-001)
LOCKED_ATR_SOURCE = "entry_candidate_atr14"  # RISK-013: SWING-016 H1 ATR frozen at creation
LOCKED_FEE_MODEL = "rate_of_price"  # RISK-014 (DEC-RISK-001)

LEVERAGE_FORMULA_VERSION = "LEV-002/v1"


class RiskConfigError(ValueError):
    """Invalid or non-LOCKED risk / leverage configuration."""


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise RiskConfigError(
            f"risk.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


def _finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise RiskConfigError(f"{name} must be a number, got {value!r}")
    if not math.isfinite(value):
        raise RiskConfigError(f"{name} must be finite, got {value!r}")
    return float(value)


@dataclass(frozen=True)
class FeeModel:
    """Broker / exchange fee per side as a fraction of the price (RISK-014, DEC-RISK-001).

    Entry fee = ``entry_rate * entry price``, exit fee = ``exit_rate * exit price`` (the
    notional-based way Binance Futures charges). The values come from the owner via the
    config; they are never defaulted (RISK-007: no silent zero fee).
    """

    entry_rate: float
    exit_rate: float
    model: str = LOCKED_FEE_MODEL

    def __post_init__(self) -> None:
        _locked(self.model, LOCKED_FEE_MODEL, "fees.model", "RISK-014")
        for name in ("entry_rate", "exit_rate"):
            value = _finite_number(getattr(self, name), f"risk.fees.{name}")
            if not 0.0 <= value < 1.0:
                raise RiskConfigError(f"risk.fees.{name} must be in [0, 1), got {value!r}")
            object.__setattr__(self, name, value)

    def identity(self) -> dict[str, Any]:
        """Hashed parameters."""
        return {"model": self.model, "entry_rate": self.entry_rate, "exit_rate": self.exit_rate}

    @classmethod
    def from_config(cls, section: Any) -> FeeModel | None:
        """``None`` (absent fee data) or a validated fee model."""
        if section is None:
            return None
        if not isinstance(section, dict):
            raise RiskConfigError("risk.fees must be null or a mapping")
        missing = [k for k in ("model", "entry_rate", "exit_rate") if k not in section]
        if missing:
            raise RiskConfigError(f"risk.fees is missing {missing} (ENG-15)")
        extra = sorted(set(section) - {"model", "entry_rate", "exit_rate"})
        if extra:
            raise RiskConfigError(f"risk.fees has unknown keys {extra}")
        return cls(
            entry_rate=section["entry_rate"], exit_rate=section["exit_rate"], model=section["model"]
        )


@dataclass(frozen=True)
class RiskSettings:
    """Validated risk parameters. Construct with ``from_config`` or directly (tests)."""

    slippage_ticks_per_side: float
    fees: FeeModel | None
    sl_pivot_level: str = LOCKED_SL_PIVOT_LEVEL
    sl_pivot_selection: str = LOCKED_SL_PIVOT_SELECTION
    sl_fallback: str = LOCKED_SL_FALLBACK
    sl_buffer: dict[str, float] = field(default_factory=lambda: dict(LOCKED_SL_BUFFER))
    worst_entry: str = LOCKED_WORST_ENTRY
    min_net_rr: float = LOCKED_MIN_NET_RR
    tp_default_r: float = LOCKED_TP_DEFAULT_R
    tp_extension: dict[str, float] = field(default_factory=lambda: dict(LOCKED_TP_EXTENSION))
    sr_lookback_h1_bars: int = LOCKED_SR_LOOKBACK
    obstacle_rule: str = LOCKED_OBSTACLE_RULE
    max_sl_atr: float = LOCKED_MAX_SL_ATR
    max_spread_atr: float = LOCKED_MAX_SPREAD_ATR
    rounding: str = LOCKED_ROUNDING
    pre_entry_check: str = LOCKED_PRE_ENTRY_CHECK
    confluence_reference: str = LOCKED_CONFLUENCE_REFERENCE
    atr_source: str = LOCKED_ATR_SOURCE
    algorithm_id: str = ALGORITHM_ID
    rule_version: str = RULE_VERSION

    def __post_init__(self) -> None:
        slip = _finite_number(self.slippage_ticks_per_side, "risk.slippage_ticks_per_side")
        if slip < 0 or slip != int(slip):
            raise RiskConfigError(
                f"risk.slippage_ticks_per_side must be a whole number of ticks >= 0, got {slip!r}"
            )
        object.__setattr__(self, "slippage_ticks_per_side", slip)
        if self.fees is not None and not isinstance(self.fees, FeeModel):
            raise RiskConfigError("risk.fees must be a FeeModel or None")
        _locked(self.sl_pivot_level, LOCKED_SL_PIVOT_LEVEL, "sl_pivot_level", "RISK-001")
        _locked(
            self.sl_pivot_selection, LOCKED_SL_PIVOT_SELECTION, "sl_pivot_selection", "RISK-015"
        )
        _locked(self.sl_fallback, LOCKED_SL_FALLBACK, "sl_fallback", "RISK-001")
        _locked(dict(self.sl_buffer), LOCKED_SL_BUFFER, "sl_buffer", "RISK-001")
        _locked(self.worst_entry, LOCKED_WORST_ENTRY, "worst_entry", "RISK-003")
        _locked(self.min_net_rr, LOCKED_MIN_NET_RR, "min_net_rr", "RISK-004")
        _locked(self.tp_default_r, LOCKED_TP_DEFAULT_R, "tp_default_r", "RISK-006")
        _locked(dict(self.tp_extension), LOCKED_TP_EXTENSION, "tp_extension", "RISK-006/012")
        _locked(self.sr_lookback_h1_bars, LOCKED_SR_LOOKBACK, "sr_lookback_h1_bars", "RISK-009")
        _locked(self.obstacle_rule, LOCKED_OBSTACLE_RULE, "obstacle_rule", "RISK-011")
        _locked(self.max_sl_atr, LOCKED_MAX_SL_ATR, "max_sl_atr", "RISK-008")
        _locked(self.max_spread_atr, LOCKED_MAX_SPREAD_ATR, "max_spread_atr", "RISK-008")
        _locked(self.rounding, LOCKED_ROUNDING, "rounding", "RISK-016")
        _locked(self.pre_entry_check, LOCKED_PRE_ENTRY_CHECK, "pre_entry_check", "RISK-017")
        _locked(
            self.confluence_reference,
            LOCKED_CONFLUENCE_REFERENCE,
            "confluence_reference",
            "RISK-018",
        )
        _locked(self.atr_source, LOCKED_ATR_SOURCE, "atr_source", "RISK-013")
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "RISK-001...018")
        _locked(self.rule_version, RULE_VERSION, "rule_version", "DEC-PACK")

    @property
    def cost_model_complete(self) -> bool:
        """False while the fee data is absent (RISK-007, RISK-014)."""
        return self.fees is not None

    @property
    def buffer_atr_mult(self) -> float:
        """0.25 of RISK-001."""
        return float(self.sl_buffer["atr_mult"])

    @property
    def buffer_spread_mult(self) -> float:
        """1 of RISK-001."""
        return float(self.sl_buffer["spread_mult"])

    @property
    def buffer_tick_mult(self) -> float:
        """2 of RISK-001."""
        return float(self.sl_buffer["tick_mult"])

    @property
    def tp_max_r(self) -> float:
        """4R cap of RISK-006 / RISK-012."""
        return float(self.tp_extension["max_r"])

    @property
    def tp_extension_min_r(self) -> float:
        """2.5R minimum net reward of an extended target (RISK-006 / RISK-012)."""
        return float(self.tp_extension["min_net_r"])

    @property
    def tp_offset_atr_mult(self) -> float:
        """0.10 ATR safety offset (RISK-006 / RISK-012)."""
        return float(self.tp_extension["offset_atr_mult"])

    def identity(self) -> dict[str, Any]:
        """Parameters that determine the output (hashed into ``params_hash``)."""
        return {
            "algorithm_id": self.algorithm_id,
            "rule_version": self.rule_version,
            "sl_pivot_level": self.sl_pivot_level,
            "sl_pivot_selection": self.sl_pivot_selection,
            "sl_fallback": self.sl_fallback,
            "sl_buffer": dict(sorted(self.sl_buffer.items())),
            "worst_entry": self.worst_entry,
            "min_net_rr": self.min_net_rr,
            "tp_default_r": self.tp_default_r,
            "tp_extension": dict(sorted(self.tp_extension.items())),
            "sr_lookback_h1_bars": self.sr_lookback_h1_bars,
            "obstacle_rule": self.obstacle_rule,
            "max_sl_atr": self.max_sl_atr,
            "max_spread_atr": self.max_spread_atr,
            "rounding": self.rounding,
            "pre_entry_check": self.pre_entry_check,
            "confluence_reference": self.confluence_reference,
            "atr_source": self.atr_source,
            "slippage_ticks_per_side": self.slippage_ticks_per_side,
            "fees": None if self.fees is None else self.fees.identity(),
        }

    @property
    def params_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of ``identity()``."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> RiskSettings:
        """Build from the strategy config dict (the whole file or its ``risk`` section)."""
        section = config.get("risk", config)
        if not isinstance(section, dict) or not section:
            raise RiskConfigError("Missing 'risk' section in the strategy configuration")
        _locked(section.get("algorithm"), "risk_v1_1", "algorithm", "RISK-001...018")
        required = (
            "sl_pivot_level",
            "sl_pivot_selection",
            "sl_fallback",
            "sl_buffer",
            "worst_entry",
            "min_net_rr",
            "tp_default_r",
            "tp_extension",
            "sr_lookback_h1_bars",
            "obstacle_rule",
            "max_sl_atr",
            "max_spread_atr",
            "rounding",
            "pre_entry_check",
            "confluence_reference",
            "atr_source",
            "slippage_ticks_per_side",
            "fees",
        )
        missing = [key for key in required if key not in section]
        if missing:
            raise RiskConfigError(f"risk section is missing {missing} (ENG-15)")
        for key in ("sl_buffer", "tp_extension"):
            if not isinstance(section[key], dict):
                raise RiskConfigError(f"risk.{key} must be a mapping")
        rule_version = (
            config.get("rule_version", RULE_VERSION) if "risk" in config else RULE_VERSION
        )
        return cls(
            slippage_ticks_per_side=section["slippage_ticks_per_side"],
            fees=FeeModel.from_config(section["fees"]),
            sl_pivot_level=section["sl_pivot_level"],
            sl_pivot_selection=section["sl_pivot_selection"],
            sl_fallback=section["sl_fallback"],
            sl_buffer=dict(section["sl_buffer"]),
            worst_entry=section["worst_entry"],
            min_net_rr=section["min_net_rr"],
            tp_default_r=section["tp_default_r"],
            tp_extension=dict(section["tp_extension"]),
            sr_lookback_h1_bars=section["sr_lookback_h1_bars"],
            obstacle_rule=section["obstacle_rule"],
            max_sl_atr=section["max_sl_atr"],
            max_spread_atr=section["max_spread_atr"],
            rounding=section["rounding"],
            pre_entry_check=section["pre_entry_check"],
            confluence_reference=section["confluence_reference"],
            atr_source=section["atr_source"],
            rule_version=rule_version,
        )


def load_risk_settings(path: str | Path | None = None) -> RiskSettings:
    """Load and validate the ``risk`` section of ``configs/strategy.yaml`` (or ``path``)."""
    return RiskSettings.from_config(load_strategy_config(path))


@dataclass(frozen=True)
class LeverageSettings:
    """Display-only Binance Futures leverage parameters (LEV-001...004, DEC-LEV-001).

    ``exchange`` / ``contract`` are reference labels (GEN-02: not hardcoded in logic);
    ``margin_usdt`` / ``target_loss_usdt`` default to 5 / 5 USDT in the config (LEV-002).
    Nothing here connects to any exchange.
    """

    exchange: str
    contract: str
    margin_usdt: float
    target_loss_usdt: float

    def __post_init__(self) -> None:
        for name in ("exchange", "contract"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise RiskConfigError(f"futures_leverage.{name} must be a non-empty string")
        for name in ("margin_usdt", "target_loss_usdt"):
            value = _finite_number(getattr(self, name), f"futures_leverage.{name}")
            if value <= 0:
                raise RiskConfigError(f"futures_leverage.{name} must be > 0, got {value!r}")
            object.__setattr__(self, name, value)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> LeverageSettings:
        """Build from the strategy config (the whole file or its ``futures_leverage`` section)."""
        section = config.get("futures_leverage", config)
        if not isinstance(section, dict) or not section:
            raise RiskConfigError("Missing 'futures_leverage' section in the strategy config")
        required = ("exchange", "contract", "margin_usdt", "target_loss_usdt")
        missing = [key for key in required if key not in section]
        if missing:
            raise RiskConfigError(f"futures_leverage section is missing {missing} (ENG-15)")
        return cls(**{key: section[key] for key in required})


def load_leverage_settings(path: str | Path | None = None) -> LeverageSettings:
    """Load and validate the ``futures_leverage`` section of ``configs/strategy.yaml``."""
    return LeverageSettings.from_config(load_strategy_config(path))
