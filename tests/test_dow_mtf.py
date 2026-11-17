"""H1 and H4 Dow states are independent (TECHNICAL_SPEC §6.1, ENTRY-008 for closed H4 bars).

Each timeframe has its own Swing input and its own Dow run; nothing is shared, so the
order in which they run does not matter and a disagreement (H4 UP / H1 DOWN, a
TRANSITION on one side) is simply reported per timeframe. Combining them into a
direction filter is Context 06 (ENTRY-006) and is not done here. An H4 view at an H1
time only sees H4 bars already closed at that time.
"""

from __future__ import annotations

import pandas as pd
import pytest

from dow_fixtures import UPDATED, up_case
from gold_forecast.market_data.timeframes import truncate_series
from gold_forecast.strategy.dow import DowStatus, TrendState, analyze_dow
from swing_fixtures import (
    formula_rows,
    frame_from_rows,
    h1_weeks,
    h4_weeks,
    make_series,
    provision,
    run,
)

UP, DOWN, TRANS = TrendState.UP, TrendState.DOWN, TrendState.TRANSITION


@pytest.mark.parametrize(
    ("h4_case", "h1_case", "expected"),
    [
        (up_case(timeframe="H4"), up_case().mirrored(), (UP, DOWN)),
        (up_case(timeframe="H4").mirrored(), up_case(), (DOWN, UP)),
        (up_case([98.99], timeframe="H4"), up_case(), (TRANS, UP)),
        (up_case(timeframe="H4"), up_case([98.99]), (UP, TRANS)),
    ],
)
def test_h1_and_h4_have_independent_states(h4_case, h1_case, expected) -> None:  # noqa: ANN001
    h4, h1 = h4_case.run(), h1_case.run()
    assert (h4.trend_state, h1.trend_state) == expected
    assert h4.timeframe.value == "H4" and h1.timeframe.value == "H1"
    assert all(s.swing_id not in {x.swing_id for x in h1.labeled_swings} for s in h4.labeled_swings)
    # Running them in the other order (or alone) changes nothing: no shared state.
    assert h1_case.run() == h1 and h4_case.run() == h4
    assert h4.direction_available is (expected[0] is not TRANS)
    assert h1.direction_available is (expected[1] is not TRANS)


def test_h4_view_at_an_h1_time_uses_closed_h4_bars_only() -> None:
    case = up_case(timeframe="H4")
    result = case.run()
    bar8_open = case.times()[8]
    assert result.structure_at(case.close_time(8)).trend_state is UP  # H4 bar 8 closed
    mid = bar8_open + pd.Timedelta(hours=2)  # an H1 close inside the unfinished H4 bar 8
    view = result.structure_at(mid)
    assert view.trend_state is TrendState.UNDETERMINED
    assert view.as_of == case.close_time(7) and view.bars_processed == 8
    cut = truncate_series(case.series(), mid)
    assert (
        analyze_dow(
            cut, case.truncated(8).swing(cut), settings=UPDATED, swing_settings=case.swing_settings
        ).structure
        == view
    )


H1_TIMES = h1_weeks(4)
H4_TIMES = h4_weeks(20)
H1 = make_series(frame_from_rows(H1_TIMES, formula_rows(len(H1_TIMES))), "H1")
H4 = make_series(
    frame_from_rows(H4_TIMES, formula_rows(len(H4_TIMES), amplitude=25.0, base=1990.0)), "H4"
)


def real_run(series, warmup):  # noqa: ANN001, ANN201
    settings, manifest = provision(series, warmup=warmup)
    swing = run(series, settings, manifest)
    return analyze_dow(series, swing, settings=UPDATED, swing_settings=settings), settings, manifest


def test_real_swing_runs_per_timeframe_stay_separate() -> None:
    h1, _, _ = real_run(H1, 100)
    h4, h4_settings, h4_manifest = real_run(H4, 60)
    assert h1.status is DowStatus.READY and h4.status is DowStatus.READY
    assert h1.labeled_swings and h4.labeled_swings
    # Every H4 structure seen at an H1-close instant (1h or 3h into an H4 bar, i.e. while
    # that H4 bar is still forming) equals a run on H4 data cut at that instant.
    states = set()
    for open_time in [*H4_TIMES[100::29], *H4_TIMES[526:532:2]]:  # incl. a DOWN period
        for hours in (1, 3):
            t = open_time + pd.Timedelta(hours=hours)
            cut = truncate_series(H4, t)
            assert cut.frame.index[-1] < open_time  # the forming H4 bar is not visible
            swing = run(cut, h4_settings, h4_manifest)
            expected = analyze_dow(cut, swing, settings=UPDATED, swing_settings=h4_settings)
            assert h4.structure_at(t) == expected.structure
            states.add(expected.structure.trend_state)
    assert {UP, DOWN, TRANS} <= states  # the sample crosses H4 trend changes
