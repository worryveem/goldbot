"""Swing Engine on CandleSeries: hand case with real ATR, levels, warm-up, manifest checks.

Hand case (H1, Monday 2026-01-12, server 01..21 = 21 contiguous bars, no gap). ATR is the
SWING-016 SMA of 14 TR computed by ``market_data.atr`` and checked here by hand:

    i      O      H      L      C     TR   ATR(14) (from bar 14)
    0-14  100    101     99    100     2   ATR14 = 2.0  (TR undefined on bar 0)
    15    100    103    100    103     3   29/14
    16    103    106    103    106     3   30/14
    17    106    109    106    109     3   31/14
    18    109    110    104    104.5   6   35/14 = 2.5
    19    104.5  105    101    101.5   4   37/14
    20    101.5  102    100    100.5   2   37/14

MINOR (k=1.5): bootstrap opens at bar 14 (run_high 101, run_low 99, ATR 2). Bar 15 moves
run_high to 103 and closes 103 >= 99 + 3 without a new low -> LOW 99 (bar 14) confirmed
at bar 15. HIGH candidate opens at bar 16 (106), moves at 17 (109) and 18 (110, ATR 2.5;
Close 104.5 <= 110 - 3.75 but the bar moved the extreme -> deferred). Bar 19 closes
101.5 <= 106.25 -> HIGH 110 confirmed. LOW candidate opens at bar 20 (100).
STRUCTURAL (k=3.0): bar 15 Close 103 < 99 + 6; bar 16 Close 106 >= 105 -> LOW 99
confirmed at bar 16. HIGH candidate 109 (bar 17), 110 (bar 18, threshold 102.5); bar 19
closes 101.5 <= 102.5 -> HIGH 110 confirmed. LOW candidate opens at bar 20.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.manifest import ManifestExistsError, load_manifest
from gold_forecast.strategy.swing import (
    InputMode,
    PivotKind,
    PivotStatus,
    SwingEngine,
    SwingLevel,
    SwingProvisioningError,
    SwingSettings,
    SwingStatus,
    provision_swing_manifest,
)
from gold_forecast.strategy.swing.zigzag import DEFER_EXTREME_UPDATED
from swing_fixtures import (
    CREATED,
    GAP_POLICY,
    formula_rows,
    frame_from_rows,
    h1_weeks,
    make_series,
    make_spec,
    provision,
    run,
)

FLAT = (100.0, 101.0, 99.0, 100.0)
HAND_ROWS = [FLAT] * 15 + [
    (100.0, 103.0, 100.0, 103.0),
    (103.0, 106.0, 103.0, 106.0),
    (106.0, 109.0, 106.0, 109.0),
    (109.0, 110.0, 104.0, 104.5),
    (104.5, 105.0, 101.0, 101.5),
    (101.5, 102.0, 100.0, 100.5),
]
TIMES = h1_weeks(1)


def hand_series():  # noqa: ANN201
    return make_series(frame_from_rows(TIMES[: len(HAND_ROWS)], HAND_ROWS))


def summary(pivots) -> list[tuple]:  # noqa: ANN001
    return [(p.kind, p.price, p.pivot_bar_index, p.confirmation_bar_index) for p in pivots]


def test_hand_case_atr_matches_swing_016_by_hand() -> None:
    atr = calculate_atr(hand_series(), 14).values.to_numpy()
    assert pd.isna(atr[:14]).all()  # no ATR invented during the ATR warm-up
    assert atr[14] == 2.0 and atr[18] == 2.5
    assert atr[15] == pytest.approx(29 / 14) and atr[19] == pytest.approx(37 / 14)


def test_swing_003_005_018_021_hand_case_both_levels() -> None:
    series = hand_series()
    settings, manifest = provision(series, warmup=20)
    result = run(series, settings, manifest)
    assert result.status is SwingStatus.READY and result.reasons == ()
    assert summary(result.minor.pivots) == [
        (PivotKind.LOW, 99.0, 14, 15),
        (PivotKind.HIGH, 110.0, 18, 19),
    ]
    assert summary(result.structural.pivots) == [
        (PivotKind.LOW, 99.0, 14, 16),
        (PivotKind.HIGH, 110.0, 18, 19),
    ]
    low, high = result.minor.pivots
    assert low.bootstrap and not high.bootstrap
    assert (low.atr_at_pivot, high.atr_at_pivot) == (2.0, 2.5)  # frozen at the pivot bar
    assert high.threshold == 110.0 - 1.5 * 2.5 and high.confirmation_close == 101.5
    # SWING-012: pivot_time = open of the extreme bar; confirmed_time = close of the
    # confirmation bar (one hour after its open), never earlier.
    assert high.pivot_time == TIMES[18] and high.confirmation_bar_time == TIMES[19]
    assert high.confirmed_time == TIMES[19] + pd.Timedelta(hours=1)
    assert all(p.status is PivotStatus.CONFIRMED for p in result.minor.pivots)
    assert [e.reason for e in result.minor.events] == [DEFER_EXTREME_UPDATED]
    assert result.minor.events[0].bar_index == 18
    # Pending candidates are separate objects, never confirmed swings (SWG-03).
    (pending,) = result.minor.pending()
    assert pending.status is PivotStatus.PENDING and pending.kind is PivotKind.LOW
    assert (pending.price, pending.bar_index) == (100.0, 20)
    assert not hasattr(pending, "confirmed_time")


def test_swing_004_pivot_price_is_the_real_wick_not_the_close() -> None:
    result = run(hand_series(), *provision(hand_series(), warmup=20))
    high = result.structural.pivots[1]
    assert high.price == 110.0 and high.price != 104.5  # High of bar 18, not its Close


def test_swing_012_pivots_available_only_from_confirmed_time() -> None:
    result = run(hand_series(), *provision(hand_series(), warmup=20))
    high = result.minor.pivots[1]
    assert result.confirmed_pivots(SwingLevel.MINOR, high.pivot_time + pd.Timedelta(hours=1)) == (
        result.minor.pivots[0],
    )
    assert not high.is_available_at(high.confirmed_time - pd.Timedelta(seconds=1))
    assert high.is_available_at(high.confirmed_time)


def test_swing_022_warmup_pivots_kept_but_not_signal_eligible() -> None:
    series = hand_series()  # 21 bars
    settings, manifest = provision(series, warmup=21)
    result = run(series, settings, manifest)
    assert result.status is SwingStatus.READY and result.signal_eligible
    assert all(p.in_warmup for p in result.minor.pivots)  # confirmed at bars 15, 19 < 21
    # The same bars with a longer warm-up: pivots are identical, status is WARMING_UP.
    rows = HAND_ROWS + [(100.5, 101.0, 100.0, 100.5)] * 9
    long_series = make_series(frame_from_rows(TIMES[: len(rows)], rows))
    settings30, manifest30 = provision(long_series, warmup=30)
    short = make_series(long_series.frame.iloc[:21])
    early = run(short, settings30, manifest30)
    assert early.status is SwingStatus.WARMING_UP and not early.signal_eligible
    assert "manifest_snapshot_pending" in early.notes
    assert summary(early.minor.pivots) == summary(result.minor.pivots)
    full = run(long_series, settings30, manifest30)
    assert full.status is SwingStatus.READY and full.bars_processed == 30


def test_swing_015_default_warmup_is_250_and_counts_real_bars_after_anchor() -> None:
    assert SwingSettings().warmup_bars == 250
    times = h1_weeks(3)  # 330 real bars over three weeks (weekends/breaks not counted)
    series = make_series(frame_from_rows(times, formula_rows(len(times))))
    settings, manifest = provision(series, warmup=250)
    assert manifest.warmup_bars == 250
    at_249 = run(make_series(series.frame.iloc[:249]), settings, manifest)
    at_250 = run(make_series(series.frame.iloc[:250]), settings, manifest)
    assert at_249.status is SwingStatus.WARMING_UP and at_250.status is SwingStatus.READY
    result = run(series, settings, manifest)
    assert {p.in_warmup for p in result.minor.pivots} == {True, False}
    assert all(p.in_warmup == (p.confirmation_bar_index < 250) for p in result.minor.pivots)


def test_swing_015_atr_not_usable_in_the_first_14_bars_means_no_pivot_there() -> None:
    times = h1_weeks(1)
    series = make_series(frame_from_rows(times[:60], formula_rows(60, amplitude=40.0)))
    result = run(series, *provision(series, warmup=20))
    for level in (result.minor, result.structural):
        assert level.pivots, "fixture must produce pivots"
        assert min(p.pivot_bar_index for p in level.pivots) >= 14


def test_swing_016_atr_at_pivot_is_market_data_atr_of_the_pivot_bar() -> None:
    times = h1_weeks(2)
    series = make_series(frame_from_rows(times, formula_rows(len(times))))
    result = run(series, *provision(series, warmup=50))
    atr = calculate_atr(series, 14)
    for p in result.minor.pivots + result.structural.pivots:
        assert p.atr_at_pivot == atr.value_at(p.pivot_time)
        assert p.atr_source.endswith("(sma_true_range/14)")
        assert p.atr_parity_status == "UNVERIFIED"
    assert not result.live_alerts_allowed  # SWING-017: parity not verified


def test_swing_020_zero_atr_pauses_both_levels() -> None:
    # 20 hand bars, then 15 bars with O=H=L=C=100.5: TR = 0 for 14 bars -> ATR 0.
    rows = HAND_ROWS[:20] + [(101.5, 101.5, 100.5, 100.5)] + [(100.5,) * 4] * 15
    series = make_series(frame_from_rows(TIMES[: len(rows)], rows))
    settings, manifest = provision(series, warmup=20)
    result = run(series, settings, manifest)
    assert result.status is SwingStatus.PAUSED and not result.signal_eligible
    for level in (result.minor, result.structural):
        assert level.state.paused
        assert level.events[-1].reason == "atr_not_usable"


def test_bars_before_the_anchor_are_ignored() -> None:
    series = hand_series()
    times = h1_weeks(1)
    extra_rows = [(120.0, 125.0, 80.0, 90.0)] * 5 + HAND_ROWS  # wild bars before anchor
    extended = make_series(frame_from_rows(times[: len(extra_rows)], extra_rows))
    anchor = extended.frame.index[5]
    settings, manifest = provision(extended, warmup=20, anchor=anchor)
    shifted = run(extended, settings, manifest)
    base = run(series, *provision(series, warmup=20))
    assert summary(shifted.minor.pivots) == summary(base.minor.pivots)  # indices from anchor
    assert [p.price for p in shifted.structural.pivots] == [99.0, 110.0]


# -- manifest / input checks (DOW-20, SWING-015) ----------------------------------------


def blocked_reasons(series, settings, manifest, spec=None):  # noqa: ANN001, ANN201
    result = run(series, settings, manifest, spec=spec)
    assert result.status is SwingStatus.BLOCKED and result.is_blocked
    assert result.minor.pivots == () and result.structural.pivots == ()  # nothing published
    assert not result.signal_eligible
    return result.reasons


def test_dow_20_missing_manifest_blocks() -> None:
    series = hand_series()
    assert blocked_reasons(series, SwingSettings(warmup_bars=20), None) == ("manifest_missing",)


def test_manifest_symbol_timeframe_broker_and_spec_mismatches_block() -> None:
    series = hand_series()
    settings, manifest = provision(series, warmup=20)
    assert "manifest_symbol_mismatch" in blocked_reasons(
        series, settings, dataclasses.replace(manifest, symbol="XAGUSD")
    )
    assert "manifest_timeframe_mismatch" in blocked_reasons(
        series, settings, dataclasses.replace(manifest, timeframe="H4")
    )
    assert "broker_server_mismatch" in blocked_reasons(
        series, settings, dataclasses.replace(manifest, broker_server="Other-Server")
    )
    assert "spec_symbol_mismatch" in blocked_reasons(
        series, settings, manifest, spec=make_spec(symbol="XAUUSDm")
    )


def test_warmup_policy_and_algorithm_mismatch_block() -> None:
    series = hand_series()
    settings, manifest = provision(series, warmup=20)
    assert "warmup_policy_mismatch" in blocked_reasons(
        series, SwingSettings(warmup_bars=21), manifest
    )
    versions = dict(manifest.algorithm_versions, swing="zigzag_atr/v0")
    assert "manifest_swing_mismatch" in blocked_reasons(
        series, settings, dataclasses.replace(manifest, algorithm_versions=versions)
    )
    assert "manifest_atr_mismatch" in blocked_reasons(
        series,
        settings,
        dataclasses.replace(
            manifest, algorithm_versions=dict(manifest.algorithm_versions, atr="wilder/14")
        ),
    )


def test_anchor_absent_from_data_blocks() -> None:
    series = hand_series()
    settings, manifest = provision(series, warmup=20)
    later = make_series(series.frame.iloc[3:])  # data starts after the anchor
    assert blocked_reasons(later, settings, manifest) == ("anchor_not_in_data",)


def test_changed_warmup_block_does_not_match_manifest_snapshot() -> None:
    series = hand_series()
    settings, manifest = provision(series, warmup=20)
    frame = series.frame.copy()
    frame.iloc[3, frame.columns.get_loc("close")] = 100.25  # a warm-up bar differs
    assert blocked_reasons(make_series(frame), settings, manifest) == (
        "manifest_snapshot_mismatch",
    )


def test_provisioning_needs_warmup_bars_and_a_real_bar_anchor(tmp_path) -> None:  # noqa: ANN001
    series = hand_series()  # 21 bars
    kwargs = dict(
        spec=make_spec(),
        broker_timezone="Europe/Athens",
        broker_time_offset_hours=0,
        created_at=CREATED,
    )
    with pytest.raises(SwingProvisioningError, match="SWING-015"):
        provision_swing_manifest(
            series, analysis_start_utc=TIMES[0], settings=SwingSettings(warmup_bars=22), **kwargs
        )
    with pytest.raises(SwingProvisioningError, match="not the open time"):
        provision_swing_manifest(
            series,
            analysis_start_utc=TIMES[0] + pd.Timedelta(minutes=30),
            settings=SwingSettings(warmup_bars=5),
            **kwargs,
        )
    path = tmp_path / "manifest.json"
    first = provision_swing_manifest(
        series,
        analysis_start_utc=TIMES[0],
        settings=SwingSettings(warmup_bars=20),
        path=path,
        **kwargs,
    )
    assert load_manifest(path) == first
    with pytest.raises(ManifestExistsError):  # the anchor is never replaced silently
        provision_swing_manifest(
            series,
            analysis_start_utc=TIMES[1],
            settings=SwingSettings(warmup_bars=20),
            path=path,
            **kwargs,
        )
    assert load_manifest(path) == first


def test_engine_reports_tick_size_from_spec_and_never_rounds_prices() -> None:
    series = hand_series()
    spec = make_spec(tick_size=0.25)
    settings, manifest = provision(series, warmup=20, spec=spec)
    engine = SwingEngine(
        manifest=manifest,
        settings=settings,
        spec=spec,
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
    )
    result = engine.update(series)
    assert result.tick_size == 0.25 and result.snapshot.tick_size == 0.25
    assert result.minor.pivots[1].price == 110.0
    assert result.minor.pivots[1].threshold == 110.0 - 1.5 * 2.5  # raw float, SWING-016
    assert result.minor.pivots[1].atr_at_pivot == 2.5
