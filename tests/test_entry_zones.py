"""Pure entry-zone geometry (ENTRY-001...004, ENTRY-008, ENTRY-010). Hand-computed values only."""

from __future__ import annotations

from fractions import Fraction

import pandas as pd
import pytest

from gold_forecast.market_data.models import PriceSource
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.entry import (
    LegRef,
    PriceBasisError,
    correction_corridor,
    correction_levels,
    correction_subzones,
    executable_band,
    half_width,
    intersection,
    ranges_meet,
    retest_zone,
)
from gold_forecast.strategy.entry.models import PricePosition
from gold_forecast.strategy.entry.zones import price_position
from gold_forecast.strategy.trendline import Side

T0 = pd.Timestamp("2026-01-13 10:00", tz="UTC")
THIRDS = (Fraction(1, 3), Fraction(1, 2), Fraction(2, 3))
MULTS = {"atr_mult": 0.10, "spread_mult": 2, "tick_mult": 2}
TICK = 0.01


def leg(start: float, end: float) -> LegRef:
    direction = TrendState.UP if end > start else TrendState.DOWN
    return LegRef("leg", direction, "s", "e", start, end, 1, 3, T0)


# -- ENTRY-003: h -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("atr", "spread", "tick", "expected"),
    [
        (4.0, 0.30, 0.01, 0.60),  # 2*spread = 0.60 > 0.10*4 = 0.40 > 2*tick = 0.02
        (10.0, 0.30, 0.01, 1.00),  # 0.10*ATR = 1.00 wins
        (0.05, 0.0, 0.01, 0.02),  # 2*tick = 0.02 wins (zero bar spread is valid data)
        (2.0, 0.05, 0.25, 0.50),  # tick 0.25 (another symbol): 2*tick = 0.50 wins
    ],
)
def test_entry_003_half_width_is_the_largest_of_the_three_terms(atr, spread, tick, expected):
    assert half_width(atr, spread, tick, **MULTS) == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize(
    ("atr", "spread", "tick"),
    [(0.0, 0.3, 0.01), (float("nan"), 0.3, 0.01), (4.0, -0.1, 0.01), (4.0, 0.3, 0.0)],
)
def test_entry_003_half_width_refuses_unusable_inputs(atr, spread, tick):
    with pytest.raises(ValueError):
        half_width(atr, spread, tick, **MULTS)


# -- ENTRY-001: correction levels, corridor, narrow zones ------------------------------------


def test_entry_001_levels_up_use_exact_thirds():
    # 97 -> 109, span 12: 109 - 4 = 105, 109 - 6 = 103, 109 - 8 = 101
    assert correction_levels(leg(97, 109), THIRDS) == pytest.approx((105, 103, 101), abs=1e-12)


def test_entry_001_levels_down_are_symmetric():
    # 103 -> 91 (DOWN), span 12: 91 + 4 = 95, 91 + 6 = 97, 91 + 8 = 99
    assert correction_levels(leg(103, 91), THIRDS) == pytest.approx((95, 97, 99), abs=1e-12)


def test_entry_001_levels_are_not_rounded_early():
    # 97.5 -> 113, span 15.5: 1/3 -> 113 - 31/6 = 107.8333..., 2/3 -> 113 - 31/3 = 102.6666...
    one_third, half, two_thirds = correction_levels(leg(97.5, 113), THIRDS)
    assert one_third == pytest.approx(113 - 31 / 6, abs=1e-12)
    assert half == pytest.approx(105.25, abs=1e-12)
    assert two_thirds == pytest.approx(113 - 31 / 3, abs=1e-12)
    assert round(one_third, 2) != one_third  # kept at full float precision


def test_entry_001_fractions_are_dow_thirds_not_fibonacci():
    one_third, _, two_thirds = correction_levels(leg(97, 109), THIRDS)
    fib_382, fib_618 = 109 - 0.382 * 12, 109 - 0.618 * 12
    assert abs(one_third - fib_382) > 0.5 and abs(two_thirds - fib_618) > 0.5


def test_entry_001_corridor_is_one_third_to_two_thirds():
    assert correction_corridor(leg(97, 109)) == pytest.approx((101, 105))
    assert correction_corridor(leg(103, 91)) == pytest.approx((95, 99))


def test_entry_001_entry_003_subzones_centred_and_clipped_to_corridor():
    zones = correction_subzones(leg(97, 109), THIRDS, 0.6)
    assert [z[0] for z in zones] == list(THIRDS)
    assert [z[1:] for z in zones] == [
        pytest.approx((105, 104.4, 105.0)),  # 1/3: top clipped at the corridor (105)
        pytest.approx((103, 102.4, 103.6)),  # 1/2: full width
        pytest.approx((101, 101.0, 101.6)),  # 2/3: bottom clipped at the corridor (101)
    ]


def test_entry_001_sell_subzones_mirror_the_buy_ones():
    zones = correction_subzones(leg(103, 91), THIRDS, 0.6)
    assert [z[2:] for z in zones] == [
        pytest.approx((95.0, 95.6)),
        pytest.approx((96.4, 97.6)),
        pytest.approx((98.4, 99.0)),
    ]


def test_entry_001_wide_h_never_leaves_the_corridor_and_keeps_the_centre():
    for _, centre, low, high in correction_subzones(leg(97, 109), THIRDS, 5.0):
        assert 101 <= low <= centre <= high <= 105


def test_entry_001_pullback_shallower_than_one_third_reaches_no_correction_zone():
    zones = correction_subzones(leg(97, 109), THIRDS, 0.6)
    for price in (105.01, 106.0, 108.9):  # less than 1/3 of the impulse given back
        assert not any(ranges_meet(price, price, low, high, TICK) for _, _, low, high in zones)
    assert ranges_meet(105.0, 105.0, zones[0][2], zones[0][3], TICK)  # exactly 1/3 does


# -- ENTRY-002: retest zone -------------------------------------------------------------------


def test_entry_002_retest_zone_is_pivot_plus_minus_h():
    assert retest_zone(97.5, 0.6) == pytest.approx((96.9, 98.1))
    with pytest.raises(ValueError):
        retest_zone(97.5, 0.0)


# -- ENTRY-003 / ENTRY-008: executable band ---------------------------------------------------


def test_entry_003_buy_band_is_ask_side_sell_band_is_bid_side():
    assert executable_band(102.4, 103.6, Side.BUY, 0.3, PriceSource.BID) == pytest.approx(
        (102.7, 103.9)
    )
    assert executable_band(102.4, 103.6, Side.SELL, 0.3, PriceSource.BID) == (102.4, 103.6)


def test_entry_003_unknown_candle_basis_is_not_converted():
    with pytest.raises(PriceBasisError):
        executable_band(102.4, 103.6, Side.BUY, 0.3, PriceSource.UNKNOWN)


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_q108_last_trade_basis_has_no_spread_adjustment(side):
    # Binance last-trade candles: the executable band is the analysis band for both sides,
    # whatever the live spread (the live touch is checked on best Ask / Bid).
    assert executable_band(102.4, 103.6, side, 0.3, PriceSource.LAST) == (102.4, 103.6)
    assert executable_band(102.4, 103.6, side, 0.0, "last") == (102.4, 103.6)


def test_entry_008_band_keeps_low_below_high_and_refuses_bad_input():
    with pytest.raises(ValueError):
        executable_band(103.6, 102.4, Side.BUY, 0.3, PriceSource.BID)
    with pytest.raises(ValueError):
        executable_band(102.4, 103.6, Side.BUY, -0.1, PriceSource.BID)


# -- ENTRY-010 / ENTRY-004: inclusive comparisons, intersection --------------------------------


def test_entry_010_ranges_meet_is_inclusive_at_tick_precision():
    assert ranges_meet(103.6, 103.6, 102.4, 103.6, TICK)  # upper boundary
    assert ranges_meet(102.4, 102.4, 102.4, 103.6, TICK)  # lower boundary
    assert not ranges_meet(103.61, 103.61, 102.4, 103.6, TICK)
    assert not ranges_meet(102.39, 102.39, 102.4, 103.6, TICK)
    assert ranges_meet(0.1 + 0.2, 0.1 + 0.2, 0.2, 0.3, TICK)  # float noise on the grid


def test_entry_004_intersection_never_union():
    assert intersection([(97.275, 98.475), (96.9, 98.1)], TICK) == pytest.approx((97.275, 98.1))
    assert intersection([(101.0, 101.6), (102.4, 103.6)], TICK) is None
    assert intersection([(101.0, 102.4), (102.4, 103.6)], TICK) == pytest.approx((102.4, 102.4))
    assert intersection([], TICK) is None


def test_price_position_is_inclusive():
    assert price_position(103.6, 102.4, 103.6, TICK) is PricePosition.INSIDE
    assert price_position(103.7, 102.4, 103.6, TICK) is PricePosition.ABOVE
    assert price_position(102.3, 102.4, 103.6, TICK) is PricePosition.BELOW
