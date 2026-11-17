"""ZigZag ATR state machine of ONE level (pure, no I/O, no symbol knowledge).

Implements SWING-004...008, SWING-010, SWING-018, SWING-019, SWING-020 (ATR pause) and
SWING-021 (bootstrap) for a single level with multiplier ``k``. The engine runs one
independent machine per level on the same closed bars (SWING-003); nothing here reads
another level's state.

Per bar, in this order (the only order the rules allow, SWING-018):

1. ATR not usable (NaN / <= 0, SWING-020): before the bootstrap has started this is the
   ATR warm-up (SWING-021 starts at the first bar with a usable ATR) and the bar is
   skipped; afterwards the update is **paused** (state unchanged, ``paused=True``).
2. ``BOOTSTRAP`` (SWING-021): the first usable bar opens ``run_high`` (its High) and
   ``run_low`` (its Low) with the ATR of that bar. Later bars update a side only on a
   strictly better extreme (an equal extreme keeps the first occurrence, SWING-019). The
   first pivot is confirmed on a bar that does **not** update the corresponding side:
   HIGH if ``Close <= run_high - k*ATR(run_high)``, LOW if
   ``Close >= run_low + k*ATR(run_low)``. Both on the same bar -> deferred (SWING-010).
3. ``SEEK_HIGH`` (``SEEK_LOW`` symmetric): the first bar after a confirmation opens the
   candidate (the opposite candidate only starts on the next bar, SWING-018). A strictly
   higher High moves the candidate (price, time and frozen ATR, SWING-007) and that bar
   never confirms (SWING-018). Otherwise ``Close <= H - k*A`` confirms the HIGH
   (SWING-005, DEC-SWING-001 §1.1) and the machine switches to ``SEEK_LOW``.

Because a bar that sets or moves the extreme never confirms it, the High/Low order inside
an outside bar is never needed: no intrabar sequence is guessed (SWING-010). A bar can
confirm at most one pivot per level, and two confirmations are at least two bars apart.
Thresholds use full float precision (SWING-016: no rounding inside the engine).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import pandas as pd

from gold_forecast.market_data.atr import is_usable_atr
from gold_forecast.strategy.swing.models import Extreme, LevelState, Phase, PivotKind

DEFER_BOTH_SIDES = "bootstrap_both_sides"  # SWING-021 / SWING-010
DEFER_EXTREME_UPDATED = "extreme_updated_this_bar"  # SWING-018
DEFER_CANDIDATE_STARTED = "candidate_started_this_bar"  # SWING-018


@dataclass(frozen=True)
class Bar:
    """One closed bar as seen by the machine. ``index`` counts real bars from the anchor."""

    index: int
    open_time: pd.Timestamp
    close_time: pd.Timestamp
    high: float
    low: float
    close: float
    atr: float | None


@dataclass(frozen=True)
class Confirmation:
    """A pivot confirmed on ``bar`` (the engine turns it into a ``SwingPivot``)."""

    kind: PivotKind
    extreme: Extreme
    bar: Bar
    threshold: float
    bootstrap: bool


@dataclass(frozen=True)
class StepResult:
    """New state after one bar, plus what happened on that bar."""

    state: LevelState
    confirmation: Confirmation | None = None
    deferred: str | None = None
    paused: bool = False


def confirmation_threshold(kind: PivotKind, extreme: Extreme, k: float) -> float:
    """Close level that confirms ``extreme``: ``H - k*A`` (HIGH) / ``L + k*A`` (LOW)."""
    delta = k * extreme.atr
    return extreme.price - delta if kind is PivotKind.HIGH else extreme.price + delta


def _reaches(kind: PivotKind, close: float, threshold: float) -> bool:
    """SWING-005: HIGH needs ``Close <= threshold``, LOW needs ``Close >= threshold``."""
    return close <= threshold if kind is PivotKind.HIGH else close >= threshold


def _extreme(bar: Bar, kind: PivotKind) -> Extreme:
    price = bar.high if kind is PivotKind.HIGH else bar.low
    return Extreme(price=price, time=bar.open_time, atr=float(bar.atr), bar_index=bar.index)


def _better(kind: PivotKind, price: float, current: Extreme) -> bool:
    """Strictly better extreme only: equality keeps the first occurrence (SWING-019)."""
    return price > current.price if kind is PivotKind.HIGH else price < current.price


def step(state: LevelState, bar: Bar, k: float) -> StepResult:
    """Advance one level by one closed bar. Implements SWING-018, SWING-020, SWING-021."""
    if not state.started:
        if not is_usable_atr(bar.atr):
            return StepResult(state)  # ATR warm-up: bootstrap not started yet (SWING-021)
        started = LevelState(
            phase=Phase.BOOTSTRAP,
            run_high=_extreme(bar, PivotKind.HIGH),
            run_low=_extreme(bar, PivotKind.LOW),
        )
        return StepResult(started)
    if not is_usable_atr(bar.atr):
        return StepResult(dataclasses.replace(state, paused=True), paused=True)  # SWING-020
    state = dataclasses.replace(state, paused=False) if state.paused else state
    if state.phase is Phase.BOOTSTRAP:
        return _bootstrap(state, bar, k)
    return _seek(state, bar, k)


def _bootstrap(state: LevelState, bar: Bar, k: float) -> StepResult:
    """First pivot from simultaneous run_high / run_low (SWING-021)."""
    run_high, run_low = state.run_high, state.run_low
    assert run_high is not None and run_low is not None
    high_moved = _better(PivotKind.HIGH, bar.high, run_high)
    low_moved = _better(PivotKind.LOW, bar.low, run_low)
    new_high = _extreme(bar, PivotKind.HIGH) if high_moved else run_high
    new_low = _extreme(bar, PivotKind.LOW) if low_moved else run_low

    high_threshold = confirmation_threshold(PivotKind.HIGH, run_high, k)
    low_threshold = confirmation_threshold(PivotKind.LOW, run_low, k)
    high_ok = not high_moved and _reaches(PivotKind.HIGH, bar.close, high_threshold)
    low_ok = not low_moved and _reaches(PivotKind.LOW, bar.close, low_threshold)

    if high_ok and low_ok:
        return StepResult(state, deferred=DEFER_BOTH_SIDES)  # SWING-010: wait for next bar
    if high_ok:
        confirmation = Confirmation(PivotKind.HIGH, run_high, bar, high_threshold, True)
        return StepResult(LevelState(Phase.SEEK_LOW, last_kind=PivotKind.HIGH), confirmation)
    if low_ok:
        confirmation = Confirmation(PivotKind.LOW, run_low, bar, low_threshold, True)
        return StepResult(LevelState(Phase.SEEK_HIGH, last_kind=PivotKind.LOW), confirmation)

    # Traceability only: a side moved on this bar and its Close already reaches the new
    # threshold - the rule forbids confirming on the updating bar (SWING-018).
    moved_and_reached = (
        high_moved
        and _reaches(PivotKind.HIGH, bar.close, confirmation_threshold(PivotKind.HIGH, new_high, k))
    ) or (
        low_moved
        and _reaches(PivotKind.LOW, bar.close, confirmation_threshold(PivotKind.LOW, new_low, k))
    )
    deferred = DEFER_EXTREME_UPDATED if moved_and_reached else None
    new_state = dataclasses.replace(state, run_high=new_high, run_low=new_low)
    return StepResult(new_state, deferred=deferred)


def _seek(state: LevelState, bar: Bar, k: float) -> StepResult:
    """SEEK_HIGH / SEEK_LOW: candidate tracking and confirmation (SWING-005, SWING-018)."""
    kind = PivotKind.HIGH if state.phase is Phase.SEEK_HIGH else PivotKind.LOW
    candidate = state.candidate
    bar_price = bar.high if kind is PivotKind.HIGH else bar.low

    if candidate is None or _better(kind, bar_price, candidate):
        new_candidate = _extreme(bar, kind)
        threshold = confirmation_threshold(kind, new_candidate, k)
        deferred = None
        if _reaches(kind, bar.close, threshold):
            deferred = DEFER_CANDIDATE_STARTED if candidate is None else DEFER_EXTREME_UPDATED
        return StepResult(dataclasses.replace(state, candidate=new_candidate), deferred=deferred)

    threshold = confirmation_threshold(kind, candidate, k)
    if not _reaches(kind, bar.close, threshold):
        return StepResult(state)
    next_phase = Phase.SEEK_LOW if kind is PivotKind.HIGH else Phase.SEEK_HIGH
    confirmation = Confirmation(kind, candidate, bar, threshold, False)
    return StepResult(LevelState(next_phase, last_kind=kind), confirmation)
