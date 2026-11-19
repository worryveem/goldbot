"""Pure trendline geometry and price comparisons (TREND-002, TREND-003, TREND-007, TREND-010/011).

- ``line_value``: linear interpolation on the **real observed bar index** axis (TREND-003):
  weekends, daily breaks and missing bars add no index, so the slope never depends on wall
  clock time and no bar is fabricated.
- ``side_of``: position of a price against a level at the normalized price precision - the
  same helper the Swing / Dow engines use (``normalized_difference``): a difference that is a
  whole number of ticks up to float noise is snapped to the tick grid; no tolerance and no
  buffer is added (TREND-010, DOW-17).
- ``breaks_middle_pivot``: the break prerequisite of TREND-001 / TREND-007 (Close > H1 /
  Close < L1, strict; a wick never counts).
- ``closes_beyond_line``: break of an active line by a closed bar (TREND-002, TREND-010).
- ``assess_touch``: touch = wick / quote reaching the tolerance band while the last closed
  bar is on the correct side (TREND-002, TL-04). The band half-width is the Entry ``h`` of
  ENTRY-003 (TREND-011), computed and frozen by the caller (it needs the live spread), so it
  is a required argument here - never defaulted.

Nothing here reads data or changes state; nothing changes the Dow state (DOW-22).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from gold_forecast.strategy.swing.equality import normalized_difference
from gold_forecast.strategy.trendline.models import LineSide, Trendline, TrendlineDirection


def line_value(
    anchor_1_price: float,
    anchor_1_bar_index: int,
    anchor_2_price: float,
    anchor_2_bar_index: int,
    bar_index: int,
) -> float:
    """Value of the line through the two anchors at ``bar_index``. Implements TREND-003."""
    _require_finite(anchor_1_price=anchor_1_price, anchor_2_price=anchor_2_price)
    if anchor_2_bar_index <= anchor_1_bar_index:
        raise ValueError("anchor_2 must be on a later bar than anchor_1")
    slope = (anchor_2_price - anchor_1_price) / (anchor_2_bar_index - anchor_1_bar_index)
    return anchor_1_price + slope * (bar_index - anchor_1_bar_index)


def _require_finite(**values: float) -> None:
    """Refuse NaN / inf prices with a clear error (review R1: no accidental Overflow / NaN)."""
    for name, value in values.items():
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite price, got {value!r}")


def side_of(price: float, level: float, tick_size: float) -> LineSide:
    """``price`` against ``level`` at normalized tick precision (TREND-010, DOW-17).

    Non-finite prices are refused (``ValueError``): no comparison is made on NaN / inf.
    """
    if not (math.isfinite(tick_size) and tick_size > 0):
        raise ValueError(f"tick_size must be > 0, got {tick_size!r}")
    _require_finite(price=price, level=level)
    difference = normalized_difference(price, level, tick_size)
    if difference > 0.0:
        return LineSide.ABOVE
    if difference < 0.0:
        return LineSide.BELOW
    return LineSide.ON


def correct_side(direction: TrendlineDirection) -> LineSide:
    """ABOVE for a BULL line (support), BELOW for a BEAR line (resistance)."""
    return LineSide.ABOVE if direction is TrendlineDirection.BULL else LineSide.BELOW


def breaks_middle_pivot(
    direction: TrendlineDirection, close: float, middle_price: float, tick_size: float
) -> bool:
    """Break prerequisite of a closed bar. Implements TREND-001, TREND-007.

    BULL: Close > H1; BEAR: Close < L1 - strict at normalized precision, equality is no
    break and the wick is never looked at.
    """
    side = side_of(close, middle_price, tick_size)
    return side is (LineSide.ABOVE if direction is TrendlineDirection.BULL else LineSide.BELOW)


def closes_beyond_line(
    direction: TrendlineDirection, close: float, value: float, tick_size: float
) -> bool:
    """True when a **closed** bar closes strictly beyond the line. Implements TREND-002, TREND-010.

    BULL: Close below the line; BEAR: Close above it. Equality (normalized) is no break and
    a wick-only breach is never a break.
    """
    side = side_of(close, value, tick_size)
    return side is (LineSide.BELOW if direction is TrendlineDirection.BULL else LineSide.ABOVE)


@dataclass(frozen=True)
class LinePosition:
    """Where a price sits against a line at one bar (data for Context 06).

    ``distance`` = ``price - line_value`` (positive above the line); ``on_correct_side`` is
    strict (ABOVE a BULL line, BELOW a BEAR line).
    """

    bar_index: int
    line_value: float
    price: float
    side: LineSide
    distance: float
    on_correct_side: bool


def position(line: Trendline, bar_index: int, price: float, tick_size: float) -> LinePosition:
    """Position of ``price`` against ``line`` at ``bar_index`` (TREND-003, TREND-005 data)."""
    value = line.value_at(bar_index)
    side = side_of(price, value, tick_size)
    return LinePosition(
        bar_index=bar_index,
        line_value=value,
        price=price,
        side=side,
        distance=price - value,
        on_correct_side=side is correct_side(line.direction),
    )


@dataclass(frozen=True)
class TouchAssessment:
    """Result of ``assess_touch`` (TREND-002, TL-04).

    ``band_low`` / ``band_high`` = ``line_value -/+ band_half_width``. ``reached_band``: the
    probe price (wick or quote) came into the band from the correct side or went through
    it (BULL: price <= band_high; BEAR: price >= band_low). ``touched`` additionally needs
    the last closed bar on the correct side. A touch is not a break (TL-04): breaks are
    decided only by ``closes_beyond_line`` on closed bars.
    """

    bar_index: int
    line_value: float
    band_half_width: float
    band_low: float
    band_high: float
    probe_price: float
    last_close: float
    in_band: bool
    reached_band: bool
    last_close_on_correct_side: bool
    touched: bool


def assess_touch(
    line: Trendline,
    bar_index: int,
    probe_price: float,
    last_close: float,
    band_half_width: float,
    tick_size: float,
) -> TouchAssessment:
    """Touch test of a line. Implements TREND-002 (touch), TREND-011 (band = Entry ``h``), TL-04.

    ``probe_price`` is the bar wick (BULL: Low, BEAR: High) or the live quote on the side the
    caller uses; ``last_close`` is the close of the last **closed** bar (it must stay on the
    correct side, strictly). ``band_half_width`` is the ``h`` of ENTRY-003 frozen at setup
    creation by the Entry layer; it must be > 0 - there is no default (TREND-011).
    """
    if not (math.isfinite(band_half_width) and band_half_width > 0):
        raise ValueError(
            f"band_half_width must be the Entry h > 0 (TREND-011), got {band_half_width!r}"
        )
    value = line.value_at(bar_index)
    low, high = value - band_half_width, value + band_half_width
    in_band = side_of(probe_price, low, tick_size) is not LineSide.BELOW and (
        side_of(probe_price, high, tick_size) is not LineSide.ABOVE
    )
    if line.direction is TrendlineDirection.BULL:
        reached = side_of(probe_price, high, tick_size) is not LineSide.ABOVE
    else:
        reached = side_of(probe_price, low, tick_size) is not LineSide.BELOW
    close_ok = side_of(last_close, value, tick_size) is correct_side(line.direction)
    return TouchAssessment(
        bar_index=bar_index,
        line_value=value,
        band_half_width=band_half_width,
        band_low=low,
        band_high=high,
        probe_price=probe_price,
        last_close=last_close,
        in_band=in_band,
        reached_band=reached,
        last_close_on_correct_side=close_ok,
        touched=reached and close_ok,
    )
