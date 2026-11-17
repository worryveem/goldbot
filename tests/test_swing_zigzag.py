"""Hand cases of the one-level ZigZag ATR machine (SWING-001, SWING-004...010, 018...021).

The machine is fed ``Bar`` objects with an explicit ATR so every threshold can be checked
by hand: HIGH confirms on ``Close <= H - k*A``, LOW on ``Close >= L + k*A`` (SWING-005).
With k = 1.5 and A = 2.0 the reversal distance is exactly 3.0 (exact in float).
"""

from __future__ import annotations

import pandas as pd

from gold_forecast.strategy.swing.models import LevelState, Phase, PivotKind
from gold_forecast.strategy.swing.zigzag import (
    DEFER_BOTH_SIDES,
    DEFER_CANDIDATE_STARTED,
    DEFER_EXTREME_UPDATED,
    Bar,
    StepResult,
    step,
)

T0 = pd.Timestamp("2026-01-12 01:00", tz="UTC")
K = 1.5


def bar(i: int, high: float, low: float, close: float, atr: float | None = 2.0) -> Bar:
    t = T0 + pd.Timedelta(hours=i)
    return Bar(i, t, t + pd.Timedelta(hours=1), high, low, close, atr)


def feed(bars: list[Bar], k: float = K, state: LevelState | None = None) -> list[StepResult]:
    state = state or LevelState()
    out = []
    for b in bars:
        res = step(state, b, k)
        out.append(res)
        state = res.state
    return out


def confirmations(results: list[StepResult]) -> list[tuple]:
    return [
        (
            r.confirmation.kind,
            r.confirmation.extreme.price,
            r.confirmation.extreme.bar_index,
            r.confirmation.bar.index,
        )
        for r in results
        if r.confirmation is not None
    ]


def seek_high(price: float, atr: float = 2.0, index: int = 0) -> LevelState:
    """State in SEEK_HIGH with a candidate HIGH at ``price`` on bar ``index``."""
    from gold_forecast.strategy.swing.models import Extreme

    ext = Extreme(price, T0 + pd.Timedelta(hours=index), atr, index)
    return LevelState(Phase.SEEK_HIGH, candidate=ext, last_kind=PivotKind.LOW)


def seek_low(price: float, atr: float = 2.0, index: int = 0) -> LevelState:
    from gold_forecast.strategy.swing.models import Extreme

    ext = Extreme(price, T0 + pd.Timedelta(hours=index), atr, index)
    return LevelState(Phase.SEEK_LOW, candidate=ext, last_kind=PivotKind.HIGH)


# -- SWING-021 bootstrap ----------------------------------------------------------------


def test_swing_021_bootstrap_starts_at_first_usable_atr_and_never_defaults_a_side() -> None:
    results = feed([bar(0, 10, 8, 9, atr=None), bar(1, 10, 8, 9, atr=float("nan"))])
    assert all(not r.state.started for r in results)  # ATR warm-up: nothing tracked
    assert all(not r.paused for r in results)  # not a pause: bootstrap has not started
    res = feed([bar(2, 10, 8, 9)], state=results[-1].state)[0]
    assert res.state.phase is Phase.BOOTSTRAP
    assert (res.state.run_high.price, res.state.run_low.price) == (10, 8)
    assert res.confirmation is None and res.state.last_kind is None


def test_swing_021_first_pivot_high_then_opposite_candidate_starts_next_bar() -> None:
    # b0 opens run_high 10 / run_low 8; b1 moves run_high to 11 (no confirmation of HIGH
    # on that bar); b2 moves run_low to 7.5 but Close 7.9 <= 11 - 3 = 8 confirms HIGH 11.
    # The LOW candidate starts at b3 (7.0), so b2's low 7.5 is NOT the LOW candidate.
    # b4: Close 10.5 >= 7 + 3 = 10 and no new low -> LOW 7 confirmed.
    results = feed(
        [
            bar(0, 10, 8, 9),
            bar(1, 11, 9, 10.5),
            bar(2, 10, 7.5, 7.9),
            bar(3, 8.5, 7.0, 8.0),
            bar(4, 10.6, 7.2, 10.5),
        ]
    )
    assert confirmations(results) == [
        (PivotKind.HIGH, 11.0, 1, 2),
        (PivotKind.LOW, 7.0, 3, 4),
    ]
    assert results[2].confirmation.bootstrap and not results[4].confirmation.bootstrap
    assert results[2].state.phase is Phase.SEEK_LOW and results[2].state.candidate is None
    assert results[3].state.candidate.price == 7.0 and results[3].deferred is None


def test_swing_021_first_pivot_low_when_low_side_reverses_first() -> None:
    # run_low 8 (b0); b1: Close 11.5 >= 8 + 3 = 11 and the bar does not move run_low.
    # It moves run_high (12 > 10) - allowed: LOW is confirmed on a bar that does not
    # update the LOW side (SWING-021).
    results = feed([bar(0, 10, 8, 9), bar(1, 12, 9, 11.5)])
    assert confirmations(results) == [(PivotKind.LOW, 8.0, 0, 1)]
    assert results[1].state.phase is Phase.SEEK_HIGH


def test_swing_021_swing_010_both_sides_on_one_bar_are_deferred() -> None:
    # run_high 110, run_low 100 (ATR 2). A bar inside the range with Close 105 satisfies
    # 105 <= 110 - 3 and 105 >= 100 + 3 -> ambiguous, wait (SWING-010).
    start = feed([bar(0, 110, 100, 105)])[0].state
    results = feed(
        [bar(1, 109, 101, 105), bar(2, 108, 101.5, 106.5), bar(3, 104, 101, 102.5)], state=start
    )
    assert [r.deferred for r in results[:2]] == [DEFER_BOTH_SIDES, DEFER_BOTH_SIDES]
    assert results[0].state == start and results[1].state == start  # data kept while deferred
    assert confirmations(results) == [(PivotKind.HIGH, 110.0, 0, 3)]  # 102.5 < 103: LOW not met


def test_swing_019_bootstrap_equal_extreme_keeps_first_occurrence() -> None:
    results = feed([bar(0, 10, 8, 9), bar(1, 10, 8, 9)])
    assert results[1].state.run_high.bar_index == 0
    assert results[1].state.run_low.bar_index == 0


# -- SWING-005 / SWING-018 confirmation -------------------------------------------------


def test_swing_005_close_exactly_at_threshold_confirms_high_and_low() -> None:
    assert confirmations(feed([bar(1, 99, 96, 97.0)], state=seek_high(100.0))) == [
        (PivotKind.HIGH, 100.0, 0, 1)
    ]
    assert confirmations(feed([bar(1, 104, 101, 103.0)], state=seek_low(100.0))) == [
        (PivotKind.LOW, 100.0, 0, 1)
    ]


def test_swing_005_close_one_tick_short_does_not_confirm() -> None:
    assert feed([bar(1, 99, 96, 97.01)], state=seek_high(100.0))[0].confirmation is None
    assert feed([bar(1, 104, 101, 102.99)], state=seek_low(100.0))[0].confirmation is None


def test_swing_005_wick_beyond_threshold_with_close_short_is_not_a_confirmation() -> None:
    # DEC-SWING-001 §4.1: the Low pierces 97 but the Close stays above it.
    res = feed([bar(1, 99.5, 90.0, 97.5)], state=seek_high(100.0))[0]
    assert res.confirmation is None and res.state.candidate.price == 100.0


def test_swing_018_no_confirmation_on_the_bar_that_moves_the_extreme() -> None:
    # Outside-like bar: new High 101 and Close 91 <= 101 - 3 -> deferred, confirmed on
    # the next bar that does not move the extreme (one confirmation per bar).
    results = feed([bar(1, 101, 90, 91), bar(2, 95, 90, 92)], state=seek_high(100.0))
    assert results[0].confirmation is None and results[0].deferred == DEFER_EXTREME_UPDATED
    assert confirmations(results) == [(PivotKind.HIGH, 101.0, 1, 2)]


def test_swing_018_candidate_started_bar_never_confirms() -> None:
    # Right after a confirmation the LOW candidate opens on the next bar; even if that
    # bar already closes 3 above its own Low, it cannot confirm.
    state = LevelState(Phase.SEEK_LOW, last_kind=PivotKind.HIGH)
    results = feed([bar(5, 104, 100, 103.5), bar(6, 104, 100.5, 103.2)], state=state)
    assert results[0].confirmation is None and results[0].deferred == DEFER_CANDIDATE_STARTED
    assert confirmations(results) == [(PivotKind.LOW, 100.0, 5, 6)]


def test_swing_007_atr_frozen_at_candidate_and_updated_with_it() -> None:
    # Candidate 100 with ATR 2 -> threshold 97, whatever the ATR of later bars (5.0).
    res = feed([bar(1, 99, 96.5, 97.0, atr=5.0)], state=seek_high(100.0, atr=2.0))[0]
    assert res.confirmation is not None and res.confirmation.threshold == 97.0
    # A new high on a bar with ATR 4 moves price, time and ATR: threshold 102 - 6 = 96.
    results = feed(
        [bar(1, 102, 99, 100, atr=4.0), bar(2, 101, 96.5, 97.0, atr=1.0), bar(3, 99, 95, 96.0)],
        state=seek_high(100.0, atr=2.0),
    )
    assert results[0].state.candidate.atr == 4.0 and results[0].state.candidate.bar_index == 1
    assert results[1].confirmation is None  # 97 > 96 although 97 <= 100 - 3
    assert confirmations(results) == [(PivotKind.HIGH, 102.0, 1, 3)]
    assert results[2].confirmation.threshold == 96.0


def test_swing_019_equal_high_does_not_move_the_candidate() -> None:
    res = feed([bar(3, 100.0, 99, 99.5)], state=seek_high(100.0, index=0))[0]
    assert res.state.candidate.bar_index == 0  # first occurrence kept
    res = feed([bar(3, 101, 100.0, 100.5)], state=seek_low(100.0, index=0))[0]
    assert res.state.candidate.bar_index == 0


def test_swing_006_pivots_alternate_and_switch_resets_candidate() -> None:
    results = feed(
        [bar(1, 99, 96, 97), bar(2, 98, 95, 96), bar(3, 99, 94.5, 98.5), bar(4, 98, 95, 97.6)],
        state=seek_high(100.0),
    )
    # HIGH 100 confirmed at b1; LOW candidate opens at b2 (95), moves at b3 (94.5);
    # b4 Close 97.6 >= 94.5 + 3 = 97.5 confirms LOW 94.5.
    assert confirmations(results) == [(PivotKind.HIGH, 100.0, 0, 1), (PivotKind.LOW, 94.5, 3, 4)]
    assert results[1].state.phase is Phase.SEEK_LOW


def test_swing_003_levels_with_different_k_are_independent() -> None:
    bars = [bar(0, 10, 8, 9), bar(1, 11, 9, 10.5), bar(2, 10, 7.5, 7.9), bar(3, 9, 6.9, 7.0)]
    minor = feed(bars, k=1.5)
    structural = feed(bars, k=3.0)
    assert confirmations(minor) == [(PivotKind.HIGH, 11.0, 1, 2)]
    # k=3: 11 - 6 = 5 and 8 + 6 = 14 are never reached -> still bootstrapping
    assert confirmations(structural) == []
    assert structural[-1].state.phase is Phase.BOOTSTRAP
    assert structural[-1].state.run_low.price == 6.9 and minor[-1].state.candidate.price == 6.9


# -- SWING-020 ATR pause ----------------------------------------------------------------


def test_swing_020_unusable_atr_pauses_updates_without_changing_state() -> None:
    start = seek_high(100.0)
    for bad in (0.0, float("nan"), None, -1.0):
        res = step(start, bar(1, 120, 80, 85, atr=bad), K)
        assert res.paused and res.confirmation is None
        assert res.state.candidate == start.candidate and res.state.paused
    # The next usable bar clears the flag and is processed normally.
    paused = step(start, bar(1, 120, 80, 85, atr=0.0), K).state
    res = step(paused, bar(2, 99, 96, 97), K)
    assert not res.state.paused
    assert res.confirmation is not None and res.confirmation.extreme.price == 100.0
