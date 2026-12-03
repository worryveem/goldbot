"""Pure entry-zone geometry (ENTRY-001...004, ENTRY-008, ENTRY-010, TREND-011).

- ``half_width``: ``h = max(0.10*ATR14, 2*spread, 2*tick_size)`` (ENTRY-003), frozen by the
  caller at setup creation; ATR14 per RISK-013, spread per ENTRY-009.
- ``correction_levels`` / ``correction_subzones``: the 1/3 - 2/3 corridor of the latest
  confirmed Structural impulse and three narrow zones centred on 1/3, 1/2, 2/3, clipped to
  the corridor (ENTRY-001, ENTRY-003). Exact fractions, no early rounding, no Fibonacci.
- ``retest_zone``: confirmed Structural HL / LH price +/- ``h`` (ENTRY-002, ENTRY-012).
- ``trendline_zone``: line value at the current real bar +/- ``h`` (ENTRY-003, TREND-011).
- ``executable_band``: analysis-price band converted to the executable quote side with the
  contemporaneous spread - BUY Ask, SELL Bid (ENTRY-003, ENTRY-008, DOW-18); last-trade
  candles (Binance, Q-108) use no spread adjustment.
- ``intersection`` / ``ranges_meet``: inclusive comparisons at normalized tick precision
  (ENTRY-004 intersection, ENTRY-010 touch).

Nothing here reads data, keeps state or decides eligibility.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from fractions import Fraction

from gold_forecast.market_data.models import PriceSource
from gold_forecast.strategy.dow.models import Impulse
from gold_forecast.strategy.dow.reaction import reference_levels
from gold_forecast.strategy.entry.models import LegRef, PricePosition
from gold_forecast.strategy.swing.equality import normalized_difference
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.strategy.trendline.models import Trendline


class PriceBasisError(ValueError):
    """Analysis prices cannot be converted to executable quotes (unknown candle basis)."""


def _finite(name: str, value: float) -> float:
    if value is None or not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return float(value)


def half_width(
    atr14: float,
    spread: float,
    tick_size: float,
    *,
    atr_mult: float,
    spread_mult: float,
    tick_mult: float,
) -> float:
    """``max(atr_mult*ATR14, spread_mult*spread, tick_mult*tick_size)``. Implements ENTRY-003.

    ATR14 must be usable (> 0, SWING-020), the spread >= 0 and the tick size > 0; the
    multipliers come from the LOCKED config (0.10 / 2 / 2) - never defaulted here.
    """
    atr = _finite("atr14", atr14)
    spr = _finite("spread", spread)
    tick = _finite("tick_size", tick_size)
    if atr <= 0:
        raise ValueError(f"ATR14 must be > 0 (SWING-020), got {atr!r}")
    if spr < 0:
        raise ValueError(f"spread must be >= 0, got {spr!r}")
    if tick <= 0:
        raise ValueError(f"tick_size must be > 0, got {tick!r}")
    return max(atr_mult * atr, spread_mult * spr, tick_mult * tick)


def correction_levels(leg: LegRef, fractions: Sequence[Fraction]) -> tuple[float, ...]:
    """Prices at ``fractions`` of the impulse measured back from its end. Implements ENTRY-001.

    UP (Low -> High): ``end - f*(end - start)``; DOWN (High -> Low): the same formula,
    which moves up from the low. Exact fractions (``Fraction``), float only at the end.
    """
    impulse = Impulse(
        direction=leg.direction,
        start_swing_id=leg.start_swing_id,
        end_swing_id=leg.end_swing_id,
        start_price=leg.start_price,
        end_price=leg.end_price,
        start_pivot_bar_index=leg.start_pivot_bar_index,
        end_pivot_bar_index=leg.end_pivot_bar_index,
        available_at=leg.available_at,
    )
    return reference_levels(impulse, fractions)


def correction_corridor(leg: LegRef) -> tuple[float, float]:
    """The 1/3 - 2/3 retracement corridor ``(low, high)`` of the impulse (ENTRY-001)."""
    one_third, two_thirds = correction_levels(leg, (Fraction(1, 3), Fraction(2, 3)))
    return min(one_third, two_thirds), max(one_third, two_thirds)


def correction_subzones(
    leg: LegRef, fractions: Sequence[Fraction], h: float
) -> tuple[tuple[Fraction, float, float, float], ...]:
    """``(fraction, centre, low, high)`` of each narrow zone. Implements ENTRY-001, ENTRY-003.

    Each zone is ``centre +/- h`` clipped to the 1/3 - 2/3 corridor, so a pullback
    shallower than 1/3 never reaches a correction zone (ENTRY-001: it is still compatible
    with Dow - DOW-04 / DOW-19 - and may only trigger another entry type).
    """
    if not (math.isfinite(h) and h > 0):
        raise ValueError(f"h must be > 0, got {h!r}")
    corridor_low, corridor_high = correction_corridor(leg)
    out = []
    for fraction, centre in zip(fractions, correction_levels(leg, fractions), strict=True):
        low = max(centre - h, corridor_low)
        high = min(centre + h, corridor_high)
        out.append((fraction, centre, low, high))
    return tuple(out)


def retest_zone(pivot_price: float, h: float) -> tuple[float, float]:
    """``pivot +/- h`` around a confirmed Structural HL / LH. Implements ENTRY-002, ENTRY-012."""
    price = _finite("pivot_price", pivot_price)
    if not (math.isfinite(h) and h > 0):
        raise ValueError(f"h must be > 0, got {h!r}")
    return price - h, price + h


def trendline_zone(line: Trendline, bar_index: int, h: float) -> tuple[float, float, float]:
    """``(line_value, low, high)`` at the real bar ``bar_index``. Implements ENTRY-003, TREND-011.

    The zone follows the line projected to the current bar (TREND-003 real-bar axis);
    the touch layer freezes it in the ``TouchEvent`` when the touch happens.
    """
    if not (math.isfinite(h) and h > 0):
        raise ValueError(f"h must be > 0, got {h!r}")
    value = line.value_at(bar_index)
    return value, value - h, value + h


def executable_band(
    analysis_low: float,
    analysis_high: float,
    side: Side,
    spread: float,
    price_basis: PriceSource | str,
) -> tuple[float, float]:
    """Executable quote band for ``side``. Implements ENTRY-003, ENTRY-008 (DOW-18).

    Bid candles (``PriceSource.BID``, MT5): a BUY executes at Ask = Bid + spread, so the Ask
    band is the analysis band shifted up by the contemporaneous spread; a SELL executes at
    Bid, so its band is the analysis band. Last-trade candles (``PriceSource.LAST``, Binance,
    Q-108): the spread adjustment is 0, the band is the analysis band for both sides and the
    live touch is validated on the best Ask (BUY) / Bid (SELL). An ``unknown`` basis cannot
    be converted safely -> ``PriceBasisError`` (fail closed; no fixed-dollar band, no guess).
    """
    low, high = _finite("analysis_low", analysis_low), _finite("analysis_high", analysis_high)
    spr = _finite("spread", spread)
    if spr < 0:
        raise ValueError(f"spread must be >= 0, got {spr!r}")
    if low > high:
        raise ValueError("analysis_low must be <= analysis_high")
    basis = PriceSource(price_basis)
    if basis is PriceSource.LAST:
        return low, high  # Q-108: spread adjustment 0
    if basis is not PriceSource.BID:
        raise PriceBasisError(
            f"Candle price basis {basis.value!r} cannot be converted to "
            "executable Ask/Bid quotes (ENTRY-003, DOW-18)"
        )
    shift = spr if side is Side.BUY else 0.0
    return low + shift, high + shift


def at_or_below(a: float, b: float, tick_size: float) -> bool:
    """``a <= b`` at normalized tick precision (equality up to float noise counts)."""
    return normalized_difference(a, b, tick_size) <= 0.0


def ranges_meet(low_a: float, high_a: float, low_b: float, high_b: float, tick_size: float) -> bool:
    """True when two closed ranges share at least one price (inclusive, tick precision).

    Implements the inclusive boundaries of ENTRY-010 (touch) and ENTRY-004 (overlap).
    """
    return at_or_below(low_a, high_b, tick_size) and at_or_below(low_b, high_a, tick_size)


def intersection(
    zones: Sequence[tuple[float, float]], tick_size: float
) -> tuple[float, float] | None:
    """Common part of closed zones, or None when it is empty. Implements ENTRY-004.

    A single shared price is a (degenerate) intersection: the zones overlap, so they must
    not produce two signals for the same interaction. Never the union.
    """
    if not zones:
        return None
    low = max(z[0] for z in zones)
    high = min(z[1] for z in zones)
    if not at_or_below(low, high, tick_size):
        return None
    return (low, max(low, high))


def price_position(price: float, low: float, high: float, tick_size: float) -> PricePosition:
    """Where ``price`` sits against ``[low, high]`` (inclusive, tick precision) - audit only."""
    if not at_or_below(low, price, tick_size):
        return PricePosition.BELOW
    if not at_or_below(price, high, tick_size):
        return PricePosition.ABOVE
    return PricePosition.INSIDE
