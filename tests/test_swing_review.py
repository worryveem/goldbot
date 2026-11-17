"""Prompt #06 review: regressions for the fixed defects and extra boundary cases.

R1  ``mode`` had a default (HISTORICAL): a runtime forgetting it would accept unverified
    live gaps (Q-097). It is now a required argument (fail closed).
R2  Equal classification compared raw float differences: ``100.2 - 100.0`` is
    ``0.20000000000000284`` > epsilon 0.2, so two pivots exactly two ticks apart (tick 0.1)
    were ABOVE instead of EQUAL (SWING-009/019 boundary). Differences are now compared at
    the normalized tick precision.
R3  The manifest did not bind the symbol specification: a changed ``trade_tick_size``
    went unnoticed in a run without snapshot. The manifest now records ``symbol_spec``.
"""

from __future__ import annotations

import pandas as pd
import pytest

from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.models import CandleSeries, DataStatus, Timeframe
from gold_forecast.market_data.validation import validate_candles
from gold_forecast.strategy.swing import (
    InputMode,
    PivotKind,
    PivotRelation,
    PivotStatus,
    SwingEngine,
    SwingLevel,
    SwingStatus,
    compare_pivots,
    detect_swings,
)
from gold_forecast.strategy.swing.equality import normalized_difference
from gold_forecast.strategy.swing.models import LevelState, Phase
from gold_forecast.strategy.swing.zigzag import Bar, step
from md_fixtures import CLOCK, RULES
from swing_fixtures import (
    GAP_POLICY,
    frame_from_rows,
    h1_weeks,
    make_series,
    make_spec,
    provision,
    run,
)
from test_swing_data_quality import h4_complete, h4_with_hole
from test_swing_equality_config import SETTINGS as EQ_SETTINGS
from test_swing_equality_config import pivot

FLAT = (100.0, 101.0, 99.0, 100.0)
TIMES = h1_weeks(1)


# -- R1: the data origin must be stated --------------------------------------------------


def test_r1_mode_is_required_no_silent_historical_default() -> None:
    series = make_series(frame_from_rows(TIMES[:30], [FLAT] * 30))
    settings, manifest = provision(series, warmup=20)
    with pytest.raises(TypeError):
        SwingEngine(manifest=manifest, settings=settings, spec=make_spec(), gap_policy=GAP_POLICY)
    with pytest.raises(TypeError):
        detect_swings(
            series, manifest=manifest, settings=settings, spec=make_spec(), gap_policy=GAP_POLICY
        )


# -- R2: equal boundary at normalized tick precision -------------------------------------


@pytest.mark.parametrize(
    ("tick", "atr", "newer", "relation"),
    [
        (0.1, 2.0, 100.2, PivotRelation.EQUAL),  # eps = max(0.2, 0.04) = 0.2: exactly 2 ticks
        (0.1, 2.0, 99.8, PivotRelation.EQUAL),
        (0.1, 2.0, 100.3, PivotRelation.ABOVE),  # +1 tick beyond epsilon
        (0.1, 2.0, 99.7, PivotRelation.BELOW),
        (0.01, 2.5, 100.05, PivotRelation.EQUAL),  # eps = 0.02 * 2.5 = 0.05 (ATR side)
        (0.01, 2.5, 100.06, PivotRelation.ABOVE),
        (0.01, 2.5, 100.04, PivotRelation.EQUAL),
        (0.01, 2.5, 99.94, PivotRelation.BELOW),
    ],
)
def test_r2_swing_009_equal_boundary_is_exact_on_the_tick_grid(tick, atr, newer, relation) -> None:  # noqa: ANN001
    cmp = compare_pivots(pivot(100.0, atr, 0), pivot(newer, atr, 2), tick, EQ_SETTINGS)
    assert cmp.relation is relation
    assert cmp.newer.price == newer  # the stored extreme is never rounded


def test_r2_off_grid_differences_are_not_snapped() -> None:
    assert normalized_difference(100.2, 100.0, 0.1) == 2 * 0.1
    assert normalized_difference(100.123, 100.0, 0.01) == 100.123 - 100.0  # not a whole tick


# -- R3: the manifest binds the symbol specification -------------------------------------


def test_r3_changed_tick_size_after_provisioning_blocks_without_snapshot() -> None:
    series = make_series(frame_from_rows(TIMES[:30], [FLAT] * 30))
    settings, manifest = provision(series, warmup=20, spec=make_spec(tick_size=0.01))
    assert manifest.algorithm_versions["symbol_spec"] == make_spec(tick_size=0.01).spec_hash
    result = run(series, settings, manifest, spec=make_spec(tick_size=0.05))
    assert result.status is SwingStatus.BLOCKED
    assert result.reasons == ("manifest_symbol_spec_mismatch",)


# -- threshold boundary with the real ATR of Market Data ---------------------------------


@pytest.mark.parametrize(("close16", "confirm_bar"), [(105.0, 16), (104.99, 17)])
def test_swing_005_structural_close_at_threshold_with_real_atr(close16, confirm_bar) -> None:  # noqa: ANN001
    # Bars 0-14 flat (TR 2 -> ATR14 = 2.0). STRUCTURAL bootstrap at bar 14: run_low 99
    # (ATR 2.0) -> LOW threshold 99 + 3*2 = 105 exactly. Bar 16 closes at 105.0 (confirms)
    # or 104.99 (does not); bar 17 closes at 106 and confirms in the second case. The ATR
    # of bars 15-17 differs from 2.0 but is never used for this decision (SWING-007).
    rows = [FLAT] * 15 + [
        (100.0, 103.0, 100.0, 103.0),
        (103.0, 105.5, 103.0, close16),
        (close16, 106.5, 104.5, 106.0),
        (106.0, 106.5, 105.5, 106.0),
    ]
    series = make_series(frame_from_rows(TIMES[: len(rows)], rows))
    atr = calculate_atr(series, 14).values
    assert atr.iloc[14] == 2.0 and atr.iloc[16] != 2.0
    result = run(series, *provision(series, warmup=19))
    low = result.structural.pivots[0]
    assert (low.kind, low.price, low.pivot_bar_index) == (PivotKind.LOW, 99.0, 14)
    assert low.confirmation_bar_index == confirm_bar and low.threshold == 105.0


# -- SWING-003: STRUCTURAL is not a filtered MINOR ---------------------------------------


def test_swing_003_structural_pivot_that_minor_never_has() -> None:
    # ATR 2 throughout. MINOR (k 1.5): HIGH 10 confirmed at b1; LOW 5 confirmed at b3,
    # whose own High 15 is NOT a MINOR candidate (the opposite candidate starts on the
    # next bar, SWING-018). STRUCTURAL (k 3): run_high moves to 15 at b3 and HIGH 15 is
    # confirmed at b4 (Close 7.5 <= 15 - 6). The structural pivot is absent from MINOR.
    t0 = pd.Timestamp("2026-01-12 01:00", tz="UTC")

    def bar(i: int, h: float, lo: float, c: float) -> Bar:
        t = t0 + pd.Timedelta(hours=i)
        return Bar(i, t, t + pd.Timedelta(hours=1), h, lo, c, 2.0)

    bars = [
        bar(0, 10, 8, 9),
        bar(1, 9.5, 6, 6.5),
        bar(2, 7, 5, 5.5),
        bar(3, 15, 6, 8.5),
        bar(4, 9, 7, 7.5),
    ]

    def confirmed(k: float) -> list[tuple]:
        state, out = LevelState(), []
        for b in bars:
            res = step(state, b, k)
            state = res.state
            if res.confirmation:
                out.append(
                    (
                        res.confirmation.kind,
                        res.confirmation.extreme.price,
                        res.confirmation.extreme.bar_index,
                        b.index,
                    )
                )
        return out

    minor, structural = confirmed(1.5), confirmed(3.0)
    assert minor == [(PivotKind.HIGH, 10.0, 0, 1), (PivotKind.LOW, 5.0, 2, 3)]
    assert structural == [(PivotKind.HIGH, 15.0, 3, 4)]
    assert all(s[:3] not in [m[:3] for m in minor] for s in structural)


def test_insufficient_bars_keep_bootstrap_and_publish_no_pivot() -> None:
    series = make_series(frame_from_rows(TIMES[:16], [FLAT] * 16))
    settings, manifest = provision(series, warmup=16)
    result = run(make_series(series.frame.iloc[:14]), settings, manifest)
    assert result.status is SwingStatus.WARMING_UP  # 14 bars: ATR not yet defined
    assert result.minor.state.phase is Phase.BOOTSTRAP and not result.minor.state.started
    assert result.minor.pivots == () and result.minor.pending() == ()
    full = run(series, settings, manifest)  # bars 14, 15 start the bootstrap
    pending = full.structural.pending()
    assert [c.kind for c in pending] == [PivotKind.HIGH, PivotKind.LOW]
    assert all(c.status is PivotStatus.PENDING and c.bootstrap for c in pending)
    assert full.structural.pivots == ()


# -- Q-097 regression: the holed H4 series really gives a different ATR ------------------


def test_q097_holed_h4_changes_atr_and_live_publishes_nothing_from_it() -> None:
    holed, hole = h4_with_hole()
    complete = h4_complete()
    last = holed.frame.index[-1]
    atr_holed = calculate_atr(holed, 14).value_at(last)
    atr_complete = calculate_atr(complete, 14).value_at(last)
    after_hole = hole + pd.Timedelta(hours=4)
    assert calculate_atr(holed, 14).value_at(after_hole) != calculate_atr(complete, 14).value_at(
        after_hole
    )  # the gap distorts the TR window (like 35.75 vs 29.52)
    assert atr_holed is not None and atr_complete is not None
    settings, manifest = provision(holed, warmup=20)
    eng = SwingEngine(
        manifest=manifest,
        settings=settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.LIVE,
    )
    result = eng.update(holed)
    assert result.status is SwingStatus.BLOCKED and eng.snapshot is None
    assert result.minor.pivots == () and result.structural.pivots == ()
    assert result.minor.pending() == () and not result.live_alerts_allowed


# -- consumer safety ---------------------------------------------------------------------


def test_consumer_cannot_build_a_pending_pivot_or_a_same_bar_confirmation() -> None:
    p = pivot(100.0, 2.0, 0)
    import dataclasses

    with pytest.raises(ValueError, match="confirmed pivots only"):
        dataclasses.replace(p, status=PivotStatus.PENDING)
    with pytest.raises(ValueError, match="never confirmed on its own bar"):
        dataclasses.replace(p, confirmation_bar_index=p.pivot_bar_index)
    with pytest.raises(ValueError, match="must not precede"):
        dataclasses.replace(p, confirmed_time=p.pivot_time - pd.Timedelta(hours=1))


def test_non_utc_index_is_refused_before_swing() -> None:
    frame = frame_from_rows(TIMES[:30], [FLAT] * 30)
    athens = frame.set_axis(frame.index.tz_convert("Europe/Athens"))
    quality = validate_candles(
        athens,
        symbol="XAUUSD",
        timeframe="H1",
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3.0,
    )
    assert quality.status is DataStatus.INVALID and quality.has("non_utc_timezone")
    ok = make_series(frame)
    with pytest.raises(ValueError, match="UTC"):
        CandleSeries("XAUUSD", Timeframe.H1, athens, ok.as_of, ok.quality)


def test_structural_api_for_context_04_orders_by_confirmation() -> None:
    from test_swing_replay import BATCH

    pivots = BATCH.structural.confirmed()
    assert [p.confirmed_time for p in pivots] == sorted(p.confirmed_time for p in pivots)
    assert all(
        p.level is SwingLevel.STRUCTURAL and p.status is PivotStatus.CONFIRMED for p in pivots
    )
    assert BATCH.confirmed_pivots(SwingLevel.STRUCTURAL) == pivots
