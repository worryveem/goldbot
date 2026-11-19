"""Offline end-to-end pipeline around the Entry Engine (real Swing, Dow, Trendline engines).

Historical candles -> ``ReplayMarketDataSource`` -> ``MarketDataService`` (validation) ->
Swing -> Dow -> Trendline (H1) and Swing -> Dow (H4, the broker's own series, never built
from H1) -> Entry -> closed-bar touch replay. Candles are the closed-form ``formula_rows``
series (deterministic, not market-like) with amplitudes chosen so that the real engines
produce active lines and H4/H1 alignment (H1 amplitude 6, H4 amplitude 15).

Checked: determinism, prefix runs (data cut at ``T`` and re-served by the service) equal
``state_at(T)`` of the full run - no look-ahead, no repaint (ENG-31, SWING-014) - and
structural invariants of every candidate.
"""

from __future__ import annotations

import pandas as pd
import pytest

from dow_fixtures import UPDATED
from gold_forecast.strategy.dow import analyze_dow
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.entry import (
    CandidateStatus,
    EntryEngine,
    EntrySettings,
    EntrySnapshot,
    analyze_entries,
    replay_bar_touches,
)
from gold_forecast.strategy.trendline import TrendlineSettings, analyze_trendlines
from swing_fixtures import (
    formula_rows,
    frame_from_rows,
    h1_weeks,
    h4_weeks,
    make_spec,
    provision,
    run,
)
from test_dow_pipeline import service

H1_FRAME = frame_from_rows(h1_weeks(6), formula_rows(660, amplitude=6.0))
H4_FRAME = frame_from_rows(h4_weeks(6), formula_rows(180, amplitude=15.0))
END = max(H1_FRAME.index[-1] + pd.Timedelta(hours=1), H4_FRAME.index[-1] + pd.Timedelta(hours=4))
SPEC = make_spec()


def pipeline(now: pd.Timestamp):  # noqa: ANN201
    svc = service(now, {"H1": H1_FRAME, "H4": H4_FRAME})
    s1 = svc.get_historical_candles("H1", H1_FRAME.index[0], now=now)
    s4 = svc.get_historical_candles("H4", H4_FRAME.index[0], now=now)
    st1, m1 = provision(s1, warmup=50)
    w1 = run(s1, st1, m1)
    d1 = analyze_dow(s1, w1, settings=UPDATED, swing_settings=st1)
    st4, m4 = provision(s4, warmup=30)
    w4 = run(s4, st4, m4)
    d4 = analyze_dow(s4, w4, settings=UPDATED, swing_settings=st4)
    tl = analyze_trendlines(s1, w1, d1, settings=TrendlineSettings())
    res = analyze_entries(s1, w1, d1, tl, d4, SPEC, settings=EntrySettings())
    return s1, d1, tl, d4, res


@pytest.fixture(scope="module")
def full():
    return pipeline(END)


def test_pipeline_produces_candidates_from_all_three_sources(full):
    _, _, _, _, res = full
    assert not res.is_blocked and len(res.candidates) >= 3
    assert {c.source.value for c in res.candidates} == {
        "TRENDLINE_INTERACTION",
        "CORRECTION_ZONE",
        "HL_LH_RETEST",
    }


def test_pipeline_candidates_respect_the_locked_conditions(full):
    s1, d1, tl, d4, res = full
    for c in res.candidates:
        t = c.created_at
        rec = res.bar_records[c.created_bar_index]
        assert rec.eligible and rec.status.value == "READY"
        assert c.created_bar_index + 1 >= 50  # SWING-022: never during the H1 warm-up
        assert d1.structure_at(t).trend_state is c.side.trend  # ENTRY-006 (H1)
        assert d4.structure_at(t).trend_state is c.side.trend  # ENTRY-006 (H4, closed bars)
        assert c.h4_as_of <= t and c.leg.available_at <= t  # no future information
        assert tl.state_at(t).active(c.side.direction).trendline_id == c.filter_line_id
        assert c.zone_low <= c.zone_high and c.half_width > 0
        if c.status is not CandidateStatus.ACTIVE:
            assert c.ended_bar_index - c.created_bar_index <= 12  # ENTRY-005
    assert all(c.h1_trend in (TrendState.UP, TrendState.DOWN) for c in res.candidates)


def test_pipeline_is_deterministic(full):
    *_, again = pipeline(END)
    res = full[-1]
    assert [c.to_dict() for c in res.candidates] == [c.to_dict() for c in again.candidates]
    assert res.events == again.events


@pytest.mark.parametrize("cut", [200, 320, 450, 600])
def test_pipeline_prefix_run_equals_state_at(full, cut):
    s1, *_, res = full
    t = s1.frame.index[cut - 1] + pd.Timedelta(hours=1)
    *_, prefix = pipeline(t)
    view = res.state_at(t)
    assert [c.to_dict() for c in prefix.candidates] == [c.to_dict() for c in view.candidates]
    assert prefix.events == view.events
    assert prefix.bar_records == res.bar_records[: prefix.bars_processed]


def test_pipeline_touch_replay_only_after_creation(full):
    s1, *_, res = full
    replay = replay_bar_touches(res, s1, SPEC)
    assert replay.events  # the amplitude choice produces touches
    for e in replay.events:
        for cid in e.candidate_ids:
            assert res.candidate(cid).created_bar_index < e.bar_index
        assert e.alert_eligible is False and e.requires_risk_validation is True


def test_pipeline_incremental_engine_with_blocks_of_available_data_equals_batch(full):
    """Each update only sees the bars served at that time (MarketDataService ``now``)."""
    s1, *_, res = full
    engine = EntryEngine(settings=EntrySettings())
    restarted_at = None
    for cut in range(120, len(s1.frame) + 1, 60):
        t = s1.frame.index[cut - 1] + pd.Timedelta(hours=1)
        series, d1, tl, d4, _ = pipeline(t)
        if cut == 360:  # simulated restart: a new process resumes from the JSON checkpoint
            restarted_at = cut
            engine = EntryEngine(
                settings=EntrySettings(),
                snapshot=EntrySnapshot.from_json(engine.snapshot.to_json()),
            )
        swing = _swing_of(series)
        step = engine.update(series, swing, d1, tl, d4, SPEC)
        assert not step.is_blocked
        view = res.state_at(t)
        assert [c.to_dict() for c in step.candidates] == [c.to_dict() for c in view.candidates]
    series, d1, tl, d4, _ = pipeline(END)
    final = engine.update(series, _swing_of(series), d1, tl, d4, SPEC)
    assert restarted_at == 360
    assert [c.to_dict() for c in final.candidates] == [c.to_dict() for c in res.candidates]
    assert final.events == res.events and final.bar_records == res.bar_records


def _swing_of(series):  # noqa: ANN001, ANN202
    st, m = provision(series, warmup=50)
    return run(series, st, m)
