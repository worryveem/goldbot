"""The three independent entry sources (ENTRY-001, ENTRY-002, ENTRY-003, ENTRY-008, ENT-04/05).

Each builder turns the published structure at one eligible H1 close into zone proposals;
none needs another source (ENT-05) and none requires price to touch the trendline (ENT-02,
ENT-03). Every proposal carries the structural reference that makes its identity
(ENTRY-013, which supersedes ENTRY-011): impulse + fraction, retest pivot + leg, or
trendline id + version + leg.

- ``CORRECTION_ZONE``: three narrow zones at 1/3, 1/2, 2/3 of the leg, clipped to the
  1/3 - 2/3 corridor (ENTRY-001, ENTRY-003).
- ``HL_LH_RETEST``: the latest confirmed Structural HL (BUY) / LH (SELL) +/- ``h``
  (ENTRY-002, ENTRY-012). No generic support / resistance detector (ENTRY-002).
- ``TRENDLINE_INTERACTION``: the active line of the side (the TREND-005 filter line)
  projected to the bar forming after the close, +/- ``h`` (ENTRY-003, TREND-011).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from gold_forecast.strategy.dow.models import MarketStructure
from gold_forecast.strategy.entry.eligibility import latest_retest_pivot
from gold_forecast.strategy.entry.models import EntrySource, LegRef, PivotRef
from gold_forecast.strategy.entry.settings import fraction_label
from gold_forecast.strategy.entry.zones import (
    correction_corridor,
    correction_subzones,
    retest_zone,
    trendline_zone,
)
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.strategy.trendline.models import Trendline


@dataclass(frozen=True)
class ZoneProposal:
    """A zone one source would create at this close (not yet a candidate).

    ``zone_low`` / ``zone_high`` are analysis prices; for a trendline proposal they are the
    zone of the bar forming after the close (the line moves - ENTRY-003).
    """

    source: EntrySource
    reference_key: tuple[str, ...]
    zone_low: float
    zone_high: float
    fraction: str | None = None
    level_price: float | None = None
    corridor_low: float | None = None
    corridor_high: float | None = None
    pivot: PivotRef | None = None
    line: Trendline | None = None


def correction_proposals(
    leg: LegRef, fractions: Sequence[Fraction], h: float
) -> tuple[ZoneProposal, ...]:
    """Three ``CORRECTION_ZONE`` proposals of the leg. Implements ENTRY-001, ENTRY-003."""
    corridor_low, corridor_high = correction_corridor(leg)
    return tuple(
        ZoneProposal(
            source=EntrySource.CORRECTION_ZONE,
            reference_key=(leg.start_swing_id, leg.end_swing_id, fraction_label(fraction)),
            zone_low=low,
            zone_high=high,
            fraction=fraction_label(fraction),
            level_price=centre,
            corridor_low=corridor_low,
            corridor_high=corridor_high,
        )
        for fraction, centre, low, high in correction_subzones(leg, fractions, h)
    )


def retest_proposal(
    structure: MarketStructure | None, side: Side, h: float, leg: LegRef
) -> tuple[ZoneProposal | None, str | None]:
    """``HL_LH_RETEST`` proposal, or ``(None, reason)``. Implements ENTRY-002, ENTRY-012.

    Reference key = (pivot id, leg id): one retest candidate per (pivot, leg) - ENTRY-013.
    """
    pivot = latest_retest_pivot(structure, side)
    if pivot is None:
        return None, f"no_confirmed_{'HL' if side is Side.BUY else 'LH'}"
    low, high = retest_zone(pivot.price, h)
    ref = PivotRef(
        swing_id=pivot.swing_id,
        kind=pivot.kind,
        label=pivot.label,
        price=pivot.price,
        pivot_time=pivot.pivot_time,
        pivot_bar_index=pivot.pivot_bar_index,
        confirmed_at=pivot.labeled_at,
    )
    proposal = ZoneProposal(
        source=EntrySource.HL_LH_RETEST,
        reference_key=(pivot.swing_id, leg.leg_id),
        zone_low=low,
        zone_high=high,
        level_price=pivot.price,
        pivot=ref,
    )
    return proposal, None


def trendline_proposal(line: Trendline, next_bar_index: int, h: float, leg: LegRef) -> ZoneProposal:
    """``TRENDLINE_INTERACTION`` proposal. Implements ENTRY-003, TREND-011, ENTRY-013.

    Reference key = (line id, version, leg id): one candidate per (line, leg).

    ``line`` must be the active TREND-005 line of the side at the close (the caller checks
    that); the zone is evaluated at the bar forming after the close.
    """
    _, low, high = trendline_zone(line, next_bar_index, h)
    return ZoneProposal(
        source=EntrySource.TRENDLINE_INTERACTION,
        reference_key=(line.trendline_id, str(line.version), leg.leg_id),
        zone_low=low,
        zone_high=high,
        line=line,
    )
