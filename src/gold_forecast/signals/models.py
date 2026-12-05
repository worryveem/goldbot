"""Data objects of the Signal Engine (DATA_CONTRACTS §9; SIGNAL-001...006, TG-02...10).

Everything here is an immutable value (ENG-11). One ``SignalDecision`` is recorded per setup
identity (= the ``zone_id`` of its first touch, SIGNAL-001) and never edited afterwards
(SIGNAL-003, ENG-32). A decision is one of:

- ``READY``: the Risk plan is VALID and every live safety gate passed -> its ``TradeSignal``
  may be handed to the Telegram layer (Context 09);
- ``BLOCKED``: the Risk plan is VALID but a safety gate failed (quote freshness UNRESOLVED,
  not a live quote, processed too late, ATR parity unverified, inconsistent input) -> the
  ``TradeSignal`` is kept for audit and is **never** delivered (SIGNAL-004);
- ``REJECTED``: the Risk plan is REJECTED (its reason codes are kept as ``risk_reasons``);
- ``SUPPRESSED_DUPLICATE``: transient answer for a touch whose zone or candidates were already
  decided - never stored as a new decision.

Nothing here sends a message or places an order (ARCH-001...008, TG-01, TG-06).
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.entry.touch import ObservationKind, TouchLedger
from gold_forecast.strategy.risk.leverage import FuturesLeverage
from gold_forecast.strategy.risk.models import RejectReason
from gold_forecast.strategy.trendline.filters import Side


class SignalOutcome(StrEnum):
    """Result of processing one first touch (internal - never in a message, TG-03)."""

    READY = "READY"
    BLOCKED = "BLOCKED"
    REJECTED = "REJECTED"
    SUPPRESSED_DUPLICATE = "SUPPRESSED_DUPLICATE"


class GateReason(StrEnum):
    """Safety-gate / consistency codes of a strategically valid setup (fail closed)."""

    QUOTE_FRESHNESS_UNRESOLVED = "quote_freshness_unresolved"  # Q-074: max age is null
    OBSERVATION_NOT_LIVE_QUOTE = "observation_not_live_quote"  # SIGNAL-004: bar replay
    PROCESSED_LATE = "processed_late"  # SIGNAL-004, TREND-006: older than the age limit
    OBSERVATION_AFTER_PROCESSING = "observation_after_processing"  # clock / input error
    ATR_PARITY_UNVERIFIED = "atr_parity_unverified"  # SWING-017: live alerts disabled
    PLAN_TOUCH_MISMATCH = "plan_touch_mismatch"  # plan of another touch
    TREND_STATE_INCONSISTENT = "trend_state_inconsistent"  # H1/H4 not in the side's direction
    LEVERAGE_UNAVAILABLE = "leverage_unavailable"  # LEV-002 refused the prices
    INPUTS_UNVERIFIED = "inputs_unverified"  # technical: Risk inputs blocked (not stored)
    SYMBOL_MISMATCH = "symbol_mismatch"  # technical: touch of another symbol (not stored)
    # owner decision Q-109 (k), 2026-12-03: a touch read on a state older than the latest
    # closed H1 bar (Risk touch_state_stale) is technical: not stored, zone not consumed
    TOUCH_STATE_STALE = "touch_state_stale"


_GATE_CODES = frozenset(g.value for g in GateReason)
_RISK_CODES = frozenset(r.value for r in RejectReason)
_OBSERVATION_KINDS = frozenset(k.value for k in ObservationKind)


class SignalStatus(StrEnum):
    """Delivery status of a ``TradeSignal`` (DATA_CONTRACTS §9). Context 08 only creates;
    ``NOTIFYING`` / ``NOTIFIED`` / ``NOTIFY_FAILED`` belong to the Telegram layer (Context 09)."""

    CREATED = "CREATED"


def _digest(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def signal_id(symbol: str, timeframe: Timeframe, setup_identity: str) -> str:
    """Deterministic signal id from the setup identity. Implements SIGNAL-001 (TG-09).

    Same zone -> same id on every polling, retry, restart or replay; no wall clock, no
    process-local value. The zone id already encodes side, leg, sources and structural
    references of its members (ENTRY-004, ENTRY-013).
    """
    return _digest("sig_", symbol, timeframe.value, setup_identity)


def trend_label(state: TrendState) -> str:
    """``UPTREND`` / ``DOWNTREND`` (TG-02 label, DEC-PACK §4) - only for a confirmed trend."""
    if state is TrendState.UP:
        return "UPTREND"
    if state is TrendState.DOWN:
        return "DOWNTREND"
    raise ValueError(f"no trend label for {state.value} (no signal outside UP / DOWN)")


def _iso(t: pd.Timestamp | None) -> str | None:
    return None if t is None else require_utc(t).isoformat()


def _ts(v: str | None) -> pd.Timestamp | None:
    return None if v is None else pd.Timestamp(v)


def leverage_from_dict(data: dict[str, Any]) -> FuturesLeverage:
    """Rebuild a ``FuturesLeverage`` from its ``to_dict`` output (store restore)."""
    return FuturesLeverage(
        exchange=data["exchange"],
        contract=data["contract"],
        side=Side(data["side"]),
        entry_price=float(data["entry_price"]),
        sl_price=float(data["sl_price"]),
        margin_usdt=float(data["margin_usdt"]),
        target_loss_usdt=float(data["target_loss_usdt"]),
        distance_ratio=float(data["distance_ratio"]),
        leverage_theoretical=float(data["leverage_theoretical"]),
        notional_usdt=float(data["notional_usdt"]),
        computed_at=pd.Timestamp(data["computed_at"]),
        formula_version=data["formula_version"],
        includes_costs=bool(data["includes_costs"]),
    )


@dataclass(frozen=True)
class TradeSignal:
    """One strategic signal (DATA_CONTRACTS §9). Display fields come straight from the
    ``RiskPlan`` (no recomputation of SL / TP / zone - ARC-07); ``leverage`` uses the
    worst-case entry and the rounded SL (SIGNAL-006). Internal fields (timeframe, sources,
    reasons) are for storage only and never go into a message (TG-03, TG-04).

    Prices are the broker ``symbol`` prices on ``price_basis`` (Q-105: no conversion).
    """

    signal_id: str
    setup_identity: str
    symbol: str
    side: Side
    trend_label: str
    entry_low: float
    entry_high: float
    sl_price: float
    tp_price: float
    rr: float
    rr_gross: float
    leverage: FuturesLeverage
    timeframe: Timeframe
    direction_timeframe: Timeframe
    h1_trend: TrendState
    h4_trend: TrendState
    sources: tuple[str, ...]
    candidate_ids: tuple[str, ...]
    reference_candidate_id: str
    plan_id: str
    touch_event_id: str
    setup_created_at: pd.Timestamp
    touched_at: pd.Timestamp
    structure_as_of: pd.Timestamp
    observation_kind: str
    price_basis: str
    tp_rule: str
    rule_version: str
    config_hash: str
    status: SignalStatus = SignalStatus.CREATED

    def __post_init__(self) -> None:
        for name in ("setup_created_at", "touched_at", "structure_as_of"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        if not self.setup_created_at <= self.structure_as_of <= self.touched_at:
            raise ValueError("need setup_created_at <= structure_as_of <= touched_at")
        if self.trend_label != trend_label(self.side.trend):
            raise ValueError("trend label must match the side (UPTREND BUY / DOWNTREND SELL)")
        if self.side is Side.BUY:
            ordered = self.sl_price < self.entry_low <= self.entry_high < self.tp_price
        else:
            ordered = self.tp_price < self.entry_low <= self.entry_high < self.sl_price
        if not ordered:
            raise ValueError("a signal needs SL < entry < TP (BUY) / TP < entry < SL (SELL)")
        if self.leverage.side is not self.side or self.leverage.includes_costs:
            raise ValueError("leverage must be the theoretical value of the same side")
        # review R4 (Prompt #16): restored content is checked as strictly as built content
        numbers = (self.entry_low, self.entry_high, self.sl_price, self.tp_price, self.rr)
        if not all(math.isfinite(v) for v in (*numbers, self.rr_gross)) or self.rr <= 0:
            raise ValueError("signal prices and R:R must be finite, R:R > 0")
        worst = self.entry_high if self.side is Side.BUY else self.entry_low
        if self.leverage.entry_price != worst or self.leverage.sl_price != self.sl_price:
            raise ValueError("SIGNAL-006: leverage uses the worst-case entry and the rounded SL")
        if self.observation_kind not in _OBSERVATION_KINDS:
            raise ValueError(f"unknown observation kind {self.observation_kind!r}")

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record (internal storage)."""
        return {
            "signal_id": self.signal_id,
            "setup_identity": self.setup_identity,
            "symbol": self.symbol,
            "side": self.side.value,
            "trend_label": self.trend_label,
            "entry_low": self.entry_low,
            "entry_high": self.entry_high,
            "sl_price": self.sl_price,
            "tp_price": self.tp_price,
            "rr": self.rr,
            "rr_gross": self.rr_gross,
            "leverage": self.leverage.to_dict(),
            "timeframe": self.timeframe.value,
            "direction_timeframe": self.direction_timeframe.value,
            "h1_trend": self.h1_trend.value,
            "h4_trend": self.h4_trend.value,
            "sources": list(self.sources),
            "candidate_ids": list(self.candidate_ids),
            "reference_candidate_id": self.reference_candidate_id,
            "plan_id": self.plan_id,
            "touch_event_id": self.touch_event_id,
            "setup_created_at": _iso(self.setup_created_at),
            "touched_at": _iso(self.touched_at),
            "structure_as_of": _iso(self.structure_as_of),
            "observation_kind": self.observation_kind,
            "price_basis": self.price_basis,
            "tp_rule": self.tp_rule,
            "rule_version": self.rule_version,
            "config_hash": self.config_hash,
            "status": self.status.value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TradeSignal:
        """Rebuild from ``to_dict`` output; invalid content raises (fail closed)."""
        return cls(
            signal_id=data["signal_id"],
            setup_identity=data["setup_identity"],
            symbol=data["symbol"],
            side=Side(data["side"]),
            trend_label=data["trend_label"],
            entry_low=float(data["entry_low"]),
            entry_high=float(data["entry_high"]),
            sl_price=float(data["sl_price"]),
            tp_price=float(data["tp_price"]),
            rr=float(data["rr"]),
            rr_gross=float(data["rr_gross"]),
            leverage=leverage_from_dict(data["leverage"]),
            timeframe=Timeframe.parse(data["timeframe"]),
            direction_timeframe=Timeframe.parse(data["direction_timeframe"]),
            h1_trend=TrendState(data["h1_trend"]),
            h4_trend=TrendState(data["h4_trend"]),
            sources=tuple(data["sources"]),
            candidate_ids=tuple(data["candidate_ids"]),
            reference_candidate_id=data["reference_candidate_id"],
            plan_id=data["plan_id"],
            touch_event_id=data["touch_event_id"],
            setup_created_at=pd.Timestamp(data["setup_created_at"]),
            touched_at=pd.Timestamp(data["touched_at"]),
            structure_as_of=pd.Timestamp(data["structure_as_of"]),
            observation_kind=data["observation_kind"],
            price_basis=data["price_basis"],
            tp_rule=data["tp_rule"],
            rule_version=data["rule_version"],
            config_hash=data["config_hash"],
            status=SignalStatus(data["status"]),
        )


@dataclass(frozen=True)
class SignalDecision:
    """The decision taken for one setup identity (SIGNAL-001...004). Immutable.

    ``signal`` is present exactly when the Risk plan was VALID (``READY`` or ``BLOCKED``);
    only ``READY`` is deliverable. ``processed_at`` is supplied by the caller (the edge clock
    in live, the observation time in replay) - the decision logic never reads a clock.
    """

    decision_id: str
    setup_identity: str
    symbol: str
    timeframe: Timeframe
    side: Side
    touch_event_id: str
    plan_id: str
    candidate_ids: tuple[str, ...]
    outcome: SignalOutcome
    gate_reasons: tuple[str, ...]
    risk_reasons: tuple[str, ...]
    observed_at: pd.Timestamp
    processed_at: pd.Timestamp
    structure_as_of: pd.Timestamp
    observation_kind: str
    signal: TradeSignal | None
    rule_version: str
    config_hash: str

    def __post_init__(self) -> None:
        for name in ("observed_at", "processed_at", "structure_as_of"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        o = self.outcome
        if o is SignalOutcome.READY:
            if self.gate_reasons or self.risk_reasons or self.signal is None:
                raise ValueError("a READY decision has its TradeSignal and no reason")
        elif o is SignalOutcome.BLOCKED:
            # the signal may be absent when the inconsistency prevented building it
            if not self.gate_reasons or self.risk_reasons:
                raise ValueError("a BLOCKED decision has gate reasons and no risk reason")
        elif o is SignalOutcome.REJECTED:
            if not self.risk_reasons or self.signal is not None:
                raise ValueError("a REJECTED decision keeps the Risk reasons and no signal")
        elif self.signal is not None:
            raise ValueError("a suppressed duplicate carries no signal")
        self._check_content()

    def _check_content(self) -> None:
        """Cross-field invariants (review R4, Prompt #16): identity, codes, live-only READY."""
        if self.decision_id != signal_id(self.symbol, self.timeframe, self.setup_identity):
            raise ValueError("decision_id must be signal_id(symbol, timeframe, setup_identity)")
        if self.observation_kind not in _OBSERVATION_KINDS:
            raise ValueError(f"unknown observation kind {self.observation_kind!r}")
        if unknown := set(self.gate_reasons) - _GATE_CODES:
            raise ValueError(f"unknown gate reason codes {sorted(unknown)}")
        if unknown := set(self.risk_reasons) - _RISK_CODES:
            raise ValueError(f"unknown risk reason codes {sorted(unknown)}")
        if self.outcome is SignalOutcome.READY and (
            self.observation_kind != ObservationKind.QUOTE.value
            or self.observed_at > self.processed_at
        ):
            raise ValueError("SIGNAL-004: READY needs a live quote observed before processing")
        s = self.signal
        if s is not None and (
            s.signal_id != self.decision_id
            or s.setup_identity != self.setup_identity
            or s.symbol != self.symbol
            or s.side is not self.side
            or s.timeframe is not self.timeframe
            or s.touch_event_id != self.touch_event_id
            or s.plan_id != self.plan_id
            or tuple(s.candidate_ids) != tuple(self.candidate_ids)
            or s.touched_at != self.observed_at
            or s.structure_as_of != self.structure_as_of
            or s.observation_kind != self.observation_kind
        ):
            raise ValueError("the TradeSignal must describe the same setup as its decision")

    @property
    def deliverable(self) -> bool:
        """True only for ``READY`` (the only input Context 09 may send)."""
        return self.outcome is SignalOutcome.READY

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe audit record (reasons are internal - TG-03)."""
        return {
            "decision_id": self.decision_id,
            "setup_identity": self.setup_identity,
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "side": self.side.value,
            "touch_event_id": self.touch_event_id,
            "plan_id": self.plan_id,
            "candidate_ids": list(self.candidate_ids),
            "outcome": self.outcome.value,
            "gate_reasons": list(self.gate_reasons),
            "risk_reasons": list(self.risk_reasons),
            "observed_at": _iso(self.observed_at),
            "processed_at": _iso(self.processed_at),
            "structure_as_of": _iso(self.structure_as_of),
            "observation_kind": self.observation_kind,
            "signal": None if self.signal is None else self.signal.to_dict(),
            "rule_version": self.rule_version,
            "config_hash": self.config_hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SignalDecision:
        """Rebuild from ``to_dict`` output; invalid content raises (fail closed)."""
        sig = data["signal"]
        return cls(
            decision_id=data["decision_id"],
            setup_identity=data["setup_identity"],
            symbol=data["symbol"],
            timeframe=Timeframe.parse(data["timeframe"]),
            side=Side(data["side"]),
            touch_event_id=data["touch_event_id"],
            plan_id=data["plan_id"],
            candidate_ids=tuple(data["candidate_ids"]),
            outcome=SignalOutcome(data["outcome"]),
            gate_reasons=tuple(data["gate_reasons"]),
            risk_reasons=tuple(data["risk_reasons"]),
            observed_at=pd.Timestamp(data["observed_at"]),
            processed_at=pd.Timestamp(data["processed_at"]),
            structure_as_of=pd.Timestamp(data["structure_as_of"]),
            observation_kind=data["observation_kind"],
            signal=None if sig is None else TradeSignal.from_dict(sig),
            rule_version=data["rule_version"],
            config_hash=data["config_hash"],
        )


@dataclass(frozen=True)
class SignalLedger:
    """De-duplication state of one symbol (SIGNAL-001, SIGNAL-002, TG-05). Immutable.

    ``params_hash`` = ``SignalSettings.ledger_hash`` (rule identity without the quote age
    limit); each decision keeps its own full ``config_hash``.
    ``decisions`` in processing order; ``consumed`` = every candidate of a decided zone (a
    first touch consumes its zone whatever the outcome - SIGNAL-002). ``add`` returns a new
    ledger. ``touch_ledger()`` gives the Entry ``TouchLedger`` to resume touch detection
    after a restart. Persisted by ``SignalStore`` (SIGNAL-005); this class does no I/O.
    """

    symbol: str
    params_hash: str
    decisions: tuple[SignalDecision, ...] = ()
    _by_identity: dict[str, SignalDecision] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        index: dict[str, SignalDecision] = {}
        seen: set[str] = set()
        for d in self.decisions:
            if d.setup_identity in index:
                raise ValueError(f"duplicate decision for {d.setup_identity}")
            if d.symbol != self.symbol:
                raise ValueError("ledger decisions must share its symbol")
            if d.outcome is SignalOutcome.SUPPRESSED_DUPLICATE:
                raise ValueError("duplicates are never stored as decisions")
            if seen & set(d.candidate_ids):  # review R4: SIGNAL-002 also on restored content
                raise ValueError("a candidate belongs to two decided zones (SIGNAL-002)")
            seen.update(d.candidate_ids)
            index[d.setup_identity] = d
        object.__setattr__(self, "_by_identity", index)

    @property
    def consumed(self) -> frozenset[str]:
        """Candidates of every decided zone (never signalled again)."""
        return frozenset(c for d in self.decisions for c in d.candidate_ids)

    @property
    def touch_event_ids(self) -> frozenset[str]:
        """First-touch ids already decided."""
        return frozenset(d.touch_event_id for d in self.decisions)

    @property
    def setup_identities(self) -> frozenset[str]:
        """Decided setup identities (zone ids)."""
        return frozenset(self._by_identity)

    def get(self, setup_identity: str) -> SignalDecision | None:
        """The decision recorded for ``setup_identity`` (None if never decided)."""
        return self._by_identity.get(setup_identity)

    def add(self, decision: SignalDecision) -> SignalLedger:
        """Record a new decision; a second decision for the same setup or for a consumed
        candidate is refused (``ValueError``)."""
        if decision.outcome is SignalOutcome.SUPPRESSED_DUPLICATE:
            raise ValueError("duplicates are never stored as decisions")
        if decision.setup_identity in self._by_identity:
            raise ValueError(f"setup {decision.setup_identity} already decided")
        if set(decision.candidate_ids) & self.consumed:
            raise ValueError("a candidate of this zone was already consumed (SIGNAL-002)")
        return SignalLedger(self.symbol, self.params_hash, self.decisions + (decision,))

    def touch_ledger(self) -> TouchLedger:
        """Entry ``TouchLedger`` equivalent (resume touch detection after a restart)."""
        return TouchLedger(event_ids=self.touch_event_ids, consumed=self.consumed)

    def ready(self) -> tuple[SignalDecision, ...]:
        """Deliverable decisions in processing order (input of Context 09)."""
        return tuple(d for d in self.decisions if d.deliverable)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe snapshot."""
        return {
            "schema": "signal_ledger/v1",
            "symbol": self.symbol,
            "params_hash": self.params_hash,
            "decisions": [d.to_dict() for d in self.decisions],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SignalLedger:
        """Rebuild from ``to_dict`` output; invalid content raises (fail closed)."""
        if data.get("schema") != "signal_ledger/v1":
            raise ValueError(f"unknown signal ledger schema {data.get('schema')!r}")
        return cls(
            symbol=data["symbol"],
            params_hash=data["params_hash"],
            decisions=tuple(SignalDecision.from_dict(d) for d in data["decisions"]),
        )
