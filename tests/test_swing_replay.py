"""No look-ahead, no repaint, replay, snapshots (SWG-01...04, SWING-008, 012, 014, 015, 018).

Prices come from the closed-form ``formula_rows`` (deterministic, not market-like); the
assertions are properties that must hold for any data: batch = bar-by-bar replay =
chunked replay with restarts, truncation at T keeps every pivot confirmed by T, pivots
never change once published.
"""

from __future__ import annotations

import pandas as pd
import pytest

from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.timeframes import truncate_series
from gold_forecast.strategy.swing import (
    InputMode,
    PivotKind,
    SnapshotError,
    SwingEngine,
    SwingLevel,
    SwingSnapshot,
    SwingStatus,
    load_snapshot,
    save_snapshot,
)
from swing_fixtures import (
    GAP_POLICY,
    formula_rows,
    frame_from_rows,
    h1_weeks,
    make_series,
    make_spec,
    provision,
    run,
)

TIMES = h1_weeks(3)  # 330 bars, with daily breaks and two weekends
FULL = make_series(frame_from_rows(TIMES, formula_rows(len(TIMES))))
SETTINGS, MANIFEST = provision(FULL, warmup=250)
BATCH = run(FULL, SETTINGS, MANIFEST)


def engine(snapshot: SwingSnapshot | None = None, **kwargs) -> SwingEngine:  # noqa: ANN003
    return SwingEngine(
        manifest=MANIFEST,
        settings=SETTINGS,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        snapshot=snapshot,
        **{"mode": InputMode.HISTORICAL, **kwargs},
    )


def at(t: pd.Timestamp):  # noqa: ANN201
    """Series as observed at the close of the bar opening at ``t`` (closed bars only)."""
    return truncate_series(FULL, t + pd.Timedelta(hours=1))


def test_fixture_produces_pivots_on_both_levels() -> None:
    assert BATCH.status is SwingStatus.READY
    assert len(BATCH.minor.pivots) >= 10 and len(BATCH.structural.pivots) >= 4


def test_swing_014_018_batch_equals_bar_by_bar_replay_without_repaint() -> None:
    eng = engine()
    published: dict[SwingLevel, list] = {lvl: [] for lvl in SwingLevel}
    for t in TIMES:
        result = eng.update(at(t))
        assert result.status is not SwingStatus.BLOCKED, result.reasons
        evaluation = t + pd.Timedelta(hours=1)
        for lvl in SwingLevel:
            pivots = list(result.level(lvl).pivots)
            assert all(p.confirmed_time <= evaluation for p in pivots)  # no look-ahead
            assert pivots[: len(published[lvl])] == published[lvl]  # SWING-008: no repaint
            published[lvl] = pivots
    assert tuple(published[SwingLevel.MINOR]) == BATCH.minor.pivots
    assert tuple(published[SwingLevel.STRUCTURAL]) == BATCH.structural.pivots
    assert eng.snapshot == BATCH.snapshot  # same state, chain and event log


def test_eng_31_cut_at_t_keeps_exactly_the_pivots_confirmed_by_t() -> None:
    for cut in (TIMES[60], TIMES[200], TIMES[249], TIMES[250], TIMES[311]):
        truncated = run(at(cut), SETTINGS, MANIFEST)
        evaluation = cut + pd.Timedelta(hours=1)
        for lvl in SwingLevel:
            assert truncated.confirmed_pivots(lvl) == BATCH.confirmed_pivots(lvl, evaluation)


def test_swing_015_chunked_replay_with_json_restarts_equals_batch(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "swing_snapshot.json"
    snapshot = None
    for end in (40, 41, 120, 249, 250, 251, 300, 330, 330):  # includes a repeated update
        eng = engine(snapshot=load_snapshot(path) if snapshot else None)
        result = eng.update(at(TIMES[end - 1]))
        assert result.bars_processed == end
        save_snapshot(eng.snapshot, path)
        snapshot = eng.snapshot
    assert load_snapshot(path) == BATCH.snapshot
    assert result.minor.pivots == BATCH.minor.pivots
    assert result.structural.pivots == BATCH.structural.pivots


def test_update_is_idempotent_and_never_duplicates_pivots() -> None:
    eng = engine()
    first = eng.update(FULL)
    again = eng.update(FULL)
    assert again == first
    ids = [p.swing_id for p in again.minor.pivots + again.structural.pivots]
    assert len(ids) == len(set(ids))
    # Re-running a fresh engine on the same data gives the same ids (deterministic).
    assert [p.swing_id for p in run(FULL, SETTINGS, MANIFEST).minor.pivots] == [
        p.swing_id for p in first.minor.pivots
    ]


def test_snapshot_json_round_trip_is_exact() -> None:
    snap = BATCH.snapshot
    assert SwingSnapshot.from_dict(snap.to_dict()) == snap
    restored = SwingSnapshot.from_dict(snap.to_dict())
    assert restored.level(SwingLevel.MINOR).pivots[0].atr_at_pivot == (
        snap.level(SwingLevel.MINOR).pivots[0].atr_at_pivot
    )
    assert restored.last_bar_time.tzinfo is not None and str(restored.last_bar_time.tz) == "UTC"


def test_resume_refuses_changed_history_and_does_not_advance() -> None:
    half = engine()
    half.update(at(TIMES[299]))
    saved = half.snapshot

    def with_changed_high(*positions: int):  # noqa: ANN202
        frame = FULL.frame.copy()
        for pos in positions:
            frame.iloc[pos, frame.columns.get_loc("high")] += 0.5
        return make_series(frame)

    result = half.update(with_changed_high(270))  # processed bar after the warm-up block
    assert result.status is SwingStatus.BLOCKED
    assert result.reasons == ("history_changed_since_snapshot",)
    assert result.minor.pivots == () and half.snapshot == saved  # fail closed, state kept
    # A changed warm-up bar is caught by the manifest snapshot first (DOW-20).
    assert half.update(with_changed_high(150)).reasons == ("manifest_snapshot_mismatch",)
    # A change only in bars not processed yet is fine: they are simply new data.
    assert half.update(with_changed_high(320)).status is SwingStatus.READY


def test_resume_refuses_data_shorter_than_snapshot_and_other_identity() -> None:
    eng = engine()
    eng.update(at(TIMES[299]))
    result = eng.update(at(TIMES[200]))
    assert result.reasons == ("snapshot_ahead_of_data",)
    # A tick size changed since provisioning is caught by the manifest (R3, Prompt #06).
    other_spec = engine(snapshot=eng.snapshot)
    other_spec.spec = make_spec(tick_size=0.05)
    assert other_spec.update(FULL).reasons == ("manifest_symbol_spec_mismatch",)
    # A snapshot of another run (different anchor) is refused.
    _settings, other_manifest = provision(FULL, warmup=250, anchor=TIMES[5])
    foreign = SwingEngine(
        manifest=other_manifest,
        settings=SETTINGS,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
    )
    foreign.update(FULL)
    assert engine(snapshot=foreign.snapshot).update(FULL).reasons == ("snapshot_identity_mismatch",)


def test_save_snapshot_refuses_other_run_or_going_back(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "snap.json"
    early = engine()
    early.update(at(TIMES[100]))
    late = engine()
    late.update(FULL)
    save_snapshot(late.snapshot, path)
    with pytest.raises(SnapshotError, match="further ahead"):
        save_snapshot(early.snapshot, path)
    _settings, other_manifest = provision(FULL, warmup=250, anchor=TIMES[5])
    other = SwingEngine(
        manifest=other_manifest,
        settings=SETTINGS,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
    )
    other.update(FULL)
    with pytest.raises(SnapshotError, match="different run"):
        save_snapshot(other.snapshot, path)
    assert load_snapshot(path) == late.snapshot


# -- ZigZag invariants on every pivot (SWING-004...008, 012, 018) -----------------------


@pytest.mark.parametrize("level", list(SwingLevel))
def test_zigzag_invariants_hold_for_every_pivot(level: SwingLevel) -> None:
    frame = FULL.frame
    highs, lows, closes = (
        frame["high"].to_numpy(),
        frame["low"].to_numpy(),
        frame["close"].to_numpy(),
    )
    atr = calculate_atr(FULL, 14).values
    pivots = BATCH.level(level).pivots
    k = SETTINGS.k(level)
    for prev, cur in zip(pivots, pivots[1:], strict=False):
        assert cur.kind is prev.kind.opposite  # SWING-006
        assert cur.pivot_bar_index > prev.confirmation_bar_index  # opposite starts next bar
        assert cur.confirmation_bar_index >= prev.confirmation_bar_index + 2  # 1 per bar
    # Non-vacuous SWING-007 check: the ATR at the confirmation bar differs from the frozen
    # pivot ATR for most pivots, yet every threshold uses the pivot ATR.
    assert (
        sum(atr.iloc[p.confirmation_bar_index] != p.atr_at_pivot for p in pivots)
        >= len(pivots) // 2
    )
    for i, p in enumerate(pivots):
        assert p.sequence == i
        assert p.confirmed_time >= p.pivot_time  # SWING-012
        assert p.confirmation_bar_index > p.pivot_bar_index  # never on the extreme bar
        bar_price = (
            highs[p.pivot_bar_index] if p.kind is PivotKind.HIGH else lows[p.pivot_bar_index]
        )
        assert p.price == bar_price  # real High / Low (SWING-004)
        assert p.atr_at_pivot == atr.iloc[p.pivot_bar_index]  # frozen at the pivot bar
        assert p.threshold == (
            p.price - k * p.atr_at_pivot
            if p.kind is PivotKind.HIGH
            else p.price + k * p.atr_at_pivot
        )
        c = closes[p.confirmation_bar_index]
        assert (c <= p.threshold) if p.kind is PivotKind.HIGH else (c >= p.threshold)
        if p.bootstrap:
            continue
        # The pivot is the first occurrence of the extreme between the previous
        # confirmation (exclusive) and its own confirmation bar (inclusive)...
        lo = pivots[i - 1].confirmation_bar_index + 1
        window = (highs if p.kind is PivotKind.HIGH else lows)[lo : p.confirmation_bar_index + 1]
        best = window.max() if p.kind is PivotKind.HIGH else window.min()
        assert p.price == best and p.pivot_bar_index == lo + int(list(window).index(best))
        # ...and it was confirmed on the first eligible bar (no earlier Close reached it).
        between = closes[p.pivot_bar_index + 1 : p.confirmation_bar_index]
        if p.kind is PivotKind.HIGH:
            assert (between > p.threshold).all()
        else:
            assert (between < p.threshold).all()
