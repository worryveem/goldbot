"""Offline end-to-end pipeline and data-quality gates around the Dow Engine (Prompt #08 §8, §11).

Historical candles -> ``ReplayMarketDataSource`` -> ``MarketDataService`` (validation) ->
Swing Engine -> Dow Engine -> state timeline, for H1 and H4 separately. Candles are the
closed-form ``formula_rows`` series (deterministic, not market-like); H4 is its own broker
series, never aggregated from H1. The timeline checks tie every logged transition back to
the candle close and the swing confirmations it rests on. Data that fails validation never
becomes a ``CandleSeries``, so no Dow state can be produced from it (fail closed).
"""

from __future__ import annotations

from collections import Counter

import pandas as pd
import pytest

from gold_forecast.market_data.adapters import ReplayMarketDataSource
from gold_forecast.market_data.service import MarketDataQualityError, MarketDataService
from gold_forecast.strategy.dow import (
    DowEngine,
    DowStatus,
    StructureEventKind,
    TrendState,
    analyze_dow,
)
from gold_forecast.strategy.swing import InputMode, SwingEngine, SwingStatus
from md_fixtures import make_settings
from swing_fixtures import (
    GAP_POLICY,
    formula_rows,
    frame_from_rows,
    h1_weeks,
    h4_weeks,
    make_series,
    make_spec,
    provision,
    run,
)
from test_swing_data_quality import h4_with_hole

K = StructureEventKind
H1_FRAME = frame_from_rows(h1_weeks(6), formula_rows(660))
H4_FRAME = frame_from_rows(h4_weeks(20), formula_rows(600, amplitude=25.0, base=1990.0))
END = H4_FRAME.index[-1] + pd.Timedelta(hours=4)  # both frames are fully closed by then


def service(now: pd.Timestamp, frames=None) -> MarketDataService:  # noqa: ANN001
    source = ReplayMarketDataSource(
        "XAUUSD", frames or {"H1": H1_FRAME, "H4": H4_FRAME}, now=now, specification=make_spec()
    )
    svc = MarketDataService(source, make_settings(), now=lambda: now, sleep=lambda s: None)
    svc.connect()
    return svc


def pipeline(tf: str, warmup: int):  # noqa: ANN201
    frame = H1_FRAME if tf == "H1" else H4_FRAME
    series = service(END).get_historical_candles(tf, frame.index[0], now=END)
    settings, manifest = provision(series, warmup=warmup)
    swing = run(series, settings, manifest)
    return (
        series,
        settings,
        manifest,
        swing,
        analyze_dow(series, swing, settings=_settings(), swing_settings=settings),
    )


def _settings():  # noqa: ANN202
    from dow_fixtures import UPDATED

    return UPDATED


def summary(result, series) -> dict:  # noqa: ANN001
    """Counts computed from the run (Prompt #08 §11)."""
    bars_per_state = Counter(
        result.structure_at(t).trend_state
        for t in pd.DatetimeIndex(series.frame.index) + series.timeframe.duration
    )
    return {
        "structural_swings": len(result.labeled_swings),
        "labels": Counter(s.label.value for s in result.labeled_swings),
        "protected_changes": sum(
            e.kind in (K.PROTECTED_HL_SET, K.PROTECTED_LH_SET) for e in result.events
        ),
        "entries": Counter(e.state_after for e in result.state_history()),
        "bars_per_state": bars_per_state,
        "transitions": [
            (e.state_before, e.state_after, e.bar_index) for e in result.state_history()
        ],
    }


@pytest.mark.parametrize(("tf", "warmup"), [("H1", 100), ("H4", 60)])
def test_end_to_end_offline_timeline_is_consistent_with_closes_and_confirmations(
    tf, warmup
) -> None:  # noqa: ANN001
    series, _, _, swing, result = pipeline(tf, warmup)
    assert series.timeframe.value == tf and swing.status is SwingStatus.READY
    assert result.status is DowStatus.READY
    s = summary(result, series)
    assert s["structural_swings"] == len(swing.structural.pivots) > 10
    assert sum(s["bars_per_state"].values()) == len(series.frame)
    assert {TrendState.UP, TrendState.TRANSITION} <= set(s["entries"])
    # The transitions form a chain starting at UNDETERMINED, never UP <-> DOWN directly.
    state = TrendState.UNDETERMINED
    for before, after, _ in s["transitions"]:
        assert before is state and {before, after} != {TrendState.UP, TrendState.DOWN}
        state = after
    closes = series.frame["close"].to_numpy()
    labeled_at = {sw.swing_id: sw.labeled_at for sw in result.labeled_swings}
    for event in result.state_history():
        assert event.event_time == series.frame.index[event.bar_index] + series.timeframe.duration
        if event.kind in (K.PROTECTED_HL_VIOLATED, K.PROTECTED_LH_BROKEN):
            assert event.trigger_close == closes[event.bar_index]
            beyond = event.trigger_close - event.reference_price
            assert beyond < 0 if event.kind is K.PROTECTED_HL_VIOLATED else beyond > 0
        else:  # trend confirmation: both evidence pivots known by then, the last one now
            times = [labeled_at[i] for i in event.evidence_swing_ids]
            assert max(times) == event.event_time and min(times) < event.event_time


@pytest.mark.parametrize(("tf", "warmup", "every"), [("H1", 100, 1), ("H4", 60, 1)])
def test_replay_source_bar_by_bar_equals_batch(tf, warmup, every) -> None:  # noqa: ANN001
    series, settings, manifest, _, batch = pipeline(tf, warmup)
    frame = series.frame
    swing = SwingEngine(
        manifest=manifest,
        settings=settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
    )
    dow = DowEngine(settings=_settings(), swing_settings=settings)
    svc = service(END)
    start = len(frame) - 150  # the replay clock walks over the last 150 bar closes
    for i in range(start, len(frame), every):
        now = frame.index[i] + series.timeframe.duration
        svc.source.set_now(now)
        visible = svc.get_historical_candles(tf, frame.index[0], now=now)
        assert visible.frame.index[-1] == frame.index[i]  # never a bar not closed at now
        result = dow.update(visible, swing.update(visible))
        assert result.structure == batch.structure_at(now)
    assert result.events == batch.events and result.snapshot == batch.snapshot


# -- data-quality gates (§8) ----------------------------------------------------------------


def test_live_swing_with_unverified_gap_blocks_dow_history_accepts_it() -> None:
    series, _ = h4_with_hole()
    settings, manifest = provision(series, warmup=20)
    live = run(series, settings, manifest, mode=InputMode.LIVE)
    hist = run(series, settings, manifest, mode=InputMode.HISTORICAL)
    blocked = analyze_dow(series, live, settings=_settings(), swing_settings=settings)
    assert blocked.is_blocked and blocked.trend_state is TrendState.UNDETERMINED
    assert "swing:unverified_unclassified_gap" in blocked.reasons
    ok = analyze_dow(series, hist, settings=_settings(), swing_settings=settings)
    assert not ok.is_blocked and ok.bars_processed == len(series.frame)  # no synthetic bar


def test_inconsistent_manifest_blocks() -> None:
    h1 = make_series(H1_FRAME.iloc[:300], "H1")
    h4 = make_series(H4_FRAME.iloc[:300], "H4")
    settings, h1_manifest = provision(h1, warmup=100)
    swing = run(h4, settings, h1_manifest)  # H1 manifest used for H4 data
    result = analyze_dow(h4, swing, settings=_settings(), swing_settings=settings)
    assert result.is_blocked and "swing:manifest_timeframe_mismatch" in result.reasons


def test_paused_atr_is_reported_as_data_status_not_as_a_trend_change() -> None:
    # 20 flat bars (O=H=L=C) at the end make the ATR 0: the Swing Engine pauses (SWING-020).
    flat_value = float(H1_FRAME["close"].iloc[299])
    frame = H1_FRAME.iloc[:320].copy()
    for col in ("open", "high", "low", "close"):
        frame.iloc[300:, frame.columns.get_loc(col)] = flat_value
    series = make_series(frame, "H1")
    settings, manifest = provision(series, warmup=100)
    swing = run(series, settings, manifest)
    assert swing.status is SwingStatus.PAUSED
    result = analyze_dow(series, swing, settings=_settings(), swing_settings=settings)
    assert result.status is DowStatus.PAUSED and not result.direction_available
    before = result.structure_at(frame.index[299] + pd.Timedelta(hours=1))
    assert before.status is DowStatus.READY
    assert result.structure_at(frame.index[318] + pd.Timedelta(hours=1)).status is DowStatus.PAUSED


def test_invalid_missing_or_stale_data_never_becomes_a_series() -> None:
    bad = H1_FRAME.iloc[:50].copy()
    bad.iloc[10, bad.columns.get_loc("high")] = bad["low"].iloc[10] - 1.0  # high < low
    with pytest.raises(ValueError):
        make_series(bad, "H1")
    no_h4 = service(END, frames={"H1": H1_FRAME})
    with pytest.raises(MarketDataQualityError):
        no_h4.get_historical_candles("H4", H4_FRAME.index[0], now=END)
    # Data that stopped mid-session: last bar Thursday (server 14:00), now 6 hours later while
    # the market is open -> stale, refused (SWING-023 live freshness).
    partial = H1_FRAME.iloc[:300]
    stale_now = partial.index[-1] + pd.Timedelta(hours=6)
    with pytest.raises(MarketDataQualityError):
        service(stale_now, frames={"H1": partial}).get_latest_closed_candles(
            "H1", 50, now=stale_now
        )
