"""Entry eligibility at one H1 close and the ENTRY-005 cancellation conditions.

A bar is **eligible** for creating candidates only when every LOCKED condition holds with
information available at that H1 close (ENTRY-007):

1. H1 data READY (warm-up done, verified input, usable swing ATR - SWING-020, SWING-022);
2. H1 Dow UP -> BUY, DOWN -> SELL; UNDETERMINED / TRANSITION -> nothing (DOW-16, DOW-21);
3. H4 Dow READY and in the same direction, from H4 bars closed at that instant only
   (ENTRY-006, ENTRY-008; ``timeframe_context`` never guesses late H4 data);
4. TREND-005: latest completed H1 close strictly beyond the active line of the side
   (a filter, not a touch requirement - ENT-02, ENT-03);
5. a confirmed structural leg = Dow ``latest_impulse`` in the side's direction (ENTRY-012);
6. usable ATR14 of the bar (RISK-013) and a valid bar spread (ENTRY-009) to freeze ``h``.

Reasons are internal codes (TG-03). Nothing here recomputes Swing, Dow or trendlines: it
reads their published views at the instant (TL-02, DOW-22).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from gold_forecast.market_data.atr import is_usable_atr
from gold_forecast.strategy.dow.models import (
    Impulse,
    LabeledSwing,
    MarketStructure,
    StructureEventKind,
    StructureLabel,
    TrendState,
)
from gold_forecast.strategy.entry.models import EndReason, EntryCandidate, EntrySource, LegRef
from gold_forecast.strategy.entry.models import leg_id as make_leg_id
from gold_forecast.strategy.entry.settings import EntrySettings
from gold_forecast.strategy.entry.zones import half_width
from gold_forecast.strategy.trendline.filters import (
    Alignment,
    Side,
    TimeframeContext,
    TrendFilterResult,
    trend_filter,
)
from gold_forecast.strategy.trendline.models import TrendlineState, TrendlineStatusCode

_BREAK_KIND = {
    Side.BUY: StructureEventKind.PROTECTED_HL_VIOLATED,  # DOW-15: UP -> TRANSITION
    Side.SELL: StructureEventKind.PROTECTED_LH_BROKEN,  # DOW-14: DOWN -> TRANSITION
}
_RETEST_LABEL = {Side.BUY: StructureLabel.HL, Side.SELL: StructureLabel.LH}  # ENTRY-002


@dataclass(frozen=True)
class EntryBarView:
    """Everything the Entry layer may know at the close ``as_of`` of H1 bar ``bar_index``.

    ``context`` = ``timeframe_context(h1_trendlines, h4_dow, as_of)`` (H1 trendline state +
    H4 Dow from closed H4 bars). ``structure`` = H1 ``DowRunResult.structure_at(as_of)``
    (None before the first bar). ``protected_breaks`` = state-changing protected-break
    events of this bar (DOW-14 / DOW-15). ``long_gap_before`` is True when a long
    unclassified gap ends at this bar's open (SWING-023). ``spread`` is the bar spread in
    price units (ENTRY-009), ``atr14`` the bar's ATR14 (RISK-013); None when unavailable.
    """

    symbol: str
    bar_index: int
    open_time: pd.Timestamp
    as_of: pd.Timestamp
    close: float
    spread: float | None
    atr14: float | None
    tick_size: float
    price_basis: str
    context: TimeframeContext
    structure: MarketStructure | None
    protected_breaks: frozenset[StructureEventKind]
    long_gap_before: bool

    @property
    def h1(self) -> TrendlineState:
        """The H1 trendline state at ``as_of``."""
        return self.context.h1


@dataclass(frozen=True)
class Eligibility:
    """Result of ``assess_eligibility`` for the bar of ``view``.

    ``side`` is set when the H1 trend is UP / DOWN (even if another condition fails);
    ``passed`` only when ``reasons`` is empty. ``leg`` and ``half_width`` are set when they
    could be established.
    """

    side: Side | None
    passed: bool
    reasons: tuple[str, ...]
    alignment: Alignment | None
    trend_filter: TrendFilterResult | None
    leg: LegRef | None
    half_width: float | None


def side_for(trend: TrendState) -> Side | None:
    """BUY for UP, SELL for DOWN, None otherwise (ENTRY-006, DOW-21: no countertrend)."""
    if trend is TrendState.UP:
        return Side.BUY
    if trend is TrendState.DOWN:
        return Side.SELL
    return None


def leg_from(structure: MarketStructure | None, side: Side) -> LegRef | None:
    """The structural leg of ``side`` = Dow ``latest_impulse`` (ENTRY-012), else None.

    An impulse whose prices contradict its direction is refused (None - fail closed).
    """
    if structure is None or structure.latest_impulse is None:
        return None
    imp = structure.latest_impulse
    if imp.direction is not side.trend:
        return None
    try:
        return _leg(structure, imp)
    except ValueError:  # inconsistent impulse prices / order: no leg, no candidate (R4)
        return None


def _leg(structure: MarketStructure, imp: Impulse) -> LegRef:
    return LegRef(
        leg_id=make_leg_id(
            structure.symbol, structure.timeframe, imp.start_swing_id, imp.end_swing_id
        ),
        direction=imp.direction,
        start_swing_id=imp.start_swing_id,
        end_swing_id=imp.end_swing_id,
        start_price=imp.start_price,
        end_price=imp.end_price,
        start_pivot_bar_index=imp.start_pivot_bar_index,
        end_pivot_bar_index=imp.end_pivot_bar_index,
        available_at=imp.available_at,
    )


def latest_retest_pivot(structure: MarketStructure | None, side: Side) -> LabeledSwing | None:
    """Most recent confirmed Structural pivot labeled HL (BUY) / LH (SELL). ENTRY-002, ENTRY-012.

    May or may not be the protected pivot (owner decision DEC-ENTRY-001). Uses only the
    labeled swings published at the structure's ``as_of`` (SWING-012).
    """
    if structure is None:
        return None
    wanted = _RETEST_LABEL[side]
    return next((s for s in reversed(structure.labeled_swings) if s.label is wanted), None)


def _alignment_reasons(view: EntryBarView, side: Side) -> tuple[Alignment, list[str]]:
    reasons: list[str] = []
    alignment = view.context.alignment(side)
    if alignment is Alignment.UNAVAILABLE:
        detail = ",".join(view.context.h4_reasons) or "unknown"
        reasons.append(f"h4_unavailable:{detail}")
    elif alignment is Alignment.MISALIGNED:
        h4 = view.context.h4_trend.value if view.context.h4_trend else "NONE"
        reasons.append(f"h4_{h4}_not_{side.trend.value}")
    return alignment, reasons


def assess_eligibility(view: EntryBarView, settings: EntrySettings) -> Eligibility:
    """Evaluate the creation conditions at ``view.as_of``. Implements ENTRY-006, ENTRY-007,
    TREND-005, SWING-022, RISK-013 (ATR source) and ENTRY-009 (spread source).
    """
    reasons: list[str] = []
    h1 = view.h1
    if h1.status is not TrendlineStatusCode.READY:
        reasons.append(f"h1_not_ready:{h1.status.value}")
    side = side_for(h1.dow_trend)
    alignment = filt = leg = h = None
    if side is None:
        reasons.append(f"h1_trend:{h1.dow_trend.value}")
    else:
        alignment, align_reasons = _alignment_reasons(view, side)
        reasons.extend(align_reasons)
        filt = trend_filter(h1, side, view.tick_size)
        reasons.extend(f"trend_filter:{r}" for r in filt.reasons)
        leg = leg_from(view.structure, side)
        if leg is None:
            reasons.append("no_confirmed_structural_leg")
    atr_ok = is_usable_atr(view.atr14)
    spread_ok = view.spread is not None and math.isfinite(view.spread) and view.spread >= 0
    if not atr_ok:
        reasons.append("atr14_unusable")
    if not spread_ok:
        reasons.append("bar_spread_unavailable")
    if atr_ok and spread_ok:
        h = half_width(
            view.atr14,  # type: ignore[arg-type]
            view.spread,  # type: ignore[arg-type]
            view.tick_size,
            atr_mult=settings.atr_mult,
            spread_mult=settings.spread_mult,
            tick_mult=settings.tick_mult,
        )
    return Eligibility(
        side=side,
        passed=not reasons,
        reasons=tuple(reasons),
        alignment=alignment,
        trend_filter=filt,
        leg=leg,
        half_width=h,
    )


def cancellation_reasons(candidate: EntryCandidate, view: EntryBarView) -> tuple[str, ...]:
    """ENTRY-005 conditions that fail for ``candidate`` at ``view.as_of`` (empty = still valid).

    - H1/H4 Dow alignment fails (MISALIGNED) or cannot be verified (H4 unavailable, H1 data
      not READY) - fail closed (ENTRY-005, ENTRY-006);
    - the protected structure breaks on this bar (DOW-14 / DOW-15);
    - the mandatory trendline filter becomes invalid: TREND-005 fails, or the line used at
      creation is no longer the active line (broken, superseded, inactive - TREND-004);
    - the structural leg is replaced (a new Dow latest impulse - ENTRY-012);
    - HL_LH_RETEST only: a newer HL / LH is confirmed (ENTRY-012).

    The ENTRY-005 condition "theoretical SL/TP reached before entry" needs the Risk Engine
    (Context 07) and is not evaluated here; touch events say so (``requires_risk_validation``).
    """
    side = candidate.side
    reasons: list[str] = []
    alignment, _ = _alignment_reasons(view, side)
    if view.h1.status is not TrendlineStatusCode.READY or alignment is Alignment.UNAVAILABLE:
        reasons.append(EndReason.ALIGNMENT_UNVERIFIABLE.value)
    elif alignment is Alignment.MISALIGNED:
        reasons.append(EndReason.ALIGNMENT_LOST.value)
    if _BREAK_KIND[side] in view.protected_breaks:
        reasons.append(EndReason.PROTECTED_BROKEN.value)
    filt = trend_filter(view.h1, side, view.tick_size)
    if not filt.passed or filt.line is None or filt.line.trendline_id != candidate.filter_line_id:
        reasons.append(EndReason.TRENDLINE_FILTER_INVALID.value)
    leg = leg_from(view.structure, side)
    if leg is not None and leg.leg_id != candidate.leg.leg_id:
        reasons.append(EndReason.LEG_REPLACED.value)
    if candidate.source is EntrySource.HL_LH_RETEST and candidate.pivot is not None:
        latest = latest_retest_pivot(view.structure, side)
        if latest is not None and latest.swing_id != candidate.pivot.swing_id:
            reasons.append(EndReason.RETEST_PIVOT_REPLACED.value)
    return tuple(reasons)
