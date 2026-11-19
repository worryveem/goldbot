"""Candidate life cycle, one H1 close at a time (ENTRY-004...007, ENTRY-013, SWING-023).

``EntryMachine.step(view)`` is the single code path for batch replay and live (ENG-33,
SWING-014). Order inside one bar (deterministic):

1. ``long_gap_before`` (a long unclassified gap ends at this bar's open): every active
   candidate is cancelled with ``data_gap`` at the gap end - the candidate's life cycle
   crosses the gap (SWING-023). The event time is the bar open: the gap is known then.
2. Active candidates created on earlier bars are checked against ENTRY-005 at this close
   (``cancellation_reasons``); any failure -> ``CANCELLED`` (all reasons kept). Otherwise,
   on the 12th closed H1 bar after creation -> ``EXPIRED`` (ENTRY-005).
3. If the bar is eligible (``assess_eligibility``), each source proposes zones; a proposal
   whose reference was never used before becomes a new ``ACTIVE`` candidate with ``h``,
   ATR14, spread, H1/H4 states and structural references frozen (ENTRY-003, ENTRY-008).
   A reference already used - whatever its outcome - is never re-created (ENTRY-013).

Touches are not handled here: they belong to the touch layer (``touch.py``), which reads
the candidates published by this machine. Nothing here emits an alert or an order.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import pandas as pd

from gold_forecast.market_data.models import Timeframe
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.entry.eligibility import (
    Eligibility,
    EntryBarView,
    assess_eligibility,
    cancellation_reasons,
)
from gold_forecast.strategy.entry.models import (
    CandidateStatus,
    EndReason,
    EntryCandidate,
    EntryEvent,
    EntryEventKind,
    EntrySource,
    EntryStatus,
    candidate_id,
    entry_event_id,
)
from gold_forecast.strategy.entry.settings import EntrySettings
from gold_forecast.strategy.entry.sources import (
    ZoneProposal,
    correction_proposals,
    retest_proposal,
    trendline_proposal,
)
from gold_forecast.strategy.entry.zones import price_position
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.strategy.trendline.models import Trendline, TrendlineStatusCode

_STATUS = {
    TrendlineStatusCode.READY: EntryStatus.READY,
    TrendlineStatusCode.WARMING_UP: EntryStatus.WARMING_UP,
    TrendlineStatusCode.PAUSED: EntryStatus.PAUSED,
    TrendlineStatusCode.BLOCKED: EntryStatus.BLOCKED,
}


@dataclass(frozen=True)
class BarRecord:
    """What the machine concluded at one H1 close (kept per bar for ``state_at``)."""

    bar_index: int
    as_of: pd.Timestamp
    last_close: float
    status: EntryStatus
    h1_trend: TrendState
    h4_trend: TrendState | None
    h4_as_of: pd.Timestamp | None
    side: Side | None
    eligible: bool
    reasons: tuple[str, ...]
    source_reasons: tuple[tuple[str, tuple[str, ...]], ...]
    half_width: float | None
    filter_line: Trendline | None


class EntryMachine:
    """Candidate store + life cycle for one (symbol, H1). Mutable; outputs are immutable."""

    def __init__(self, *, settings: EntrySettings, symbol: str) -> None:
        self.settings = settings
        self.symbol = symbol
        self.timeframe = Timeframe.H1
        self._candidates: dict[str, EntryCandidate] = {}
        self._active: list[str] = []
        self._events: list[EntryEvent] = []
        self._last_index = -1

    @classmethod
    def restore(
        cls,
        *,
        settings: EntrySettings,
        symbol: str,
        candidates: tuple[EntryCandidate, ...],
        events: tuple[EntryEvent, ...],
        last_index: int,
    ) -> EntryMachine:
        """Machine state after bar ``last_index`` from a checked snapshot (resume)."""
        machine = cls(settings=settings, symbol=symbol)
        machine._candidates = {c.candidate_id: c for c in candidates}
        machine._active = [c.candidate_id for c in candidates if c.is_active]
        machine._events = list(events)
        machine._last_index = last_index
        return machine

    @property
    def last_index(self) -> int:
        """Index of the last processed bar (-1 before the first)."""
        return self._last_index

    @property
    def candidates(self) -> tuple[EntryCandidate, ...]:
        """Latest version of every candidate, in creation order."""
        return tuple(self._candidates.values())

    @property
    def events(self) -> tuple[EntryEvent, ...]:
        """Append-only event log, in availability order."""
        return tuple(self._events)

    @property
    def active(self) -> tuple[EntryCandidate, ...]:
        """Candidates still active after the last processed bar."""
        return tuple(self._candidates[c] for c in self._active)

    # -- one bar ------------------------------------------------------------------------

    def step(self, view: EntryBarView) -> BarRecord:
        """Process the close of bar ``view.bar_index``. Bars must come in order, once."""
        if view.bar_index != self._last_index + 1:
            raise ValueError(
                f"bar {view.bar_index} processed out of order (last was {self._last_index})"
            )
        if view.symbol != self.symbol:
            raise ValueError(f"view of {view.symbol} given to the {self.symbol} machine")
        self._last_index = view.bar_index
        ordinal = 0
        if view.long_gap_before:
            for cid in list(self._active):
                ordinal = self._end(
                    cid,
                    CandidateStatus.CANCELLED,
                    (EndReason.DATA_GAP.value,),
                    view.open_time,
                    view.bar_index,
                    ordinal,
                )
        for cid in list(self._active):
            cand = self._candidates[cid]
            reasons = cancellation_reasons(cand, view)
            if reasons:
                ordinal = self._end(
                    cid, CandidateStatus.CANCELLED, reasons, view.as_of, view.bar_index, ordinal
                )
            elif view.bar_index - cand.created_bar_index >= self.settings.expiry_h1_bars:
                ordinal = self._end(
                    cid,
                    CandidateStatus.EXPIRED,
                    (EndReason.EXPIRED.value,),
                    view.as_of,
                    view.bar_index,
                    ordinal,
                )
        elig = assess_eligibility(view, self.settings)
        source_reasons: list[tuple[str, tuple[str, ...]]] = []
        if elig.passed:
            for proposal, source, reason in self._proposals(view, elig):
                if proposal is None:
                    source_reasons.append((source.value, (reason,) if reason else ()))
                    continue
                created = self._create(proposal, view, elig, ordinal)
                if created is None:
                    source_reasons.append((source.value, ("reference_already_used",)))
                else:
                    ordinal += 1
        h1 = view.h1
        return BarRecord(
            bar_index=view.bar_index,
            as_of=view.as_of,
            last_close=view.close,
            status=_STATUS[h1.status],
            h1_trend=h1.dow_trend,
            h4_trend=view.context.h4_trend,
            h4_as_of=view.context.h4_as_of,
            side=elig.side,
            eligible=elig.passed,
            reasons=elig.reasons,
            source_reasons=_merge(source_reasons),
            half_width=elig.half_width,
            filter_line=elig.trend_filter.line if elig.trend_filter is not None else None,
        )

    # -- helpers ------------------------------------------------------------------------

    def _proposals(
        self, view: EntryBarView, elig: Eligibility
    ) -> list[tuple[ZoneProposal | None, EntrySource, str | None]]:
        side, h, leg = elig.side, elig.half_width, elig.leg
        assert side is not None and h is not None and leg is not None  # eligible bar
        line = elig.trend_filter.line if elig.trend_filter is not None else None
        out: list[tuple[ZoneProposal | None, EntrySource, str | None]] = []
        for source in self.settings.sources:
            if source is EntrySource.TRENDLINE_INTERACTION:
                assert line is not None  # TREND-005 passed
                out.append((trendline_proposal(line, view.bar_index + 1, h, leg), source, None))
            elif source is EntrySource.CORRECTION_ZONE:
                for p in correction_proposals(leg, self.settings.correction_fractions, h):
                    out.append((p, source, None))
            else:
                proposal, reason = retest_proposal(view.structure, side, h, leg)
                out.append((proposal, source, reason))
        return out

    def _create(
        self, p: ZoneProposal, view: EntryBarView, elig: Eligibility, ordinal: int
    ) -> EntryCandidate | None:
        side, leg, filt = elig.side, elig.leg, elig.trend_filter
        assert side is not None and leg is not None and filt is not None and filt.line
        cid = candidate_id(self.symbol, self.timeframe, side, p.source, p.reference_key)
        if cid in self._candidates:  # ENTRY-013: one candidate per reference, ever
            return None
        structure = view.structure
        protection = structure.active_protection if structure is not None else None
        if p.line is not None:
            low_now, high_now = (
                p.line.value_at(view.bar_index) - elig.half_width,  # type: ignore[operator]
                p.line.value_at(view.bar_index) + elig.half_width,  # type: ignore[operator]
            )
        else:
            low_now, high_now = p.zone_low, p.zone_high
        cand = EntryCandidate(
            candidate_id=cid,
            symbol=self.symbol,
            timeframe=self.timeframe,
            side=side,
            source=p.source,
            reference_key=p.reference_key,
            fraction=p.fraction,
            level_price=p.level_price,
            corridor_low=p.corridor_low,
            corridor_high=p.corridor_high,
            zone_low=p.zone_low,
            zone_high=p.zone_high,
            half_width=elig.half_width,  # type: ignore[arg-type]
            atr14=view.atr14,  # type: ignore[arg-type]
            spread=view.spread,  # type: ignore[arg-type]
            spread_source=self.settings.spread_source,
            tick_size=view.tick_size,
            price_basis=view.price_basis,
            leg=leg,
            protected_id=None if protection is None else protection.protected_id,
            protected_price=None if protection is None else protection.price,
            filter_line_id=filt.line.trendline_id,
            filter_line_version=filt.line.version,
            pivot=p.pivot,
            line=p.line,
            h1_trend=view.h1.dow_trend,
            h4_trend=view.context.h4_trend,  # type: ignore[arg-type]
            h4_as_of=view.context.h4_as_of,  # type: ignore[arg-type]
            created_at=view.as_of,
            created_bar_index=view.bar_index,
            expiry_bar_index=view.bar_index + self.settings.expiry_h1_bars,
            price_position=price_position(view.close, low_now, high_now, view.tick_size),
            rule_version=self.settings.rule_version,
            config_hash=self.settings.params_hash,
        )
        self._candidates[cid] = cand
        self._active.append(cid)
        self._events.append(
            EntryEvent(
                event_id=entry_event_id(
                    self.symbol, EntryEventKind.CANDIDATE_CREATED, cid, view.as_of
                ),
                kind=EntryEventKind.CANDIDATE_CREATED,
                candidate_id=cid,
                source=p.source,
                side=side,
                event_time=view.as_of,
                bar_index=view.bar_index,
                ordinal=ordinal,
            )
        )
        return cand

    def _end(
        self,
        cid: str,
        status: CandidateStatus,
        reasons: tuple[str, ...],
        at: pd.Timestamp,
        bar_index: int,
        ordinal: int,
    ) -> int:
        cand = self._candidates[cid]
        self._candidates[cid] = dataclasses.replace(
            cand, status=status, ended_at=at, ended_bar_index=bar_index, end_reasons=reasons
        )
        self._active.remove(cid)
        kind = (
            EntryEventKind.CANDIDATE_EXPIRED
            if status is CandidateStatus.EXPIRED
            else EntryEventKind.CANDIDATE_CANCELLED
        )
        self._events.append(
            EntryEvent(
                event_id=entry_event_id(self.symbol, kind, cid, at),
                kind=kind,
                candidate_id=cid,
                source=cand.source,
                side=cand.side,
                event_time=at,
                bar_index=bar_index,
                ordinal=ordinal,
                reason_codes=reasons,
            )
        )
        return ordinal + 1


def _merge(
    pairs: list[tuple[str, tuple[str, ...]]],
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Group source reasons by source (deterministic order, duplicates removed)."""
    merged: dict[str, list[str]] = {}
    for source, reasons in pairs:
        bucket = merged.setdefault(source, [])
        for r in reasons:
            if r not in bucket:
                bucket.append(r)
    return tuple((s, tuple(r)) for s, r in merged.items())
