"""Signal Engine V1.1 (Context 08): first touch + Risk plan + safety gates -> SignalDecision.

Input (read only, never recomputed - ENG-13, ARC-07): ``TouchEvent`` (Entry touch layer),
the ``RiskEngine`` of the same H1 runs, the H1 ``EntryRunResult`` (trend states at the touch
state, ATR parity status) and the leverage settings. Output: one immutable
``SignalDecision`` per setup identity, recorded in a ``SignalLedger``.

Order of one decision (``decide`` is pure; ``SignalEngine.process`` adds the ledger):

1. Setup identity = ``zone_id`` of the first touch (SIGNAL-001). Already decided -> the stored
   decision is returned unchanged (polling / retry / restart / replay: no second decision).
   A touch whose candidates were consumed by another zone -> ``SUPPRESSED_DUPLICATE`` (not
   stored).
2. The first touch consumes the zone whatever the outcome (SIGNAL-002); no later
   reconsideration of the same setup.
3. Risk plan REJECTED -> ``REJECTED`` with the Risk reason codes (never upgraded).
4. Risk plan VALID -> ``TradeSignal`` built from the plan (no recomputation; leverage on the
   worst-case entry and rounded SL - SIGNAL-006); then the safety gates (SIGNAL-004):
   live quote observation only, quote age limit resolved (Q-074 - ``null`` fails closed),
   processed within that limit (never late, TREND-006), ATR parity PASSED (SWING-017).
   All pass -> ``READY`` (deliverable); otherwise ``BLOCKED`` (kept for audit, never sent).

``processed_at`` is supplied by the caller (edge clock live, observation time in replay);
the logic reads no clock, network or file (ENG-12). Persistence is injected by the caller
(``persist=`` callback, e.g. ``SignalStore.record``) and runs **before** the engine adopts the
new ledger (review R3, Prompt #16): a failed write leaves nothing decided. Nothing is sent, no
order exists (ARCH-001...008, TG-01, TG-06).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from gold_forecast.market_data.manifest import AtrParityStatus
from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES, require_utc
from gold_forecast.signals.models import (
    GateReason,
    SignalDecision,
    SignalLedger,
    SignalOutcome,
    TradeSignal,
    signal_id,
    trend_label,
)
from gold_forecast.signals.settings import SignalSettings
from gold_forecast.strategy.entry.engine import EntryRunResult
from gold_forecast.strategy.entry.models import EntryState
from gold_forecast.strategy.entry.touch import ObservationKind, TouchEvent
from gold_forecast.strategy.risk.engine import RiskEngine
from gold_forecast.strategy.risk.leverage import compute_futures_leverage
from gold_forecast.strategy.risk.models import RejectReason, RiskPlan
from gold_forecast.strategy.risk.settings import LeverageSettings


def live_gate_reasons(
    touch: TouchEvent,
    *,
    processed_at: pd.Timestamp,
    settings: SignalSettings,
    atr_parity_status: str,
) -> tuple[str, ...]:
    """Safety gates of a strategically valid setup. Implements SIGNAL-004 (TREND-006, Q-074,
    SWING-017).

    - only a live quote observation can become a deliverable signal (closed-bar touches are
      replay / backtest simulations);
    - the quote age limit must be resolved (``quote.max_age_seconds`` not null) - else
      nothing is deliverable (fail closed, no invented limit);
    - ``processed_at - observed_at`` must not exceed the limit (never late);
    - the observation cannot be after the processing instant (clock / input error);
    - live alerts need the ATR parity test PASSED.
    """
    reasons: list[str] = []
    if touch.observation_kind is not ObservationKind.QUOTE:
        reasons.append(GateReason.OBSERVATION_NOT_LIVE_QUOTE.value)
    seen = touch.observed_at
    if seen > processed_at:
        reasons.append(GateReason.OBSERVATION_AFTER_PROCESSING.value)
    if settings.quote_max_age_seconds is None:
        reasons.append(GateReason.QUOTE_FRESHNESS_UNRESOLVED.value)
    elif (processed_at - seen) > pd.Timedelta(seconds=settings.quote_max_age_seconds):
        reasons.append(GateReason.PROCESSED_LATE.value)
    if atr_parity_status != AtrParityStatus.PASSED.value:
        reasons.append(GateReason.ATR_PARITY_UNVERIFIED.value)
    return tuple(reasons)


def plan_matches_touch(plan: RiskPlan, touch: TouchEvent) -> bool:
    """True when ``plan`` was computed for exactly this observation of ``touch`` (D-019).

    ``touch_event_id`` does not depend on the quote (one id per zone, ENTRY-010), so it alone
    cannot bind a plan to a touch: a plan of an earlier quote of the same zone would carry a
    stale band / spread (review R2, Prompt #16). The plan copies these fields from its touch
    (Risk ``finish``), so exact equality is expected.
    """
    return (
        plan.touch_event_id == touch.touch_event_id
        and plan.zone_id == touch.zone_id
        and plan.symbol == touch.symbol
        and plan.side is touch.side
        and plan.timeframe is touch.timeframe
        and touch.timeframe in EXECUTION_TIMEFRAMES  # H1 or M15 (DEC-M15-001)
        and tuple(plan.candidate_ids) == tuple(touch.candidate_ids)
        and plan.computed_at == touch.observed_at
        and plan.structure_as_of == touch.state_as_of
        and plan.entry_low == touch.entry_low
        and plan.entry_high == touch.entry_high
        and plan.observation_kind == touch.observation_kind.value
        and plan.price_basis == touch.price_basis
    )


def decide(
    touch: TouchEvent,
    plan: RiskPlan,
    *,
    entry_state: EntryState,
    atr_parity_status: str,
    settings: SignalSettings,
    leverage_settings: LeverageSettings,
    processed_at: pd.Timestamp,
) -> SignalDecision:
    """Decision for the first touch of a zone. Implements SIGNAL-001...004, SIGNAL-006, TG-08.

    ``entry_state`` is the Entry state at ``touch.state_as_of`` (trend labels are read, not
    recomputed). A REJECTED plan is never upgraded (RISK-004...008); a VALID plan becomes a
    ``TradeSignal`` that is deliverable only when every gate of ``live_gate_reasons`` passes.
    """
    processed = require_utc(processed_at, "processed_at")
    sid = signal_id(touch.symbol, touch.timeframe, touch.zone_id)
    base = {
        "decision_id": sid,
        "setup_identity": touch.zone_id,
        "symbol": touch.symbol,
        "timeframe": touch.timeframe,
        "side": touch.side,
        "touch_event_id": touch.touch_event_id,
        "plan_id": plan.plan_id,
        "candidate_ids": touch.candidate_ids,
        "observed_at": touch.observed_at,
        "processed_at": processed,
        "structure_as_of": touch.state_as_of,
        "observation_kind": touch.observation_kind.value,
        "rule_version": settings.rule_version,
        "config_hash": settings.params_hash,
    }
    consistency: list[str] = []
    if not plan_matches_touch(plan, touch):
        consistency.append(GateReason.PLAN_TOUCH_MISMATCH.value)
    if consistency:
        return SignalDecision(
            outcome=SignalOutcome.BLOCKED,
            gate_reasons=tuple(consistency),
            risk_reasons=(),
            signal=None,
            **base,
        )
    if not plan.is_valid:
        return SignalDecision(
            outcome=SignalOutcome.REJECTED,
            gate_reasons=(),
            risk_reasons=plan.reject_reasons,
            signal=None,
            **base,
        )
    want = touch.side.trend
    if (
        entry_state.as_of != touch.state_as_of
        or entry_state.h1_trend is not want
        or entry_state.h4_trend is not want
    ):
        return SignalDecision(
            outcome=SignalOutcome.BLOCKED,
            gate_reasons=(GateReason.TREND_STATE_INCONSISTENT.value,),
            risk_reasons=(),
            signal=None,
            **base,
        )
    try:
        leverage = compute_futures_leverage(
            plan.side,
            plan.worst_entry,  # SIGNAL-006 (Q-099)
            plan.sl_price,  # type: ignore[arg-type]
            settings=leverage_settings,
            computed_at=plan.computed_at,
        )
    except ValueError:
        return SignalDecision(
            outcome=SignalOutcome.BLOCKED,
            gate_reasons=(GateReason.LEVERAGE_UNAVAILABLE.value,),
            risk_reasons=(),
            signal=None,
            **base,
        )
    assert plan.reference_candidate_id is not None and plan.setup_created_at is not None
    assert plan.tp_price is not None and plan.sl_price is not None and plan.tp_rule is not None
    assert plan.rr_net is not None and plan.rr_gross is not None
    signal = TradeSignal(
        signal_id=sid,
        setup_identity=touch.zone_id,
        symbol=plan.symbol,
        side=plan.side,
        trend_label=trend_label(want),
        entry_low=plan.entry_low,
        entry_high=plan.entry_high,
        sl_price=plan.sl_price,
        tp_price=plan.tp_price,
        rr=plan.rr_net,
        rr_gross=plan.rr_gross,
        leverage=leverage,
        timeframe=settings.timeframe,
        direction_timeframe=settings.direction_timeframe,
        h1_trend=entry_state.h1_trend,
        h4_trend=entry_state.h4_trend,  # type: ignore[arg-type]
        sources=plan.sources,
        candidate_ids=plan.candidate_ids,
        reference_candidate_id=plan.reference_candidate_id,
        plan_id=plan.plan_id,
        touch_event_id=touch.touch_event_id,
        setup_created_at=plan.setup_created_at,
        touched_at=touch.observed_at,
        structure_as_of=touch.state_as_of,
        observation_kind=touch.observation_kind.value,
        price_basis=plan.price_basis,
        tp_rule=plan.tp_rule.value,
        rule_version=settings.rule_version,
        config_hash=settings.params_hash,
    )
    gates = live_gate_reasons(
        touch, processed_at=processed, settings=settings, atr_parity_status=atr_parity_status
    )
    return SignalDecision(
        outcome=SignalOutcome.BLOCKED if gates else SignalOutcome.READY,
        gate_reasons=gates,
        risk_reasons=(),
        signal=signal,
        **base,
    )


@dataclass(frozen=True)
class SignalProcessing:
    """Result of ``SignalEngine.process``: the decision, whether it is new, the new ledger."""

    decision: SignalDecision
    is_new: bool
    ledger: SignalLedger


Persist = Callable[[SignalProcessing], None]


class SignalEngine:
    """Ledger-aware wrapper around ``decide`` for one symbol (SIGNAL-001...006).

    The ledger is the only state; it is replaced (never mutated) after each new decision and
    can be persisted / restored with ``SignalStore`` (SIGNAL-005). Rebuild the engine when the
    Entry / Dow runs change (the ``RiskEngine`` verifies its inputs once).

    ``process`` is serialised by a re-entrant lock (review R5, Prompt #16): concurrent calls
    for the same zone give one new decision and the stored one for the others. This guards
    one engine instance only; one store directory must have a single writer process.
    """

    def __init__(
        self,
        *,
        risk_engine: RiskEngine,
        entry_run: EntryRunResult,
        settings: SignalSettings,
        leverage_settings: LeverageSettings,
        ledger: SignalLedger | None = None,
    ) -> None:
        if entry_run.timeframe is not settings.timeframe:
            raise ValueError(
                f"Entry run on {entry_run.timeframe.value} but signal settings for "
                f"{settings.timeframe.value} (one engine per execution timeframe, DEC-M15-001)"
            )
        self.settings = settings
        self._risk = risk_engine
        self._entry = entry_run
        self._leverage = leverage_settings
        ledger = ledger or SignalLedger(entry_run.symbol, settings.ledger_hash)
        if ledger.symbol != entry_run.symbol or ledger.params_hash != settings.ledger_hash:
            raise ValueError(
                "signal ledger belongs to another symbol or parameter set (SIGNAL-005)"
            )
        self.ledger = ledger
        self._lock = threading.RLock()

    def process(
        self,
        touch: TouchEvent,
        *,
        processed_at: pd.Timestamp,
        persist: Persist | None = None,
    ) -> SignalProcessing:
        """Decide the first touch ``touch`` (idempotent). Implements SIGNAL-001...005.

        ``persist`` (e.g. ``SignalStore.record``) is called with a **new** decision before the
        engine adopts the new ledger; if it raises, the exception propagates and nothing is
        decided (the zone is not consumed in memory either), so the same touch can be retried
        (review R3, Prompt #16). Without ``persist`` the caller must record the result itself
        and rebuild the engine from the store if that write fails.

        A touch of another symbol than the ledger's is answered ``BLOCKED symbol_mismatch``
        and never stored (review R1); ``processed_at`` must be tz-aware on every path (R6).
        """
        processed = require_utc(processed_at, "processed_at")
        with self._lock:
            if touch.symbol != self.ledger.symbol:
                return SignalProcessing(
                    self._transient(touch, processed, GateReason.SYMBOL_MISMATCH),
                    False,
                    self.ledger,
                )
            known = self.ledger.get(touch.zone_id)
            if known is not None:
                return SignalProcessing(known, False, self.ledger)
            if touch.touch_event_id in self.ledger.touch_event_ids or (
                set(touch.candidate_ids) & self.ledger.consumed
            ):
                return SignalProcessing(self._transient(touch, processed, None), False, self.ledger)
            if self._risk.is_blocked:
                # technical failure, not a strategic rejection: nothing is stored or consumed
                return SignalProcessing(
                    self._transient(touch, processed, GateReason.INPUTS_UNVERIFIED),
                    False,
                    self.ledger,
                )
            plan = self._risk.assess(touch, alerted=self.ledger.setup_identities)
            if RejectReason.STALE_TOUCH_STATE.value in plan.reject_reasons:
                # Q-109 (k), owner 2026-12-03: an engine behind the latest closed H1 bar is a
                # technical state, not a Risk outcome -> not stored, zone not consumed
                return SignalProcessing(
                    self._transient(touch, processed, GateReason.TOUCH_STATE_STALE),
                    False,
                    self.ledger,
                )
            try:
                state = self._entry.state_at(touch.state_as_of, history=False)
            except ValueError:
                state = self._entry.state  # touch state outside the run: Risk rejected it
            decision = decide(
                touch,
                plan,
                entry_state=state,
                atr_parity_status=self._entry.atr_parity_status,
                settings=self.settings,
                leverage_settings=self._leverage,
                processed_at=processed,
            )
            processing = SignalProcessing(decision, True, self.ledger.add(decision))
            if persist is not None:
                persist(processing)  # raises -> ledger unchanged, nothing decided
            self.ledger = processing.ledger
            return processing

    def process_many(
        self,
        touches: list[TouchEvent] | tuple[TouchEvent, ...],
        *,
        processed_at: pd.Timestamp | None = None,
        persist: Persist | None = None,
    ) -> tuple[SignalProcessing, ...]:
        """Process touches in order; ``processed_at=None`` uses each touch's ``observed_at``
        (replay: the decision is taken when the touch is known)."""
        out = []
        for t in touches:
            when = t.observed_at if processed_at is None else processed_at
            out.append(self.process(t, processed_at=when, persist=persist))
        return tuple(out)

    def _transient(
        self, touch: TouchEvent, processed_at: pd.Timestamp, gate: GateReason | None
    ) -> SignalDecision:
        """Answer that is never stored: a duplicate (``gate`` None) or a technical block."""
        outcome = SignalOutcome.SUPPRESSED_DUPLICATE if gate is None else SignalOutcome.BLOCKED
        return SignalDecision(
            decision_id=signal_id(touch.symbol, touch.timeframe, touch.zone_id),
            setup_identity=touch.zone_id,
            symbol=touch.symbol,
            timeframe=touch.timeframe,
            side=touch.side,
            touch_event_id=touch.touch_event_id,
            plan_id="",
            candidate_ids=touch.candidate_ids,
            outcome=outcome,
            gate_reasons=() if gate is None else (gate.value,),
            risk_reasons=(),
            observed_at=touch.observed_at,
            processed_at=processed_at,
            structure_as_of=touch.state_as_of,
            observation_kind=touch.observation_kind.value,
            signal=None,
            rule_version=self.settings.rule_version,
            config_hash=self.settings.params_hash,
        )
