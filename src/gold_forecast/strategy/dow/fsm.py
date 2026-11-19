"""Dow finite state machine (DOW-21) and protected-level tracker (DOW-12, DOW-13).

Two layers, so every transition condition can be audited on its own:

1. **Pure decisions** - ``decide_on_pivot`` (what a newly confirmed, labeled Structural
   pivot does in the current state) and ``decide_on_close`` (what a closed bar's close does
   to the active protection). They are total functions of plain values; the transition
   table of TECHNICAL_SPEC §6.3 is exactly their case analysis.
2. ``DowMachine`` - applies the decisions bar by bar, keeps the labeled swings, the
   protected records (new version on every status change) and the append-only event log.

Processing order (DOW-21: increasing availability time, never pivot time alone): bars are
processed in order; a bar's events all happen at its close time. Within one bar the order
depends on ``SameBarOrder`` (owner-approved, D-014 / Q-101):

- ``UPDATED_PROTECTION``: pivot event first, then the close check against the protection
  in force after it.
- ``PRIOR_PROTECTION``: close check against the protection in force when the bar opened,
  then the pivot event.

"Post-break" (DOW-14, DOW-15, DOW-21) means confirmed on a bar **after** the break bar: a
pivot confirmed on the break bar itself is not "subsequent" to the break.

Transition table (TECHNICAL_SPEC §6.3), with ``P`` the pivot just confirmed and ``Q`` the
Structural pivot directly preceding it:

=================  ======================================  ===============================
state              event                                   result
=================  ======================================  ===============================
UNDETERMINED       P = HH and Q = HL                       UP, protected HL = Q (DOW-16)
UNDETERMINED       P = LL and Q = LH                       DOWN, protected LH = Q (DOW-16)
UP                 P = HH and Q = HL                       UP, protected HL := Q (DOW-12)
UP                 P = HH and Q not HL                     UP, protection retained (D-014)
UP                 strict close < protected HL             TRANSITION (DOW-15, DOW-22)
DOWN               P = LL and Q = LH                       DOWN, protected LH := Q (DOW-13)
DOWN               P = LL and Q not LH                     DOWN, protection retained
DOWN               strict close > protected LH             TRANSITION (DOW-14, DOW-22)
TRANSITION         P = HH, Q = HL, both post-break         UP, protected HL = Q (DOW-21)
TRANSITION         P = LL, Q = LH, both post-break         DOWN, protected LH = Q (DOW-21)
TRANSITION         anything else                           TRANSITION (no auto-restore)
any                wick beyond level, close at the level   unchanged (DOW-02, DOW-17)
any                Minor pivot, trendline                  unchanged (SWING-013, DOW-22)
=================  ======================================  ===============================

Nothing else changes the state: no ATR threshold, no bar count, no retracement depth
(DOW-06, DOW-19).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.classifier import CloseRelation, close_relation, label_pivot
from gold_forecast.strategy.dow.models import (
    LabeledSwing,
    ProtectedRole,
    ProtectedStatus,
    ProtectedSwing,
    StructureEvent,
    StructureEventKind,
    StructureLabel,
    TrendState,
    event_id,
    protected_id,
)
from gold_forecast.strategy.dow.settings import DowSettings, SameBarOrder
from gold_forecast.strategy.swing.models import PivotKind, SwingPivot
from gold_forecast.strategy.swing.settings import SwingSettings

# Reason codes (internal log / storage only, never in a Telegram message - TG-03).
R_INITIAL_PAIR = "hh_hl_pair_with_protected"  # / "ll_lh_pair_with_protected"
R_POST_BREAK_PAIR = "post_break_pair_with_protected"
R_NO_PRECEDING = "preceding_pivot_not_required_label"
R_PRECEDING_BEFORE_BREAK = "preceding_pivot_confirmed_before_or_on_break_bar"
R_PIVOT_ON_BREAK_BAR = "pivot_confirmed_on_break_bar"
R_RETAINED = "new_extreme_without_directly_preceding_protectable_pivot"


class PivotAction(StrEnum):
    """What a newly confirmed Structural pivot does (see the module table)."""

    NONE = "NONE"
    UPDATE_PROTECTION = "UPDATE_PROTECTION"
    CONFIRM_TREND = "CONFIRM_TREND"
    RETAIN_PROTECTION = "RETAIN_PROTECTION"
    DEFER = "DEFER"


@dataclass(frozen=True)
class PivotDecision:
    """Outcome of ``decide_on_pivot``; ``side`` is the trend the pivot argues for."""

    action: PivotAction
    side: TrendState | None = None
    reason: str | None = None


# The label a promoting pivot needs, and the label its directly preceding pivot needs.
_PROMOTION = {
    StructureLabel.HH: (TrendState.UP, StructureLabel.HL),  # DOW-12, DOW-14, DOW-16
    StructureLabel.LL: (TrendState.DOWN, StructureLabel.LH),  # DOW-13, DOW-15, DOW-16
}


def decide_on_pivot(
    trend: TrendState,
    label: StructureLabel,
    preceding_label: StructureLabel | None,
    *,
    pivot_after_break: bool = False,
    preceding_after_break: bool = False,
) -> PivotDecision:
    """Decide the effect of a newly confirmed, labeled Structural pivot.

    Implements DOW-12, DOW-13 (protected pivot = the HL / LH directly preceding and leading
    to the latest HH / LL; updated only on that HH / LL confirmation), DOW-16 (initial
    UP / DOWN needs the pair **and** an establishable protected pivot), DOW-21 (out of
    TRANSITION only with a post-break pair; otherwise stay in TRANSITION) and DOW-05
    (a broken trend never flips straight to the opposite one).

    ``pivot_after_break`` / ``preceding_after_break`` matter only in TRANSITION: they say
    whether each pivot was confirmed on a bar after the break bar.
    """
    if label not in _PROMOTION:
        return PivotDecision(PivotAction.NONE)  # LH/HL/EH/EL/FIRST never promote anything
    side, needed = _PROMOTION[label]
    has_pair = preceding_label is needed
    if trend is side:
        if has_pair:
            return PivotDecision(PivotAction.UPDATE_PROTECTION, side)
        return PivotDecision(PivotAction.RETAIN_PROTECTION, side, R_RETAINED)
    if trend is TrendState.UNDETERMINED:
        if has_pair:
            return PivotDecision(PivotAction.CONFIRM_TREND, side, R_INITIAL_PAIR)
        return PivotDecision(PivotAction.DEFER, side, R_NO_PRECEDING)
    if trend is TrendState.TRANSITION:
        if not has_pair:
            return PivotDecision(PivotAction.DEFER, side, R_NO_PRECEDING)
        if not pivot_after_break:
            return PivotDecision(PivotAction.DEFER, side, R_PIVOT_ON_BREAK_BAR)
        if not preceding_after_break:
            return PivotDecision(PivotAction.DEFER, side, R_PRECEDING_BEFORE_BREAK)
        return PivotDecision(PivotAction.CONFIRM_TREND, side, R_POST_BREAK_PAIR)
    # Opposite confirmed trend (e.g. HH while DOWN): only a close beyond the active
    # protection can end it (DOW-14, DOW-15, DOW-22).
    return PivotDecision(PivotAction.NONE)


class CloseAction(StrEnum):
    """What a closed bar does to the active protection."""

    NONE = "NONE"
    VIOLATION = "VIOLATION"
    CLOSE_EQUAL = "CLOSE_EQUAL"
    WICK_PIERCE = "WICK_PIERCE"


def decide_on_close(
    role: ProtectedRole,
    level: float,
    *,
    close: float,
    high: float,
    low: float,
    tick_size: float,
) -> CloseAction:
    """Decide the effect of a **closed** bar on an active protected level.

    Implements DOW-02 (only a close beyond the protected HL violates; a wick does not),
    DOW-14 / DOW-15 (strict close), DOW-17 (equality at normalized precision is not a
    break, no ATR buffer) and DOW-22 (these closes are the only violations).
    """
    relation = close_relation(role, close, level, tick_size)
    if relation is CloseRelation.BEYOND:
        return CloseAction.VIOLATION
    if relation is CloseRelation.EQUAL:
        return CloseAction.CLOSE_EQUAL
    extreme = low if role is ProtectedRole.PROTECTED_HL else high
    if close_relation(role, extreme, level, tick_size) is CloseRelation.BEYOND:
        return CloseAction.WICK_PIERCE
    return CloseAction.NONE


@dataclass(frozen=True)
class DowBar:
    """One closed bar as seen by the machine (index from the analysis anchor)."""

    index: int
    open_time: pd.Timestamp
    close_time: pd.Timestamp
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class FsmState:
    """Core machine state (serialised in ``DowSnapshot``).

    ``active_protection_id`` is the protected HL in UP, the protected LH in DOWN and None
    otherwise. ``break_bar_index`` / ``trigger_event_id`` / ``transition_from`` describe the
    break that started the current TRANSITION.
    """

    trend: TrendState = TrendState.UNDETERMINED
    state_since: pd.Timestamp | None = None
    transition_from: TrendState | None = None
    break_bar_index: int | None = None
    trigger_event_id: str | None = None
    active_protection_id: str | None = None

    def __post_init__(self) -> None:
        if self.state_since is not None:
            object.__setattr__(self, "state_since", require_utc(self.state_since, "state_since"))
        in_transition = self.trend is TrendState.TRANSITION
        if in_transition != (self.break_bar_index is not None):
            raise ValueError("break_bar_index is set exactly in TRANSITION")
        if self.trend.is_directional != (self.active_protection_id is not None):
            raise ValueError("A confirmed trend has exactly one active protection (DOW-16)")


_ROLE = {TrendState.UP: ProtectedRole.PROTECTED_HL, TrendState.DOWN: ProtectedRole.PROTECTED_LH}
_SET = {
    TrendState.UP: StructureEventKind.PROTECTED_HL_SET,
    TrendState.DOWN: StructureEventKind.PROTECTED_LH_SET,
}
_RETAINED = {
    TrendState.UP: StructureEventKind.PROTECTED_HL_RETAINED,
    TrendState.DOWN: StructureEventKind.PROTECTED_LH_RETAINED,
}
_CONFIRMED = {
    TrendState.UP: StructureEventKind.TREND_CONFIRMED_UP,
    TrendState.DOWN: StructureEventKind.TREND_CONFIRMED_DOWN,
}
_VIOLATED = {
    TrendState.UP: StructureEventKind.PROTECTED_HL_VIOLATED,
    TrendState.DOWN: StructureEventKind.PROTECTED_LH_BROKEN,
}
_RULES = {
    TrendState.UP: {"set": "DOW-12", "break": ("DOW-02", "DOW-15", "DOW-17", "DOW-22")},
    TrendState.DOWN: {"set": "DOW-13", "break": ("DOW-14", "DOW-17", "DOW-21", "DOW-22")},
}


class DowMachine:
    """Applies the Dow decisions bar by bar for one (symbol, timeframe).

    Deterministic: the same bars, pivots, settings and starting state always give the same
    labels, protected records, events (ids included) and state (ENG-31, SWING-014). It holds
    no I/O and reads no clock (ENG-12). Resume from a checkpoint by passing the consumed
    pivots and the stored labels / records / events / state.
    """

    def __init__(
        self,
        *,
        symbol: str,
        timeframe: Timeframe,
        tick_size: float,
        settings: DowSettings,
        swing_settings: SwingSettings,
        state: FsmState | None = None,
        pivots: tuple[SwingPivot, ...] = (),
        labeled: tuple[LabeledSwing, ...] = (),
        protected: tuple[ProtectedSwing, ...] = (),
        events: tuple[StructureEvent, ...] = (),
    ) -> None:
        if len(pivots) != len(labeled) or any(
            p.swing_id != s.swing_id for p, s in zip(pivots, labeled, strict=True)
        ):
            raise ValueError("Consumed pivots and labeled swings must match one to one")
        self.symbol = symbol
        self.timeframe = timeframe
        self.tick_size = tick_size
        self.settings = settings
        self.swing_settings = swing_settings
        self.state = state or FsmState()
        self.pivots: list[SwingPivot] = list(pivots)
        self.labeled: list[LabeledSwing] = list(labeled)
        self.protected: dict[str, ProtectedSwing] = {p.protected_id: p for p in protected}
        self.events: list[StructureEvent] = list(events)
        self._ordinal = 0
        active = self.state.active_protection_id
        if active is not None and (
            active not in self.protected
            or self.protected[active].status is not ProtectedStatus.ACTIVE
        ):
            raise ValueError("The active protection id does not name an ACTIVE record")

    # -- queries ----------------------------------------------------------------------

    def active_protection(self) -> ProtectedSwing | None:
        """The protection the current trend defends (None outside UP / DOWN)."""
        pid = self.state.active_protection_id
        return self.protected[pid] if pid is not None else None

    # -- processing -------------------------------------------------------------------

    def process_bar(self, bar: DowBar, pivot: SwingPivot | None) -> None:
        """Process one closed bar and the Structural pivot confirmed on it (if any).

        Implements DOW-21 ordering (availability time) with the configured same-bar order of
        ``DowSettings.same_bar_order`` (D-014, Q-101).
        """
        if pivot is not None and pivot.confirmation_bar_index != bar.index:
            raise ValueError("The pivot must be confirmed on the bar being processed")
        self._ordinal = 0
        if self.settings.same_bar_order is SameBarOrder.UPDATED_PROTECTION:
            if pivot is not None:
                self._on_pivot(bar, pivot)
            self._on_close(bar)
        else:
            self._on_close(bar)
            if pivot is not None:
                self._on_pivot(bar, pivot)

    def _emit(
        self,
        bar: DowBar,
        kind: StructureEventKind,
        *,
        state_after: TrendState | None = None,
        reason_codes: tuple[str, ...],
        reference: ProtectedSwing | None = None,
        trigger_close: float | None = None,
        evidence: tuple[str, ...] = (),
        trigger_event_id: str | None = None,
    ) -> StructureEvent:
        before = self.state.trend
        ref_id = reference.protected_id if reference is not None else None
        event = StructureEvent(
            event_id=event_id(
                self.symbol, self.timeframe, kind, bar.open_time, self._ordinal, ref_id
            ),
            kind=kind,
            event_time=bar.close_time,
            trigger_bar_time=bar.open_time,
            bar_index=bar.index,
            ordinal=self._ordinal,
            state_before=before,
            state_after=state_after if state_after is not None else before,
            reason_codes=reason_codes,
            reference_id=ref_id,
            reference_price=reference.price if reference is not None else None,
            trigger_close=trigger_close,
            evidence_swing_ids=evidence,
            trigger_event_id=trigger_event_id,
        )
        self._ordinal += 1
        self.events.append(event)
        return event

    def _label(self, pivot: SwingPivot) -> LabeledSwing:
        previous = next((p for p in reversed(self.pivots) if p.kind is pivot.kind), None)
        result = label_pivot(pivot, previous, self.tick_size, self.swing_settings)
        return LabeledSwing(
            swing_id=pivot.swing_id,
            kind=pivot.kind,
            label=result.label,
            price=pivot.price,
            pivot_time=pivot.pivot_time,
            pivot_bar_index=pivot.pivot_bar_index,
            labeled_at=pivot.confirmed_time,
            confirmation_bar_index=pivot.confirmation_bar_index,
            sequence=pivot.sequence,
            compared_to=result.compared_to,
            difference=result.difference,
            epsilon=result.epsilon,
            in_warmup=pivot.in_warmup,
        )

    def _on_pivot(self, bar: DowBar, pivot: SwingPivot) -> None:
        """Label the pivot (DOW-11) and apply ``decide_on_pivot``."""
        if self.pivots and self.pivots[-1].kind is pivot.kind:
            raise ValueError("Structural pivots must alternate (SWING-006)")
        labeled = self._label(pivot)
        preceding = self.pivots[-1] if self.pivots else None
        preceding_label = self.labeled[-1] if self.labeled else None
        self.pivots.append(pivot)
        self.labeled.append(labeled)

        brk = self.state.break_bar_index
        decision = decide_on_pivot(
            self.state.trend,
            labeled.label,
            preceding_label.label if preceding_label is not None else None,
            pivot_after_break=brk is not None and pivot.confirmation_bar_index > brk,
            preceding_after_break=(
                brk is not None and preceding is not None and preceding.confirmation_bar_index > brk
            ),
        )
        evidence = (preceding.swing_id, pivot.swing_id) if preceding else (pivot.swing_id,)
        action, side = decision.action, decision.side
        if action is PivotAction.NONE:
            return
        assert side is not None
        if action is PivotAction.DEFER:
            rule = "DOW-21" if self.state.trend is TrendState.TRANSITION else "DOW-16"
            self._emit(
                bar,
                StructureEventKind.PROMOTION_DEFERRED,
                reason_codes=(rule, f"toward_{side.value}", decision.reason or ""),
                evidence=evidence,
                trigger_event_id=self.state.trigger_event_id,
            )
            return
        if action is PivotAction.RETAIN_PROTECTION:
            self._emit(
                bar,
                _RETAINED[side],
                reason_codes=(_RULES[side]["set"], R_RETAINED),
                reference=self.active_protection(),
                evidence=evidence,
            )
            return
        assert preceding is not None  # a pair needs a preceding pivot
        new = self._designate(side, protected_pivot=preceding, leader=pivot, bar=bar)
        if action is PivotAction.UPDATE_PROTECTION:
            old = self.active_protection()
            assert old is not None
            self.protected[old.protected_id] = dataclasses.replace(
                old,
                status=ProtectedStatus.SUPERSEDED,
                superseded_at=bar.close_time,
                superseded_by=new.protected_id,
            )
            self.protected[new.protected_id] = new
            self.state = dataclasses.replace(self.state, active_protection_id=new.protected_id)
            self._emit(
                bar,
                _SET[side],
                reason_codes=(_RULES[side]["set"],),
                reference=new,
                evidence=evidence,
            )
            return
        # CONFIRM_TREND (from UNDETERMINED: DOW-16; from TRANSITION: DOW-21)
        from_transition = self.state.trend is TrendState.TRANSITION
        if from_transition:
            rules: tuple[str, ...] = ("DOW-21", "DOW-14" if side is TrendState.UP else "DOW-15")
        else:
            rules = ("DOW-16",)
        self.protected[new.protected_id] = new
        self._emit(
            bar,
            _CONFIRMED[side],
            state_after=side,
            reason_codes=(*rules, decision.reason or ""),
            reference=new,
            evidence=evidence,
            trigger_event_id=self.state.trigger_event_id if from_transition else None,
        )
        self.state = FsmState(
            trend=side, state_since=bar.close_time, active_protection_id=new.protected_id
        )
        self._emit(
            bar, _SET[side], reason_codes=(_RULES[side]["set"],), reference=new, evidence=evidence
        )

    def _designate(
        self, side: TrendState, *, protected_pivot: SwingPivot, leader: SwingPivot, bar: DowBar
    ) -> ProtectedSwing:
        """New protected record (DOW-12 / DOW-13): designated at the leader's confirmation."""
        role = _ROLE[side]
        expected_kind = PivotKind.LOW if role is ProtectedRole.PROTECTED_HL else PivotKind.HIGH
        if protected_pivot.kind is not expected_kind:
            raise AssertionError("A protected HL is a LOW pivot, a protected LH a HIGH pivot")
        pid = protected_id(self.symbol, self.timeframe, role, protected_pivot.swing_id)
        if pid in self.protected:
            raise AssertionError(f"Pivot {protected_pivot.swing_id} was already designated")
        return ProtectedSwing(
            protected_id=pid,
            role=role,
            swing_id=protected_pivot.swing_id,
            price=protected_pivot.price,
            pivot_time=protected_pivot.pivot_time,
            swing_confirmed_at=protected_pivot.confirmed_time,
            led_to_swing_id=leader.swing_id,
            designated_at=bar.close_time,
            designation_bar_index=bar.index,
        )

    def _on_close(self, bar: DowBar) -> None:
        """Check the closed bar against the active protection (``decide_on_close``)."""
        active = self.active_protection()
        if active is None:
            return  # UNDETERMINED / TRANSITION: nothing to violate
        trend = self.state.trend
        action = decide_on_close(
            active.role,
            active.price,
            close=bar.close,
            high=bar.high,
            low=bar.low,
            tick_size=self.tick_size,
        )
        if action is CloseAction.NONE:
            return
        if action is CloseAction.CLOSE_EQUAL:
            self._emit(
                bar,
                StructureEventKind.CLOSE_EQUAL_PROTECTED,
                reason_codes=("DOW-17", "close_equal_is_not_a_break"),
                reference=active,
                trigger_close=bar.close,
            )
            return
        if action is CloseAction.WICK_PIERCE:
            self._emit(
                bar,
                StructureEventKind.WICK_PIERCE_PROTECTED,
                reason_codes=("DOW-02", "DOW-14", "wick_is_not_a_break"),
                reference=active,
                trigger_close=bar.close,
            )
            return
        # VIOLATION: trend -> TRANSITION, never straight to the opposite trend (DOW-05).
        self.protected[active.protected_id] = dataclasses.replace(
            active,
            status=ProtectedStatus.VIOLATED,
            violated_at=bar.close_time,
            violation_bar_time=bar.open_time,
            violation_bar_index=bar.index,
            violation_close=bar.close,
        )
        event = self._emit(
            bar,
            _VIOLATED[trend],
            state_after=TrendState.TRANSITION,
            reason_codes=_RULES[trend]["break"],
            reference=active,
            trigger_close=bar.close,
            evidence=(active.swing_id, active.led_to_swing_id),
        )
        self.state = FsmState(
            trend=TrendState.TRANSITION,
            state_since=bar.close_time,
            transition_from=trend,
            break_bar_index=bar.index,
            trigger_event_id=event.event_id,
        )
