"""Data objects of the SL / TP / Risk Engine (DATA_CONTRACTS §8; SL-04, TP-01...06,
RISK-001...018).

Everything here is an immutable value (ENG-11). A ``RiskPlan`` is the risk assessment of one
``TouchEvent`` (Context 06): it is computed once from information available at the touch and
never edited afterwards (ENG-32) - new information means a new touch and a new plan, never a
rewrite of an old one.

Timestamps kept apart on purpose:

- ``structure_as_of``: the latest closed H1 bar whose information builds the plan (the touch
  state, ENTRY-007) - structure, stop pivot and Dow alignment are read there;
- ``setup_created_at``: creation of the reference candidate (RISK-018) - ATR14 (RISK-013)
  and the 300-bar support / resistance window (RISK-009) are frozen there;
- ``computed_at``: when the plan is known (= the touch ``observed_at``).

A plan is an assessment, not a trade signal and not an order: it carries no order field
(ARCH-001...008) and ``alerts_enabled`` is always False in Context 07 (Signal Engine =
Context 08; live alerts also need ATR parity, SWING-017).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.models import StructureLabel
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.trendline.filters import Side


class RiskStatus(StrEnum):
    """Outcome of an assessment (DATA_CONTRACTS §8): ``VALID`` only without any reason."""

    VALID = "VALID"
    REJECTED = "REJECTED"


class RejectReason(StrEnum):
    """Machine-readable rejection codes (internal only - never in a message, TG-03)."""

    INPUTS_INCONSISTENT = "inputs_inconsistent"  # fail closed: runs / series / touch disagree
    CANDIDATE_UNKNOWN = "candidate_unknown"  # touch member not in the entry run
    CANDIDATE_NOT_ACTIVE = "candidate_not_active"  # RISK-008: expired / cancelled candidate
    DOW_NOT_ALIGNED = "dow_not_aligned"  # ENTRY-006, DOW-21: H1/H4 not both in the trade side
    STRUCTURE_UNAVAILABLE = "structure_unavailable"  # RISK-008: Dow data not READY
    ATR_INVALID = "atr_invalid"  # RISK-008, SWING-020
    SPREAD_INVALID = "spread_invalid"  # RISK-008
    PRECISION_INVALID = "precision_invalid"  # RISK-008, RISK-010: tick size disagrees
    DUPLICATE_SETUP = "duplicate_setup"  # RISK-008: setup already alerted
    STALE_TOUCH_STATE = "touch_state_stale"  # RISK-008, ENTRY-007: a newer H1 bar had closed
    SPREAD_TOO_WIDE = "spread_exceeds_max_atr"  # RISK-008: spread > 0.15 ATR
    NO_STOP_REFERENCE = "no_stop_reference"  # RISK-001: no HL / LH nor protected beyond zone
    SL_WRONG_SIDE = "sl_inside_or_wrong_side"  # RISK-008
    SL_TOO_FAR = "sl_exceeds_max_atr"  # RISK-008: stop > 4 ATR from worst-case entry
    NON_POSITIVE_RISK = "non_positive_risk"  # risk <= 0 cannot be a setup
    OBSTACLE_BEFORE_2R = "obstacle_before_2r"  # RISK-005, RISK-011
    TP_WRONG_SIDE = "tp_wrong_side"  # geometry BUY TP > entry_high, SELL TP < entry_low
    TP_NOT_POSITIVE = "tp_not_positive"  # a SELL target at or below zero is not a price
    COST_MODEL_INCOMPLETE = "cost_model_incomplete"  # RISK-004, RISK-007, RISK-014
    RR_BELOW_MIN = "net_rr_below_min"  # RISK-004
    SL_TP_REACHED_BEFORE_ENTRY = "sl_tp_reached_before_entry"  # ENTRY-005, RISK-017
    VOLATILITY_BELOW_MEDIAN = "volatility_below_median"  # TLV1-004: ATR14 < 30-day median
    VOLATILITY_UNAVAILABLE = "volatility_unavailable"  # TLV1-004: < 10 days of ATR14


class StopSource(StrEnum):
    """Where the stop pivot comes from (RISK-001; DATA_CONTRACTS §8 ``sl_source``)."""

    STRUCTURAL = "STRUCTURAL"  # latest confirmed Structural HL / LH beyond the zone (RISK-015)
    PROTECTED_FALLBACK = "PROTECTED_FALLBACK"  # active Protected HL / LH beyond the zone


class TargetRule(StrEnum):
    """Which branch of RISK-006 / RISK-012 produced ``tp_price``."""

    TP_2R = "TP_2R"
    TP_EXTENDED = "TP_EXTENDED"  # L - 0.10 ATR (BUY) / L + 0.10 ATR (SELL), >= 2.5R net
    TP_4R_CAP = "TP_4R_CAP"  # extension capped at net 4R
    TP_NET_FIXED = "TP_NET_FIXED"  # TLV1-006: target at a fixed net R (Trendline V1: 4R)


# DEC-STRAT-008 (TLV1-005 / 006): Trendline V1 plans place the stop at a multiple of ATR14
# from the worst-case entry - no stop pivot exists, so ``stop`` / ``sl_buffer`` are None.
ATR_STOP_ALGORITHM = "tlv1_atr_stop_net_rr"


class PreEntryHit(StrEnum):
    """What a closed bar reached before the entry (ENTRY-005, RISK-017)."""

    SL = "SL"
    TP = "TP"


def _digest(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def plan_id(
    touch_event_id: str,
    risk_params_hash: str,
    entry_config_hash: str,
    dow_config_hash: str = "",
    swing_params_hash: str = "",
) -> str:
    """Deterministic plan id: same touch + same parameters of every layer -> same id (ENG-31).

    The Dow and Swing parameter hashes are part of the id (review R2, Prompt #14): another
    Dow configuration can change the structure and the stop for the same touch id.
    """
    return _digest(
        "risk_",
        touch_event_id,
        risk_params_hash,
        entry_config_hash,
        dow_config_hash,
        swing_params_hash,
    )


def _iso(t: pd.Timestamp | None) -> str | None:
    return None if t is None else require_utc(t).isoformat()


@dataclass(frozen=True)
class StopReference:
    """The pivot the stop is placed beyond (RISK-001, RISK-015, SL-04).

    Kept apart from the candidate's protected pivot on purpose: the stop pivot and the
    protection need not be the same pivot (SL-04). ``protected_id`` is set only for the
    ``PROTECTED_FALLBACK`` source.
    """

    source: StopSource
    swing_id: str
    kind: PivotKind
    label: StructureLabel
    price: float
    pivot_time: pd.Timestamp
    pivot_bar_index: int
    confirmed_at: pd.Timestamp
    protected_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "pivot_time", require_utc(self.pivot_time, "pivot_time"))
        object.__setattr__(self, "confirmed_at", require_utc(self.confirmed_at, "confirmed_at"))
        if (self.source is StopSource.PROTECTED_FALLBACK) != (self.protected_id is not None):
            raise ValueError("protected_id is set exactly for the protected fallback")

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record."""
        return {
            "source": self.source.value,
            "swing_id": self.swing_id,
            "kind": self.kind.value,
            "label": self.label.value,
            "price": self.price,
            "pivot_time": _iso(self.pivot_time),
            "pivot_bar_index": self.pivot_bar_index,
            "confirmed_at": _iso(self.confirmed_at),
            "protected_id": self.protected_id,
        }


@dataclass(frozen=True)
class OpposingLevel:
    """A confirmed Structural pivot on the opposing side of the entry (RISK-009).

    BUY: a HIGH above the worst-case entry (resistance); SELL: a LOW below it (support).
    """

    swing_id: str
    kind: PivotKind
    label: StructureLabel
    price: float
    pivot_bar_index: int
    confirmed_at: pd.Timestamp

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmed_at", require_utc(self.confirmed_at, "confirmed_at"))

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record."""
        return {
            "swing_id": self.swing_id,
            "kind": self.kind.value,
            "label": self.label.value,
            "price": self.price,
            "pivot_bar_index": self.pivot_bar_index,
            "confirmed_at": _iso(self.confirmed_at),
        }


@dataclass(frozen=True)
class RiskPlan:
    """Risk assessment of one touch (DATA_CONTRACTS §8 ``RiskPlan``).

    Prices are the broker's ``symbol`` prices (MT5, ``price_basis`` = candle basis): BUY entry
    band = Ask, BUY SL / TP = Bid levels; SELL entry band = Bid, SELL SL / TP = Ask levels
    (DOW-18, RISK-010). They are not prices of any other instrument (Binance XAUUSDT: Q-105).

    Fields that could not be computed (input rejected before that step) are ``None``.
    ``rr_net`` / ``risk_net`` / ``reward_net`` exist only with a complete cost model; the
    ``*_excl_fees`` figures (spread + slippage only) are audit values and never a validated
    net R:R (RISK-007). ``status`` is ``VALID`` exactly when ``reject_reasons`` is empty.
    """

    plan_id: str
    touch_event_id: str
    zone_id: str
    candidate_ids: tuple[str, ...]
    reference_candidate_id: str | None
    sources: tuple[str, ...]
    symbol: str
    timeframe: Timeframe
    side: Side
    status: RiskStatus
    reject_reasons: tuple[str, ...]
    notes: tuple[str, ...]
    computed_at: pd.Timestamp
    structure_as_of: pd.Timestamp
    setup_created_at: pd.Timestamp | None
    observation_kind: str
    price_basis: str
    entry_low: float
    entry_high: float
    worst_entry: float
    spread: float
    atr14: float | None
    tick_size: float
    slippage_per_side: float
    fee_entry_rate: float | None
    fee_exit_rate: float | None
    cost_model_complete: bool
    protected_id: str | None
    stop: StopReference | None
    sl_buffer: float | None
    sl_price_raw: float | None
    sl_price: float | None
    sl_distance: float | None
    sl_distance_atr: float | None
    spread_atr: float | None
    risk_gross: float | None
    risk_net: float | None
    risk_net_excl_fees: float | None
    opposing_levels: tuple[OpposingLevel, ...]
    obstacles: tuple[OpposingLevel, ...]
    tp_2r_price: float | None
    tp_4r_price: float | None
    extension_level: OpposingLevel | None
    tp_ext_price: float | None
    tp_price: float | None
    tp_rule: TargetRule | None
    reward_gross: float | None
    reward_net: float | None
    reward_net_excl_fees: float | None
    rr_gross: float | None
    rr_net: float | None
    rr_net_excl_fees: float | None
    pre_entry_hit: PreEntryHit | None
    pre_entry_hit_bar_time: pd.Timestamp | None
    rule_version: str
    algorithm_id: str
    risk_params_hash: str
    entry_config_hash: str
    dow_config_hash: str
    alerts_enabled: bool = False

    def __post_init__(self) -> None:
        for name in ("computed_at", "structure_as_of"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        for name in ("setup_created_at", "pre_entry_hit_bar_time"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, require_utc(value, name))
        if self.structure_as_of > self.computed_at:
            raise ValueError("a plan cannot rest on structure later than its computation")
        if self.setup_created_at is not None and self.setup_created_at > self.structure_as_of:
            raise ValueError("the setup cannot be created after the structure it is read on")
        if (self.status is RiskStatus.VALID) == bool(self.reject_reasons):
            raise ValueError("status is VALID exactly when there is no reject reason")
        if not self.entry_low <= self.entry_high:
            raise ValueError("entry_low must be <= entry_high (ENTRY-008)")
        if self.alerts_enabled:
            raise ValueError("Context 07 never enables alerts (Signal Engine, SWING-017)")
        if self.status is RiskStatus.VALID:
            needed = [self.sl_price, self.tp_price, self.rr_net, self.tp_rule]
            if self.algorithm_id != ATR_STOP_ALGORITHM:  # ATR stop: no pivot (DEC-STRAT-008)
                needed.append(self.stop)
            if any(v is None for v in needed) or not self.cost_model_complete:
                raise ValueError(
                    "a VALID plan has SL, TP, net R:R, a stop reference (pivot stops) and a "
                    "complete cost model"
                )
            assert self.sl_price is not None and self.tp_price is not None
            if self.side is Side.BUY:
                ordered = self.sl_price < self.entry_low <= self.entry_high < self.tp_price
            else:
                ordered = self.tp_price < self.entry_low <= self.entry_high < self.sl_price
            if not ordered:
                raise ValueError("a VALID plan needs SL < entry < TP (BUY) / TP < entry < SL")

    @property
    def is_valid(self) -> bool:
        """True when every RISK rule passed."""
        return self.status is RiskStatus.VALID

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe audit record (reasons / sources are internal, never sent - TG-03)."""
        return {
            "plan_id": self.plan_id,
            "touch_event_id": self.touch_event_id,
            "zone_id": self.zone_id,
            "candidate_ids": list(self.candidate_ids),
            "reference_candidate_id": self.reference_candidate_id,
            "sources": list(self.sources),
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "side": self.side.value,
            "status": self.status.value,
            "reject_reasons": list(self.reject_reasons),
            "notes": list(self.notes),
            "computed_at": _iso(self.computed_at),
            "structure_as_of": _iso(self.structure_as_of),
            "setup_created_at": _iso(self.setup_created_at),
            "observation_kind": self.observation_kind,
            "price_basis": self.price_basis,
            "entry_low": self.entry_low,
            "entry_high": self.entry_high,
            "worst_entry": self.worst_entry,
            "spread": self.spread,
            "atr14": self.atr14,
            "tick_size": self.tick_size,
            "slippage_per_side": self.slippage_per_side,
            "fee_entry_rate": self.fee_entry_rate,
            "fee_exit_rate": self.fee_exit_rate,
            "cost_model_complete": self.cost_model_complete,
            "protected_id": self.protected_id,
            "stop": None if self.stop is None else self.stop.to_dict(),
            "sl_buffer": self.sl_buffer,
            "sl_price_raw": self.sl_price_raw,
            "sl_price": self.sl_price,
            "sl_distance": self.sl_distance,
            "sl_distance_atr": self.sl_distance_atr,
            "spread_atr": self.spread_atr,
            "risk_gross": self.risk_gross,
            "risk_net": self.risk_net,
            "risk_net_excl_fees": self.risk_net_excl_fees,
            "opposing_levels": [lv.to_dict() for lv in self.opposing_levels],
            "obstacles": [lv.to_dict() for lv in self.obstacles],
            "tp_2r_price": self.tp_2r_price,
            "tp_4r_price": self.tp_4r_price,
            "extension_level": (
                None if self.extension_level is None else self.extension_level.to_dict()
            ),
            "tp_ext_price": self.tp_ext_price,
            "tp_price": self.tp_price,
            "tp_rule": None if self.tp_rule is None else self.tp_rule.value,
            "reward_gross": self.reward_gross,
            "reward_net": self.reward_net,
            "reward_net_excl_fees": self.reward_net_excl_fees,
            "rr_gross": self.rr_gross,
            "rr_net": self.rr_net,
            "rr_net_excl_fees": self.rr_net_excl_fees,
            "pre_entry_hit": None if self.pre_entry_hit is None else self.pre_entry_hit.value,
            "pre_entry_hit_bar_time": _iso(self.pre_entry_hit_bar_time),
            "rule_version": self.rule_version,
            "algorithm_id": self.algorithm_id,
            "risk_params_hash": self.risk_params_hash,
            "entry_config_hash": self.entry_config_hash,
            "dow_config_hash": self.dow_config_hash,
            "alerts_enabled": self.alerts_enabled,
        }
