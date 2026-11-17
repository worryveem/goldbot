"""Structure classification and strict close comparisons (DOW-01, DOW-11, DOW-17, SWING-013).

Labels compare a confirmed Structural pivot with the previous confirmed same-kind
Structural pivot; the only tolerance is the LOCKED equal rule of the Swing Engine
(``max(2*tick, 0.02*ATR_newer)``). Protected-level comparisons are strict at normalized
tick precision with no buffer. Expected values are computed by hand in each test.
"""

from __future__ import annotations

import pandas as pd
import pytest

from dow_fixtures import Case, rows_from_closes, up_case
from gold_forecast.market_data.models import Timeframe
from gold_forecast.strategy.dow import (
    CloseRelation,
    ProtectedRole,
    StructureLabel,
    TrendState,
    close_relation,
    label_pivot,
    protection_violated,
    wick_pierced,
)
from gold_forecast.strategy.swing import PivotKind, SwingLevel, SwingPivot, SwingSettings

SETTINGS = SwingSettings(warmup_bars=1)
T0 = pd.Timestamp("2026-01-12 00:00", tz="UTC")


def pivot(price: float, sequence: int, kind: PivotKind, atr: float = 1.0) -> SwingPivot:
    t = T0 + pd.Timedelta(hours=10 * sequence)
    return SwingPivot(
        swing_id=f"swg_{sequence}",
        symbol="XAUUSD",
        timeframe=Timeframe.H1,
        level=SwingLevel.STRUCTURAL,
        kind=kind,
        price=price,
        pivot_time=t,
        pivot_bar_index=10 * sequence,
        confirmed_time=t + pd.Timedelta(hours=3),
        confirmation_bar_time=t + pd.Timedelta(hours=2),
        confirmation_bar_index=10 * sequence + 2,
        confirmation_close=price,
        threshold=price,
        atr_at_pivot=atr,
        k=3.0,
        sequence=sequence,
        bootstrap=False,
        in_warmup=False,
        crosses_long_unclassified_gap=False,
        algorithm_id=SETTINGS.algorithm_id,
        params_hash=SETTINGS.params_hash,
        atr_source="test",
        atr_parity_status="UNVERIFIED",
    )


H, L = PivotKind.HIGH, PivotKind.LOW


# -- A. labels (DOW-11) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "older", "newer", "expected"),
    [
        (H, 105.0, 109.0, StructureLabel.HH),
        (H, 105.0, 101.0, StructureLabel.LH),
        (L, 95.0, 97.0, StructureLabel.HL),
        (L, 95.0, 93.0, StructureLabel.LL),
    ],
)
def test_dow_11_hh_hl_lh_ll_against_previous_same_kind_pivot(kind, older, newer, expected) -> None:  # noqa: ANN001
    result = label_pivot(pivot(newer, 2, kind), pivot(older, 0, kind), 0.01, SETTINGS)
    assert result.label is expected
    assert result.compared_to == "swg_0"
    assert result.difference == pytest.approx(newer - older)


@pytest.mark.parametrize(
    ("kind", "delta", "expected"),
    [
        # ATR 1.0, tick 0.01 -> epsilon = max(0.02, 0.02) = 0.02, inclusive (SWING-019)
        (H, 0.02, StructureLabel.EH),
        (H, -0.02, StructureLabel.EH),
        (H, 0.03, StructureLabel.HH),
        (L, 0.02, StructureLabel.EL),
        (L, -0.02, StructureLabel.EL),
        (L, -0.03, StructureLabel.LL),
    ],
)
def test_dow_11_equal_pivots_are_eh_el_never_hh_or_ll(kind, delta, expected) -> None:  # noqa: ANN001
    base = 100.0
    result = label_pivot(pivot(base + delta, 2, kind), pivot(base, 0, kind), 0.01, SETTINGS)
    assert result.label is expected
    assert result.epsilon == pytest.approx(0.02)


def test_dow_11_equal_uses_atr_of_the_newer_pivot_and_symbol_tick_size() -> None:
    # Newer ATR 10 -> epsilon 0.2: 0.15 apart is EQUAL; coarse tick 0.25 -> epsilon 0.5.
    older, newer = pivot(100.0, 0, H, atr=1.0), pivot(100.15, 2, H, atr=10.0)
    assert label_pivot(newer, older, 0.01, SETTINGS).label is StructureLabel.EH
    coarse_old, coarse_new = pivot(100.0, 0, L), pivot(100.5, 2, L)
    assert label_pivot(coarse_new, coarse_old, 0.25, SETTINGS).label is StructureLabel.EL
    assert label_pivot(coarse_new, coarse_old, 0.01, SETTINGS).label is StructureLabel.HL


def test_dow_11_float_noise_at_the_equal_boundary_does_not_create_hh() -> None:
    # 100.2 - 100.0 = 0.20000000000000284 in float; at tick precision it is 20 ticks = 0.2
    older, newer = pivot(100.0, 0, H, atr=10.0), pivot(100.2, 2, H, atr=10.0)
    assert label_pivot(newer, older, 0.01, SETTINGS).label is StructureLabel.EH


def test_first_pivot_of_each_kind_is_first() -> None:
    result = label_pivot(pivot(100.0, 0, H), None, 0.01, SETTINGS)
    assert result.label is StructureLabel.FIRST
    assert result.compared_to is None


def test_dow_11_engine_labels_the_base_scenario_by_hand() -> None:
    labels = [s.label for s in up_case().run().labeled_swings]
    assert labels == [
        StructureLabel.FIRST,  # L0 95
        StructureLabel.FIRST,  # H0 105
        StructureLabel.HL,  # L1 97 > 95
        StructureLabel.HH,  # H1 109 > 105
        StructureLabel.HL,  # L2 99 > 97
        StructureLabel.HH,  # H2 111 > 109
    ]


def test_dow_11_equal_highs_do_not_confirm_up() -> None:
    # Same as the base start but H1 = 105.01 (within 0.02 of H0 105): EH, so no HH+HL pair.
    case = Case(
        rows_from_closes(
            [100, 96, 100, 104, 101, 98, 103, 105, 102, 101],
            {3: 105.0, 7: 105.01},
            {1: 95.0, 5: 97.0},
        ),
        [("L", 1, 2), ("H", 3, 4), ("L", 5, 6), ("H", 7, 8)],
    )
    result = case.run()
    assert [s.label for s in result.labeled_swings][-1] is StructureLabel.EH
    assert result.trend_state is TrendState.UNDETERMINED


def test_dow_11_equal_lows_do_not_confirm_down() -> None:
    # H0 105, L0 95, H1 103 (LH), L1 94.99: within 0.02 of 95 -> EL, so no LL+LH pair.
    case = Case(
        rows_from_closes(
            [100, 104, 100, 96, 99, 102, 97, 95.5, 98, 99],
            {1: 105.0, 5: 103.0},
            {3: 95.0, 7: 94.99},
        ),
        [("H", 1, 2), ("L", 3, 4), ("H", 5, 6), ("L", 7, 8)],
    )
    result = case.run()
    assert [s.label for s in result.labeled_swings] == [
        StructureLabel.FIRST,
        StructureLabel.FIRST,
        StructureLabel.LH,
        StructureLabel.EL,
    ]
    assert result.trend_state is TrendState.UNDETERMINED


def test_swing_013_minor_pivots_are_never_labeled_or_used() -> None:
    plain = up_case().run()
    with_minor = up_case(minor_specs=[("H", 12, 13), ("L", 13, 14)]).run()
    assert with_minor.labeled_swings == plain.labeled_swings
    assert with_minor.events == plain.events
    assert all(s.swing_id.startswith("swg_") for s in with_minor.labeled_swings)


# -- strict close comparison (DOW-17) ------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "price", "expected"),
    [
        (ProtectedRole.PROTECTED_HL, 98.99, CloseRelation.BEYOND),
        (ProtectedRole.PROTECTED_HL, 99.0, CloseRelation.EQUAL),
        (ProtectedRole.PROTECTED_HL, 99.01, CloseRelation.INSIDE),
        (ProtectedRole.PROTECTED_LH, 101.01, CloseRelation.BEYOND),
        (ProtectedRole.PROTECTED_LH, 101.0, CloseRelation.EQUAL),
        (ProtectedRole.PROTECTED_LH, 100.99, CloseRelation.INSIDE),
    ],
)
def test_dow_17_strict_close_one_tick_matters_equality_does_not_break(
    role, price, expected
) -> None:  # noqa: ANN001
    level = 99.0 if role is ProtectedRole.PROTECTED_HL else 101.0
    assert close_relation(role, price, level, 0.01) is expected
    assert protection_violated(role, price, level, 0.01) is (expected is CloseRelation.BEYOND)


def test_dow_17_float_noise_equal_close_is_not_a_break() -> None:
    level = 0.1 + 0.2  # 0.30000000000000004
    assert close_relation(ProtectedRole.PROTECTED_HL, 0.3, level, 0.01) is CloseRelation.EQUAL
    assert not protection_violated(ProtectedRole.PROTECTED_HL, 0.3, level, 0.01)


def test_dow_17_no_atr_buffer_a_sub_tick_difference_still_counts() -> None:
    # A close half a tick below the level is genuinely below it (no hidden tolerance).
    assert protection_violated(ProtectedRole.PROTECTED_HL, 98.995, 99.0, 0.01)


def test_dow_02_wick_pierce_is_detected_but_is_not_a_violation() -> None:
    role = ProtectedRole.PROTECTED_HL
    assert wick_pierced(role, high=101.0, low=98.5, level=99.0, tick_size=0.01)
    assert not protection_violated(role, 99.5, 99.0, 0.01)
    assert not wick_pierced(role, high=101.0, low=99.0, level=99.0, tick_size=0.01)  # touch
