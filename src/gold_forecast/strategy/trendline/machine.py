"""Bar-by-bar trendline state machine (TREND-001...011, D-015).

One ``TrendlineMachine`` per (symbol, timeframe). It consumes, bar by bar in increasing bar
index, the closed bar's close, the Dow-labeled Structural pivot confirmed on that bar (at
most one, SWING-010) and the Dow trend state **after** that bar (read from the Dow Engine,
never recomputed - TL-02). Per bar, in this fixed order (D-015):

1. **Pending candidates - break check.** A candidate opened on an earlier bar becomes a
   line when this bar closes strictly beyond its middle pivot (Close > H1 / Close < L1,
   TREND-001, TREND-007).
2. **Pivot confirmation.** Any candidate still pending expires: the break did not come
   before the next Structural pivot (D-015). The new pivot may open a candidate of the
   direction whose anchor_2 it is (LOW -> BULL, HIGH -> BEAR) if the previous two pivots
   exist and its Dow label is HL (BULL) / LH (BEAR) (TREND-008). The bars from the
   anchor_2 pivot bar (exclusive) to this bar are scanned for the first close break; if
   one exists the line is born on this bar (``available_at`` = anchor_2 confirmation =
   ``max(anchors confirmed, break)``, TREND-006).
3. **Active lines - break.** A strict close beyond the line value at this bar breaks it
   (TREND-002, TREND-010). The line is invalid as a filter from then on, even if price
   comes back (TECHNICAL_SPEC §7).
4. **Active lines - Dow.** Dow no longer in the matching direction -> ``INACTIVE_DOW``
   for good (TREND-004, TREND-009).
5. **Births.** The new line is ``ACTIVE`` only if Dow is in the matching direction now
   (TREND-009); it then supersedes the active line of its direction (one active line per
   direction, TREND-004). Otherwise it is recorded ``INACTIVE_DOW`` and never activated.
   A newly active line is also break-checked on its birth bar.

Closes before a line's ``available_at`` are never checked against it (no rule asks for it;
the line did not exist yet - TREND-006). Nothing here changes the Dow state (DOW-22).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass

import pandas as pd

from gold_forecast.market_data.models import Timeframe
from gold_forecast.strategy.dow.models import LabeledSwing, StructureLabel, TrendState
from gold_forecast.strategy.trendline.geometry import breaks_middle_pivot, closes_beyond_line
from gold_forecast.strategy.trendline.models import (
    AnchorTriple,
    CandidateOutcome,
    Trendline,
    TrendlineCandidate,
    TrendlineDirection,
    TrendlineEvent,
    TrendlineEventKind,
    TrendlineStatus,
    trendline_event_id,
    trendline_id,
)
from gold_forecast.strategy.trendline.settings import TrendlineSettings

DIRECTIONS = (TrendlineDirection.BULL, TrendlineDirection.BEAR)  # fixed processing order
_REQUIRED_LABEL = {
    TrendlineDirection.BULL: StructureLabel.HL,  # TREND-001 "L2 > L1" read as HL (TREND-008)
    TrendlineDirection.BEAR: StructureLabel.LH,  # TREND-001 "H2 < H1" read as LH (TREND-008)
}


@dataclass(frozen=True)
class TrendlineBar:
    """One closed bar as seen by the machine (index from the analysis anchor)."""

    index: int
    open_time: pd.Timestamp
    close_time: pd.Timestamp
    close: float


class TrendlineMachine:
    """Mutable bar-by-bar machine; the engine wraps it and publishes immutable results."""

    def __init__(
        self,
        *,
        symbol: str,
        timeframe: Timeframe,
        tick_size: float,
        settings: TrendlineSettings,
        closes: Sequence[float],
        close_times: Sequence[pd.Timestamp],
        labeled: Sequence[LabeledSwing] = (),
        lines: Sequence[Trendline] = (),
        candidates: Sequence[TrendlineCandidate] = (),
        events: Sequence[TrendlineEvent] = (),
    ) -> None:
        self.symbol = symbol
        self.timeframe = timeframe
        self.tick_size = tick_size
        self.settings = settings
        self._closes = closes
        self._close_times = close_times
        self.labeled: list[LabeledSwing] = list(labeled)
        self.lines: dict[str, Trendline] = {line.trendline_id: line for line in lines}
        self.candidates: dict[str, TrendlineCandidate] = {c.candidate_id: c for c in candidates}
        self.events: list[TrendlineEvent] = list(events)
        self.active: dict[TrendlineDirection, str] = {}
        self.pending: dict[TrendlineDirection, str] = {}
        self.versions: dict[TrendlineDirection, int] = dict.fromkeys(DIRECTIONS, 0)
        for line in self.lines.values():
            self.versions[line.direction] = max(self.versions[line.direction], line.version)
            if line.is_active:
                if line.direction in self.active:
                    raise ValueError(f"Two active {line.direction} lines (TREND-004)")
                self.active[line.direction] = line.trendline_id
        for cand in self.candidates.values():
            if cand.outcome is CandidateOutcome.PENDING:
                if cand.direction in self.pending:
                    raise ValueError(f"Two pending {cand.direction} candidates")
                self.pending[cand.direction] = cand.candidate_id
        self._ordinal = 0

    # -- helpers ------------------------------------------------------------------------

    def _event(
        self,
        kind: TrendlineEventKind,
        direction: TrendlineDirection,
        bar: TrendlineBar,
        reference_id: str,
        *reasons: str,
        line_value: float | None = None,
        price_used: float | None = None,
        dow_state: TrendState | None = None,
    ) -> None:
        ordinal = self._ordinal
        self._ordinal += 1
        self.events.append(
            TrendlineEvent(
                event_id=trendline_event_id(
                    self.symbol, self.timeframe, kind, bar.index, ordinal, reference_id
                ),
                kind=kind,
                direction=direction,
                event_time=bar.close_time,
                bar_index=bar.index,
                ordinal=ordinal,
                reference_id=reference_id,
                reason_codes=tuple(reasons),
                line_value=line_value,
                price_used=price_used,
                dow_state=dow_state,
            )
        )

    def _close_candidate(
        self, cand_id: str, outcome: CandidateOutcome, bar: TrendlineBar
    ) -> TrendlineCandidate:
        cand = dataclasses.replace(
            self.candidates[cand_id],
            outcome=outcome,
            closed_at=bar.close_time,
            closed_bar_index=bar.index,
        )
        self.candidates[cand_id] = cand
        return cand

    def _set_status(
        self,
        line_id: str,
        status: TrendlineStatus,
        bar: TrendlineBar,
        reason: str,
        **extra: object,
    ) -> None:
        self.lines[line_id] = dataclasses.replace(
            self.lines[line_id],
            status=status,
            status_changed_at=bar.close_time,
            status_bar_index=bar.index,
            status_reason=reason,
            **extra,
        )
        direction = self.lines[line_id].direction
        if self.active.get(direction) == line_id:
            del self.active[direction]

    def _triple(self, pivot: LabeledSwing, bar: TrendlineBar) -> AnchorTriple | str:
        """Anchor triple ending at ``pivot``, or the reason it cannot be one (TREND-001/008)."""
        direction = TrendlineDirection.for_anchor_kind(pivot.kind)
        if len(self.labeled) < 3:
            return "insufficient_structural_pivots"
        anchor_1, middle = self.labeled[-3], self.labeled[-2]
        if anchor_1.kind is not pivot.kind or middle.kind is pivot.kind:
            raise ValueError("Structural pivots do not alternate (SWING-006)")
        required = _REQUIRED_LABEL[direction]
        if pivot.label is not required:
            return f"anchor_2_label_{pivot.label.value}_not_{required.value}"
        return AnchorTriple(
            direction=direction,
            anchor_1_id=anchor_1.swing_id,
            anchor_1_price=anchor_1.price,
            anchor_1_bar_index=anchor_1.pivot_bar_index,
            anchor_1_pivot_time=anchor_1.pivot_time,
            pivot_mid_id=middle.swing_id,
            pivot_mid_price=middle.price,
            pivot_mid_bar_index=middle.pivot_bar_index,
            anchor_2_id=pivot.swing_id,
            anchor_2_price=pivot.price,
            anchor_2_bar_index=pivot.pivot_bar_index,
            anchor_2_pivot_time=pivot.pivot_time,
            anchor_2_label=pivot.label.value,
            anchors_confirmed_at=pivot.labeled_at,
            anchors_confirmed_bar_index=bar.index,
        )

    # -- the bar step -------------------------------------------------------------------

    def process_bar(self, bar: TrendlineBar, pivot: LabeledSwing | None, trend: TrendState) -> None:
        """Process one closed bar (order 1-5 of the module docstring)."""
        self._ordinal = 0
        births: list[tuple[str, int]] = []  # (candidate id, break bar index)

        # 1. pending candidates: close break of the middle pivot (TREND-001, TREND-007)
        for direction in DIRECTIONS:
            cand_id = self.pending.get(direction)
            if cand_id is None:
                continue
            cand = self.candidates[cand_id]
            if cand.opened_bar_index < bar.index and breaks_middle_pivot(
                direction, bar.close, cand.anchors.break_level, self.tick_size
            ):
                births.append((cand_id, bar.index))
                del self.pending[direction]

        # 2. pivot confirmation: expire pending candidates, open the new one (TREND-008)
        if pivot is not None:
            for direction in DIRECTIONS:
                cand_id = self.pending.pop(direction, None)
                if cand_id is not None:
                    self._close_candidate(cand_id, CandidateOutcome.EXPIRED, bar)
                    self._event(
                        TrendlineEventKind.CANDIDATE_EXPIRED,
                        direction,
                        bar,
                        cand_id,
                        "next_structural_pivot_confirmed_before_break",
                        pivot.swing_id,
                    )
            self.labeled.append(pivot)
            direction = TrendlineDirection.for_anchor_kind(pivot.kind)
            triple = self._triple(pivot, bar)
            if isinstance(triple, str):
                self._event(
                    TrendlineEventKind.ANCHOR_REJECTED, direction, bar, pivot.swing_id, triple
                )
            else:
                cand_id = trendline_id(
                    self.symbol,
                    self.timeframe,
                    direction,
                    triple.anchor_1_id,
                    triple.pivot_mid_id,
                    triple.anchor_2_id,
                )
                if cand_id in self.candidates:
                    raise ValueError(f"Duplicate candidate {cand_id} for one structure event")
                self.candidates[cand_id] = TrendlineCandidate(
                    candidate_id=cand_id,
                    symbol=self.symbol,
                    timeframe=self.timeframe,
                    anchors=triple,
                    opened_at=bar.close_time,
                    opened_bar_index=bar.index,
                )
                self._event(TrendlineEventKind.CANDIDATE_OPENED, direction, bar, cand_id)
                break_index = next(
                    (
                        j
                        for j in range(triple.anchor_2_bar_index + 1, bar.index + 1)
                        if breaks_middle_pivot(
                            direction, self._closes[j], triple.break_level, self.tick_size
                        )
                    ),
                    None,
                )
                if break_index is None:
                    self.pending[direction] = cand_id
                else:
                    births.append((cand_id, break_index))

        # 3. active lines: strict close beyond the line (TREND-002, TREND-010)
        for direction in DIRECTIONS:
            line_id = self.active.get(direction)
            if line_id is not None:
                self._check_break(line_id, bar)

        # 4. active lines: Dow left the matching direction (TREND-004, TREND-009)
        for direction in DIRECTIONS:
            line_id = self.active.get(direction)
            if line_id is not None and trend is not direction.matching_trend:
                reason = f"dow_left_{direction.matching_trend.value}_now_{trend.value}"
                self._set_status(line_id, TrendlineStatus.INACTIVE_DOW, bar, reason)
                self._event(
                    TrendlineEventKind.LINE_INACTIVE_DOW,
                    direction,
                    bar,
                    line_id,
                    reason,
                    dow_state=trend,
                )

        # 5. births (TREND-004, TREND-006, TREND-009)
        for cand_id, break_index in births:
            self._birth(cand_id, break_index, bar, trend)

    def _check_break(self, line_id: str, bar: TrendlineBar) -> None:
        line = self.lines[line_id]
        value = line.value_at(bar.index)
        if closes_beyond_line(line.direction, bar.close, value, self.tick_size):
            self._set_status(
                line_id,
                TrendlineStatus.BROKEN,
                bar,
                "close_beyond_line",
                break_line_value=value,
                break_trigger_close=bar.close,
            )
            self._event(
                TrendlineEventKind.LINE_BREAK,
                line.direction,
                bar,
                line_id,
                "close_beyond_line",
                line_value=value,
                price_used=bar.close,
            )

    def _birth(self, cand_id: str, break_index: int, bar: TrendlineBar, trend: TrendState) -> None:
        cand = self._close_candidate(cand_id, CandidateOutcome.BORN, bar)
        direction = cand.direction
        if cand_id in self.lines:
            raise ValueError(f"Duplicate trendline {cand_id} (one line per structure event)")
        version = self.versions[direction] + 1
        self.versions[direction] = version
        break_time = self._close_times[break_index]
        available_at = max(cand.anchors.anchors_confirmed_at, break_time)
        matching = trend is direction.matching_trend
        line = Trendline(
            trendline_id=cand_id,
            version=version,
            symbol=self.symbol,
            timeframe=self.timeframe,
            anchors=cand.anchors,
            break_bar_index=break_index,
            break_bar_time=break_time - self.timeframe.duration,
            break_close=float(self._closes[break_index]),
            break_prerequisite_time=break_time,
            available_at=available_at,
            available_bar_index=bar.index,
            dow_state_at_birth=trend,
            born_active=matching,
            status=TrendlineStatus.ACTIVE if matching else TrendlineStatus.INACTIVE_DOW,
            status_changed_at=None if matching else bar.close_time,
            status_bar_index=None if matching else bar.index,
            status_reason=None if matching else f"born_while_dow_{trend.value}",
            rule_version=self.settings.rule_version,
            config_hash=self.settings.params_hash,
        )
        self._event(
            TrendlineEventKind.LINE_AVAILABLE,
            direction,
            bar,
            cand_id,
            f"break_bar_{break_index}",
            "active" if matching else f"born_while_dow_{trend.value}",
            price_used=line.break_close,
            dow_state=trend,
        )
        if not matching:
            self.lines[cand_id] = line
            return
        previous = self.active.get(direction)
        if previous is not None:
            self._set_status(
                previous,
                TrendlineStatus.SUPERSEDED,
                bar,
                "replaced_by_new_anchor_pair",
                superseded_by=cand_id,
            )
            self._event(
                TrendlineEventKind.LINE_SUPERSEDED,
                direction,
                bar,
                previous,
                "replaced_by_new_anchor_pair",
                cand_id,
            )
        self.lines[cand_id] = line
        self.active[direction] = cand_id
        self._check_break(cand_id, bar)
