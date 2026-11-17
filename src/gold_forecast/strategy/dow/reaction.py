"""Secondary-reaction evaluator: depth of a correction against the Dow 1/3 - 1/2 - 2/3 marks.

Implements the descriptive part of DOW-04 / DOW-19 only. The Dow 1/3 - 2/3 range is a
**reference**: it is never a minimum for continuation, never a condition for the validity
of a trend, and nothing here feeds the state machine (the Protected HL / LH close rule
alone decides violations - DOW-02, DOW-15, DOW-22). Fibonacci is not used (DOW-04: optional
tool, no level is defined in V1.1). Entry zones built on these fractions belong to
Context 06 (ENTRY-001) and are not computed here.

The impulse is the most recent fully confirmed Structural impulse (UP: Low -> High, DOWN:
High -> Low; ENTRY-001 wording, DATA_CONTRACTS ``latest_impulse``). The measured price
path is the bars **after** the impulse-end pivot bar up to the evaluation bar: the pivot
bar itself is excluded because the order of its High and Low cannot be inferred (SWING-010
spirit). Only bars closed at the evaluation time are used.
"""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

import pandas as pd

from gold_forecast.strategy.dow.models import Impulse, ReactionBand, SecondaryReaction, TrendState
from gold_forecast.strategy.swing.equality import normalized_difference


def reference_levels(impulse: Impulse, fractions: Sequence[Fraction]) -> tuple[float, ...]:
    """Prices at ``fractions`` of the impulse, measured back from its end (DOW-04)."""
    span = impulse.end_price - impulse.start_price  # > 0 for UP, < 0 for DOWN
    return tuple(impulse.end_price - float(f) * span for f in fractions)


def retracement(impulse: Impulse, price: float) -> float:
    """Fraction of the impulse given back at ``price`` (0 = at the end, 1 = at the start)."""
    span = impulse.end_price - impulse.start_price
    return (impulse.end_price - price) / span


def _reached(impulse: Impulse, price: float, level: float, tick_size: float) -> bool:
    """True when ``price`` is at or beyond ``level`` in the retracement direction."""
    diff = normalized_difference(price, level, tick_size)
    return diff <= 0.0 if impulse.direction is TrendState.UP else diff >= 0.0


def _strictly_beyond(impulse: Impulse, price: float, level: float, tick_size: float) -> bool:
    diff = normalized_difference(price, level, tick_size)
    return diff < 0.0 if impulse.direction is TrendState.UP else diff > 0.0


def classify_reaction(
    impulse: Impulse, price: float, levels: Sequence[float], tick_size: float
) -> ReactionBand:
    """Band of ``price`` against the 1/3, 1/2, 2/3 marks ``levels`` (DOW-04, DOW-19).

    At a mark exactly -> the deeper band, except exactly 2/3 which stays in
    ``HALF_TO_TWO_THIRDS`` (inclusive 1/3 - 2/3 corridor). Beyond the impulse start ->
    ``BEYOND_IMPULSE_ORIGIN``. Descriptive only.
    """
    one_third, half, two_thirds = levels
    if _strictly_beyond(impulse, price, impulse.start_price, tick_size):
        return ReactionBand.BEYOND_IMPULSE_ORIGIN
    if _strictly_beyond(impulse, price, two_thirds, tick_size):
        return ReactionBand.BEYOND_TWO_THIRDS
    if _reached(impulse, price, half, tick_size):
        return ReactionBand.HALF_TO_TWO_THIRDS
    if _reached(impulse, price, one_third, tick_size):
        return ReactionBand.ONE_THIRD_TO_HALF
    return ReactionBand.BELOW_ONE_THIRD


def evaluate_reaction(
    impulse: Impulse,
    *,
    bar_times: Sequence[pd.Timestamp],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    to_index: int,
    as_of: pd.Timestamp,
    tick_size: float,
    fractions: Sequence[Fraction],
) -> SecondaryReaction | None:
    """Describe the correction after ``impulse`` using bars ``end_pivot_bar+1 .. to_index``.

    Implements DOW-04 / DOW-19 (reference only). Returns None when no bar after the
    impulse-end pivot bar is available yet. ``bar_times`` etc. are indexed by bar index
    from the analysis anchor; the caller guarantees bar ``to_index`` is closed at
    ``as_of``.
    """
    first = impulse.end_pivot_bar_index + 1
    if to_index < first:
        return None
    up = impulse.direction is TrendState.UP
    extreme_index = first
    for i in range(first, to_index + 1):
        if up and lows[i] < lows[extreme_index] or not up and highs[i] > highs[extreme_index]:
            extreme_index = i  # strict: equal extremes keep the first occurrence
    extreme_price = float(lows[extreme_index] if up else highs[extreme_index])
    close_price = float(closes[to_index])
    levels = reference_levels(impulse, fractions)
    extreme_band = classify_reaction(impulse, extreme_price, levels, tick_size)
    return SecondaryReaction(
        impulse=impulse,
        as_of=as_of,
        level_one_third=levels[0],
        level_half=levels[1],
        level_two_thirds=levels[2],
        extreme_price=extreme_price,
        extreme_bar_time=bar_times[extreme_index],
        extreme_retracement=retracement(impulse, extreme_price),
        extreme_band=extreme_band,
        close_price=close_price,
        close_retracement=retracement(impulse, close_price),
        close_band=classify_reaction(impulse, close_price, levels, tick_size),
        within_corridor=extreme_band
        in (ReactionBand.ONE_THIRD_TO_HALF, ReactionBand.HALF_TO_TWO_THIRDS),
    )
