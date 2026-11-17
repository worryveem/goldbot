"""Structure classifier: HH/HL/LH/LL/EH/EL labels and strict close comparisons.

- ``label_pivot`` implements DOW-11: a confirmed Structural pivot is compared with the
  previous confirmed **same-kind** Structural pivot using the Swing Engine's equal rule
  (``compare_pivots``: ``epsilon = max(2*tick_size, 0.02*ATR_newer)``, SWING-009 /
  SWING-019). ``EQUAL`` becomes ``EH`` / ``EL``, never HH/HL/LH/LL.
- ``close_relation`` implements DOW-17: closes are compared with a protected level
  **strictly**, at the normalized price precision (a whole number of ticks up to float
  noise is snapped to the tick grid - the same helper the Swing Engine uses for equality),
  with no ATR buffer and no other tolerance. Equality is not a break.

No tolerance is invented here: the only tolerance is the LOCKED equal rule of the Swing
Engine, and only for labels; protected-level breaks use none (DOW-06, DOW-17).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from gold_forecast.strategy.dow.models import ProtectedRole, StructureLabel
from gold_forecast.strategy.swing.equality import compare_pivots, normalized_difference
from gold_forecast.strategy.swing.models import PivotKind, PivotRelation, SwingPivot
from gold_forecast.strategy.swing.settings import SwingSettings

_LABEL = {
    (PivotKind.HIGH, PivotRelation.ABOVE): StructureLabel.HH,
    (PivotKind.HIGH, PivotRelation.BELOW): StructureLabel.LH,
    (PivotKind.HIGH, PivotRelation.EQUAL): StructureLabel.EH,
    (PivotKind.LOW, PivotRelation.ABOVE): StructureLabel.HL,
    (PivotKind.LOW, PivotRelation.BELOW): StructureLabel.LL,
    (PivotKind.LOW, PivotRelation.EQUAL): StructureLabel.EL,
}


@dataclass(frozen=True)
class PivotLabel:
    """Label of ``pivot`` and the comparison that produced it."""

    label: StructureLabel
    compared_to: str | None
    difference: float | None
    epsilon: float | None


def label_pivot(
    pivot: SwingPivot,
    previous_same_kind: SwingPivot | None,
    tick_size: float,
    swing_settings: SwingSettings,
) -> PivotLabel:
    """Label a confirmed Structural pivot. Implements DOW-01, DOW-11 (SWING-009, SWING-019).

    ``previous_same_kind`` must be the previous **confirmed** Structural pivot of the same
    kind (by confirmation order), or None for the first one (``FIRST``).
    """
    if previous_same_kind is None:
        return PivotLabel(StructureLabel.FIRST, None, None, None)
    comparison = compare_pivots(previous_same_kind, pivot, tick_size, swing_settings)
    return PivotLabel(
        label=_LABEL[(pivot.kind, comparison.relation)],
        compared_to=previous_same_kind.swing_id,
        difference=comparison.difference,
        epsilon=comparison.epsilon,
    )


class CloseRelation(StrEnum):
    """Position of a price relative to a protected level, from the trend's point of view.

    ``BEYOND``: strictly on the violating side (below a protected HL, above a protected LH).
    ``EQUAL``: exactly at the level at normalized precision - not a break (DOW-17).
    ``INSIDE``: on the protected side.
    """

    BEYOND = "BEYOND"
    EQUAL = "EQUAL"
    INSIDE = "INSIDE"


def close_relation(
    role: ProtectedRole, price: float, level: float, tick_size: float
) -> CloseRelation:
    """Where ``price`` sits against ``level`` for ``role``. Implements DOW-17.

    Strict, normalized-precision comparison; no ATR buffer (DOW-06, DOW-17).
    """
    difference = normalized_difference(price, level, tick_size)
    if difference == 0.0:
        return CloseRelation.EQUAL
    beyond = difference < 0.0 if role is ProtectedRole.PROTECTED_HL else difference > 0.0
    return CloseRelation.BEYOND if beyond else CloseRelation.INSIDE


def protection_violated(role: ProtectedRole, close: float, level: float, tick_size: float) -> bool:
    """True when a **closed** bar's close is strictly beyond the level.

    Implements DOW-02 (close below Protected HL), DOW-14 (strict close above Protected
    LH), DOW-15 (strict close below Protected HL), DOW-17 (equality is not a break) and
    DOW-22 (only these two closes violate a trend).
    """
    return close_relation(role, close, level, tick_size) is CloseRelation.BEYOND


def wick_pierced(
    role: ProtectedRole, high: float, low: float, level: float, tick_size: float
) -> bool:
    """True when the bar's wick crossed the level (audit only - never a break, DOW-02/03)."""
    extreme = low if role is ProtectedRole.PROTECTED_HL else high
    return close_relation(role, extreme, level, tick_size) is CloseRelation.BEYOND
