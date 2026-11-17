"""Secondary reaction (DOW-04, DOW-19): descriptive 1/3 - 1/2 - 2/3 depth, never a condition.

Hand impulse: Low 100 -> High 130 (span 30) so the reference prices are 120 (1/3),
115 (1/2) and 110 (2/3). DOWN uses the mirror High 130 -> Low 100 (levels 110, 115, 120).
The engine cases reuse the base UP scenario: impulse L2 99 -> H2 111 (levels 107, 105, 103).
"""

from __future__ import annotations

from fractions import Fraction

import pandas as pd
import pytest

from dow_fixtures import up_case
from gold_forecast.strategy.dow import (
    Impulse,
    ReactionBand,
    TrendState,
    classify_reaction,
    evaluate_reaction,
    reference_levels,
    retracement,
)

T = pd.Timestamp("2026-01-12 10:00", tz="UTC")
FRACTIONS = (Fraction(1, 3), Fraction(1, 2), Fraction(2, 3))
UP_IMPULSE = Impulse(TrendState.UP, "lo", "hi", 100.0, 130.0, 0, 5, T)
DOWN_IMPULSE = Impulse(TrendState.DOWN, "hi", "lo", 130.0, 100.0, 0, 5, T)
B = ReactionBand


def test_dow_04_reference_levels_are_exact_thirds_and_half() -> None:
    assert reference_levels(UP_IMPULSE, FRACTIONS) == pytest.approx((120.0, 115.0, 110.0))
    assert reference_levels(DOWN_IMPULSE, FRACTIONS) == pytest.approx((110.0, 115.0, 120.0))
    assert retracement(UP_IMPULSE, 115.0) == pytest.approx(0.5)
    assert retracement(DOWN_IMPULSE, 120.0) == pytest.approx(2 / 3)


@pytest.mark.parametrize(
    ("price", "expected"),
    [
        (125.0, B.BELOW_ONE_THIRD),  # 1/6: shallower than 1/3 is still a valid correction
        (120.01, B.BELOW_ONE_THIRD),
        (120.0, B.ONE_THIRD_TO_HALF),  # exactly 1/3
        (117.0, B.ONE_THIRD_TO_HALF),
        (115.0, B.HALF_TO_TWO_THIRDS),  # exactly 1/2
        (110.0, B.HALF_TO_TWO_THIRDS),  # exactly 2/3 (inclusive corridor)
        (109.99, B.BEYOND_TWO_THIRDS),
        (100.0, B.BEYOND_TWO_THIRDS),  # back at the impulse origin, not beyond it
        (99.99, B.BEYOND_IMPULSE_ORIGIN),
    ],
)
def test_dow_04_19_bands_up(price, expected) -> None:  # noqa: ANN001
    levels = reference_levels(UP_IMPULSE, FRACTIONS)
    assert classify_reaction(UP_IMPULSE, price, levels, 0.01) is expected


@pytest.mark.parametrize(
    ("price", "expected"),
    [
        (105.0, B.BELOW_ONE_THIRD),
        (110.0, B.ONE_THIRD_TO_HALF),
        (115.0, B.HALF_TO_TWO_THIRDS),
        (120.0, B.HALF_TO_TWO_THIRDS),
        (125.0, B.BEYOND_TWO_THIRDS),
        (130.01, B.BEYOND_IMPULSE_ORIGIN),
    ],
)
def test_dow_04_19_bands_down_are_symmetric(price, expected) -> None:  # noqa: ANN001
    levels = reference_levels(DOWN_IMPULSE, FRACTIONS)
    assert classify_reaction(DOWN_IMPULSE, price, levels, 0.01) is expected


def test_dow_04_float_noise_at_a_reference_does_not_change_the_band() -> None:
    # Impulse 0.1 -> 0.4: the 1/3 mark is 0.30000000000000004 in float, the price 0.3.
    impulse = Impulse(TrendState.UP, "a", "b", 0.1, 0.4, 0, 1, T)
    levels = reference_levels(impulse, FRACTIONS)
    assert classify_reaction(impulse, 0.3, levels, 0.01) is B.ONE_THIRD_TO_HALF


def test_evaluate_reaction_uses_bars_after_the_impulse_end_bar_only() -> None:
    # Bars 0..8; impulse end pivot on bar 5. Bar 5's own low (90) is excluded; deepest low
    # after it is 112 on bar 7 (two equal lows on 7 and 8: the first one is kept).
    times = [T + pd.Timedelta(hours=i) for i in range(9)]
    lows = [100, 104, 108, 112, 120, 90, 118, 112, 112]
    highs = [x + 5 for x in lows]
    closes = [x + 2 for x in lows]
    r = evaluate_reaction(
        UP_IMPULSE,
        bar_times=times,
        highs=highs,
        lows=lows,
        closes=closes,
        to_index=8,
        as_of=times[8] + pd.Timedelta(hours=1),
        tick_size=0.01,
        fractions=FRACTIONS,
    )
    assert r.extreme_price == 112.0 and r.extreme_bar_time == times[7]
    assert r.extreme_retracement == pytest.approx(18 / 30)  # between 1/2 (115) and 2/3 (110)
    assert r.extreme_band is B.HALF_TO_TWO_THIRDS and r.within_corridor
    assert r.close_price == 114.0 and r.close_band is B.HALF_TO_TWO_THIRDS  # 16/30
    assert (
        evaluate_reaction(
            UP_IMPULSE,
            bar_times=times,
            highs=highs,
            lows=lows,
            closes=closes,
            to_index=5,
            as_of=times[5],
            tick_size=0.01,
            fractions=FRACTIONS,
        )
        is None
    )


def test_dow_19_deep_reaction_without_close_break_keeps_up() -> None:
    # Bars 13/14 retrace beyond 2/3 of 99 -> 111 (lows 102.9, 100.9) but close above 99.
    result = up_case().run()
    reaction = result.structure.secondary_reaction
    assert result.trend_state is TrendState.UP
    assert (reaction.level_one_third, reaction.level_half, reaction.level_two_thirds) == (
        pytest.approx(107.0),
        pytest.approx(105.0),
        pytest.approx(103.0),
    )
    assert reaction.extreme_price == pytest.approx(100.9)
    assert reaction.extreme_band is B.BEYOND_TWO_THIRDS and not reaction.within_corridor


@pytest.mark.parametrize(
    ("close", "band"),
    [(108.0, B.BELOW_ONE_THIRD), (106.0, B.ONE_THIRD_TO_HALF), (104.0, B.HALF_TO_TWO_THIRDS)],
)
def test_dow_19_reaction_depth_never_changes_the_state(close, band) -> None:  # noqa: ANN001
    # Replace bars 13/14 by a single bar closing at ``close`` (low = close - 0.1).
    closes = [r[3] for r in up_case().rows[:13]] + [close]
    result = up_case(closes=closes).run()
    assert result.structure.secondary_reaction.close_band is band
    assert result.trend_state is TrendState.UP
    assert [e.kind.value for e in result.events if e.bar_index == 13] == []


def test_dow_04_close_break_enters_transition_whatever_the_reaction_label() -> None:
    result = up_case([98.99]).run()
    assert result.trend_state is TrendState.TRANSITION
    assert result.structure.secondary_reaction is None  # no direction, no impulse
    before = result.structure_at(up_case([98.99]).close_time(14)).secondary_reaction
    assert before.close_band is B.BEYOND_TWO_THIRDS


def test_reaction_reference_is_locked_in_settings() -> None:
    from gold_forecast.strategy.dow import DowConfigError, DowSettings, SameBarOrder

    with pytest.raises(DowConfigError, match="LOCKED"):
        DowSettings(
            same_bar_order=SameBarOrder.UPDATED_PROTECTION,
            reaction_reference=(Fraction(382, 1000), Fraction(1, 2), Fraction(618, 1000)),
        )
