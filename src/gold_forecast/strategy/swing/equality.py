"""Equal High / Equal Low tolerance (SWING-009, SWING-019) - classification only.

``epsilon = max(2 * tick_size, 0.02 * ATR)`` with the ATR frozen at the **newer** pivot
(SWING-019). Two same-kind pivots whose prices differ by at most epsilon are ``EQUAL``;
the stored pivot prices are never rounded or merged, and the tolerance never changes how
candidates are updated (that uses strict comparison, SWING-019). Turning the relation into
HH/HL/LH/LL/EH/EL is the Dow Engine's job (DOW-11); ``EQUAL`` must never become HH or LL.

``tick_size`` is the broker's ``trade_tick_size`` (``SymbolSpecification``); it is never
assumed (0.01 is only what one broker uses for XAUUSD).

Price differences are compared at the normalized price precision (the wording of DOW-17):
broker prices sit on the tick grid, but a float subtraction such as ``100.2 - 100.0`` gives
``0.20000000000000284``, which would turn a difference of exactly two ticks into "more than
epsilon". When the raw difference is a whole number of ticks up to float noise
(``TICK_GRID_REL_TOL`` of a tick) it is replaced by ``n * tick_size``. This is numerical
hygiene only: stored prices are untouched and no strategy threshold is added.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from gold_forecast.strategy.swing.models import PivotRelation, SwingPivot
from gold_forecast.strategy.swing.settings import SwingSettings

TICK_GRID_REL_TOL = 1e-6  # float noise allowed, as a fraction of one tick (not a price rule)


@dataclass(frozen=True)
class PivotComparison:
    """Relation of ``newer`` to ``older`` with the tolerance that was used."""

    older: SwingPivot
    newer: SwingPivot
    relation: PivotRelation
    epsilon: float
    difference: float  # newer.price - older.price at normalized tick precision


def normalized_difference(newer: float, older: float, tick_size: float) -> float:
    """``newer - older`` snapped to a whole number of ticks when it is one up to float noise."""
    raw = newer - older
    ticks = raw / tick_size
    nearest = round(ticks)
    return nearest * tick_size if abs(ticks - nearest) <= TICK_GRID_REL_TOL else raw


def equal_tolerance(atr_newer: float, tick_size: float, settings: SwingSettings) -> float:
    """``max(2*tick_size, 0.02*ATR_newer)``. Implements SWING-009, SWING-019."""
    if not (math.isfinite(tick_size) and tick_size > 0):
        raise ValueError(f"tick_size must be > 0, got {tick_size!r}")
    if not (math.isfinite(atr_newer) and atr_newer > 0):
        raise ValueError(f"ATR must be > 0, got {atr_newer!r}")
    return max(settings.equal_tick_mult * tick_size, settings.equal_atr_mult * atr_newer)


def compare_pivots(
    older: SwingPivot, newer: SwingPivot, tick_size: float, settings: SwingSettings
) -> PivotComparison:
    """Classify ``newer`` against ``older`` (same symbol, timeframe, level and kind).

    Implements SWING-009 / SWING-019: within epsilon (inclusive) -> ``EQUAL``.
    """
    if (older.symbol, older.timeframe, older.level, older.kind) != (
        newer.symbol,
        newer.timeframe,
        newer.level,
        newer.kind,
    ):
        raise ValueError("Pivots must share symbol, timeframe, level and kind")
    if newer.sequence <= older.sequence:
        raise ValueError("'newer' must be confirmed after 'older'")
    epsilon = equal_tolerance(newer.atr_at_pivot, tick_size, settings)
    difference = normalized_difference(newer.price, older.price, tick_size)
    if abs(difference) <= epsilon:
        relation = PivotRelation.EQUAL
    elif difference > 0:
        relation = PivotRelation.ABOVE
    else:
        relation = PivotRelation.BELOW
    return PivotComparison(older, newer, relation, epsilon, difference)
