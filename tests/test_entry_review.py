"""Prompt #12 review of the Entry Zone Engine: regressions R1-R4, incremental / restart (G1),
ENTRY-013 (DEC-ENTRY-002) and adversarial / temporal cases.

Expected values are computed by hand from the fixtures (``entry_fixtures``), never by the
production function under test. Padded bar = case bar + 40; h = 0.60.
"""

from __future__ import annotations

import dataclasses
import json
import math

import pandas as pd
import pytest

from dow_fixtures import UPDATED, Case, rows_from_closes
from entry_fixtures import (
    H4_EXTRA,
    PAD,
    SETTINGS,
    by_source,
    entry_run,
    h4_case,
    scenario_e,
    scenario_w,
    series_with_spread,
    up_run,
)
from gold_forecast.market_data.models import CandleSeries, MarketQuote, QuoteStatus
from gold_forecast.strategy.dow import analyze_dow
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.entry import (
    EndReason,
    EntryEngine,
    EntrySnapshot,
    EntrySnapshotError,
    EntryStatus,
    LegRef,
    ObservationKind,
    TouchObservation,
    TouchOutcome,
    alertable_zones,
    analyze_entries,
    detect_touches,
    evaluate_touch,
    leg_from,
    replay_bar_touches,
)
from gold_forecast.strategy.trendline import Side, TrendlineSettings, analyze_trendlines
from swing_fixtures import make_spec
from test_trendline_review import DstCase
from trendline_fixtures import T_CLOSES, T_HIGHS, T_LOWS, T_SPECS, padded

CZ, HL, TL = "CORRECTION_ZONE", "HL_LH_RETEST", "TRENDLINE_INTERACTION"


@pytest.fixture(scope="module")
def up():
    return up_run()


def layers(case: Case, spread_points: int = 30):
    """Real Dow + Trendline on a hand case (inputs of ``analyze_entries`` / ``EntryEngine``)."""
    series = series_with_spread(case, spread_points)
    swing = case.swing(series)
    dow = analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)
    tl = analyze_trendlines(series, swing, dow, settings=TrendlineSettings())
    return series, swing, dow, tl


def records_of(res):
    return [c.to_dict() for c in res.candidates], res.events, res.bar_records


# -- R1: the inputs must have processed the SAME bars (hash chain), not just as many -----------


def test_r1_trendline_run_of_other_bars_with_same_length_is_refused(up):
    rows = list(up.case.rows)
    o, h, lo, c = rows[30]  # a flat warm-up bar far from every pivot: one close changed
    rows[30] = (o, h, lo, c + 0.05)
    other = dataclasses.replace(up.case, rows=rows)
    o_series, o_swing, o_dow, o_tl = layers(other)
    assert o_tl.bars_processed == up.tl.bars_processed and o_tl.symbol == up.tl.symbol
    res = analyze_entries(up.series, up.swing, up.dow, o_tl, up.h4, up.spec, settings=SETTINGS)
    assert res.is_blocked and res.reasons == ("trendlines_series_mismatch",)
    res = analyze_entries(up.series, up.swing, o_dow, up.tl, up.h4, up.spec, settings=SETTINGS)
    assert res.is_blocked and res.reasons == ("dow_series_mismatch",)
    assert res.candidates == () and res.state.active == ()


# -- R2: a closed-bar touch is known at the bar close, never backdated to the bar open ---------


def test_r2_bar_touch_is_known_at_the_close_and_keeps_its_window(up):
    replay = replay_bar_touches(up.res, up.series, up.spec)
    first = replay.events[0]  # bar 55
    open55 = up.case.times()[55]
    assert first.observation_kind is ObservationKind.CLOSED_BAR and first.intrabar_order_unknown
    assert first.window_start == open55 and first.window_end == up.close_time(55)
    assert first.observed_at == up.close_time(55) > open55
    assert first.state_as_of == up.close_time(54) <= first.window_start
    assert first.price_basis == "bid" and first.to_dict()["window_start"] == open55.isoformat()


def test_r2_quote_touch_window_is_the_quote_itself(up):
    st = up.res.state_at(up.close_time(51))
    t = st.as_of + pd.Timedelta(minutes=7)
    q = MarketQuote(st.symbol, QuoteStatus.VALID, t, bid=103.0, ask=103.3, quote_time=t)
    (ev,) = detect_touches(st, TouchObservation.from_quote(q)).events
    assert ev.observed_at == ev.window_start == ev.window_end == t


def test_r2_observation_times_must_not_be_backdated():
    t = pd.Timestamp("2026-01-13 10:00", tz="UTC")
    with pytest.raises(ValueError, match="backdating"):
        TouchObservation(
            symbol="XAUUSD",
            kind=ObservationKind.CLOSED_BAR,
            observed_at=t,
            bid_low=100.0,
            bid_high=101.0,
            ask_low=100.3,
            ask_high=101.3,
            spread=0.3,
            usable=True,
            window_end=t + pd.Timedelta(hours=1),  # end after "known at": impossible
        )


# -- R3: malformed observations fail closed instead of crashing --------------------------------


@pytest.mark.parametrize(
    ("bid", "ask", "spread"),
    [
        (math.nan, 103.3, 0.3),
        (103.0, math.inf, 0.3),
        (103.0, 103.3, -0.1),
        (103.0, 102.9, 0.3),  # ask below bid
        (-1.0, 103.3, 0.3),
        (103.0, 103.3, None),
    ],
)
def test_r3_inconsistent_usable_observation_is_downgraded(up, bid, ask, spread):
    st = up.res.state_at(up.close_time(51))
    ob = TouchObservation(
        symbol=st.symbol,
        kind=ObservationKind.QUOTE,
        observed_at=st.as_of + pd.Timedelta(minutes=1),
        bid_low=bid,
        bid_high=bid,
        ask_low=ask,
        ask_high=ask,
        spread=spread,
        usable=True,
    )
    assert not ob.usable and "observation_invalid_prices" in ob.reasons
    detection = detect_touches(st, ob)  # no exception
    assert detection.events == ()
    assert all(e.outcome is TouchOutcome.NOT_EVALUATED for e in detection.evaluations)


def test_r3_invalid_closed_bar_is_not_usable():
    t = pd.Timestamp("2026-01-13 10:00", tz="UTC")
    assert not TouchObservation.from_closed_bar("XAUUSD", t, 100.0, 101.0, 0.3).usable  # high<low
    assert not TouchObservation.from_closed_bar("XAUUSD", t, 101.0, 100.0, math.nan).usable


# -- R4: a leg whose prices contradict its direction is refused ---------------------------------


def test_r4_leg_ref_refuses_inverted_or_zero_length_legs():
    t = pd.Timestamp("2026-01-13 10:00", tz="UTC")
    with pytest.raises(ValueError):
        LegRef("l", TrendState.UP, "a", "b", 109.0, 97.0, 1, 3, t)  # UP that goes down
    with pytest.raises(ValueError):
        LegRef("l", TrendState.DOWN, "a", "b", 97.0, 97.0, 1, 3, t)  # zero length
    with pytest.raises(ValueError):
        LegRef("l", TrendState.UP, "a", "b", 97.0, 109.0, 3, 3, t)  # pivots out of order


def test_r4_inconsistent_impulse_gives_no_leg_instead_of_a_crash(up):
    st = up.dow.structure_at(up.close_time(51))
    imp = st.latest_impulse
    swapped = dataclasses.replace(imp, start_price=imp.end_price, end_price=imp.start_price)
    assert leg_from(dataclasses.replace(st, latest_impulse=swapped), Side.BUY) is None
    assert leg_from(st, Side.BUY) is not None


# -- ENTRY-013 (DEC-ENTRY-002): trendline / retest references include the leg ------------------


def test_entry_013_new_leg_recreates_trendline_and_retest_with_fresh_frozen_values(up):
    tl = sorted(by_source(up.res, TL), key=lambda c: c.created_bar_index)
    assert [c.created_bar_index for c in tl] == [51, 54, 60]  # one per leg, same line v2
    assert len({c.line.trendline_id for c in tl}) == 1 and len({c.leg.leg_id for c in tl}) == 3
    hl = sorted(by_source(up.res, HL), key=lambda c: c.created_bar_index)
    # L2 for leg 1 and leg 2, L3 for leg 2 (bar 57) and leg 3 (bar 60)
    assert [(c.created_bar_index, c.pivot.price) for c in hl] == [
        (51, 97.5),
        (54, 97.5),
        (57, 103.0),
        (60, 103.0),
    ]
    assert hl[1].end_reasons == (EndReason.RETEST_PIVOT_REPLACED.value,)


# -- G1: incremental (only available data) = batch; restart from a serialised snapshot --------


def test_g1_incremental_engine_with_only_available_data_equals_batch(up):
    engine = EntryEngine(settings=SETTINGS)
    for cut in range(45, len(up.case.rows) + 1):
        case = up.case.truncated(cut)
        series, swing, dow, tl = layers(case)
        step = engine.update(series, swing, dow, tl, up.h4, up.spec)
        assert not step.is_blocked
        assert step.state.active == up.res.state_at(up.close_time(cut - 1)).active
    assert records_of(step) == records_of(up.res)


@pytest.mark.parametrize("cut", [50, 52, 55, 58, 61])
def test_g1_restart_from_json_snapshot_equals_batch(up, cut):
    first = EntryEngine(settings=SETTINGS)
    first.update(*layers(up.case.truncated(cut)), up.h4, up.spec)
    text = first.snapshot.to_json()
    restarted = EntryEngine(settings=SETTINGS, snapshot=EntrySnapshot.from_json(text))
    res = restarted.update(up.series, up.swing, up.dow, up.tl, up.h4, up.spec)
    assert not res.is_blocked
    assert records_of(res) == records_of(up.res)
    again = restarted.update(up.series, up.swing, up.dow, up.tl, up.h4, up.spec)
    assert records_of(again) == records_of(up.res)  # same input again: nothing new


def test_g1_snapshot_round_trip_is_exact(up):
    snap = up.res.snapshot
    assert EntrySnapshot.from_json(snap.to_json()) == snap
    assert snap.last_bar_index == up.res.bars_processed - 1


def test_g1_changed_history_blocks_the_resume(up):
    snap = EntryEngine(settings=SETTINGS)
    snap.update(*layers(up.case.truncated(58)), up.h4, up.spec)
    rows = list(up.case.rows)
    o, h, lo, c = rows[30]
    rows[30] = (o, h, lo, c + 0.05)
    changed = dataclasses.replace(up.case, rows=rows)
    res = snap.update(*layers(changed), up.h4, up.spec)
    assert res.is_blocked and res.reasons == ("history_changed_since_snapshot",)
    assert res.snapshot is snap.snapshot  # the valid checkpoint is kept


def test_g1_snapshot_ahead_of_data_or_other_identity_blocks(up):
    full = up.res.snapshot
    short = layers(up.case.truncated(50))
    res = EntryEngine(settings=SETTINGS, snapshot=full).update(*short, up.h4, up.spec)
    assert res.reasons == ("snapshot_ahead_of_data",)
    data = full.to_dict()
    data["identity"]["params_hash"] = "0" * 16
    other = EntrySnapshot.from_dict(data)
    res = EntryEngine(settings=SETTINGS, snapshot=other).update(
        up.series, up.swing, up.dow, up.tl, up.h4, up.spec
    )
    assert res.reasons == ("snapshot_identity_mismatch",)


def _tampered(up, mutate) -> list[str]:
    first = EntryEngine(settings=SETTINGS)
    first.update(*layers(up.case.truncated(58)), up.h4, up.spec)
    data = json.loads(first.snapshot.to_json())
    mutate(data)
    engine = EntryEngine(settings=SETTINGS, snapshot=EntrySnapshot.from_dict(data))
    res = engine.update(up.series, up.swing, up.dow, up.tl, up.h4, up.spec)
    return list(res.reasons)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["candidates"][0].update(candidate_id="ent_forged"),
        lambda d: d["events"].pop(0),
        lambda d: d["candidates"][0].update(
            status="ACTIVE", ended_at=None, ended_bar_index=None, end_reasons=[]
        ),
        lambda d: d["records"].pop(),
        lambda d: d["candidates"][0].update(trendline_id="tl_missing"),
        lambda d: d["candidates"][0].update(zone_low=1e9),  # zone_low > zone_high
    ],
)
def test_g1_inconsistent_snapshot_is_refused(up, mutate):
    reasons = _tampered(up, mutate)
    assert reasons[0] == "snapshot_inconsistent"


@pytest.mark.parametrize(
    "text",
    ["not json", "[]", '{"schema": "entry_snapshot/v0"}', '{"schema": "entry_snapshot/v1"}'],
)
def test_g1_corrupted_snapshot_json_raises_snapshot_error(text):
    with pytest.raises(EntrySnapshotError):
        EntrySnapshot.from_json(text)


def test_g1_non_finite_numbers_in_snapshot_json_are_refused(up):
    text = up.res.snapshot.to_json().replace('"half_width": 0.6', '"half_width": NaN', 1)
    with pytest.raises(EntrySnapshotError):
        EntrySnapshot.from_json(text)


def test_late_h4_data_never_rewrites_decisions_already_taken(up):
    engine = EntryEngine(settings=SETTINGS)
    late_h4 = h4_case().truncated(9)  # H4 data stops before H1 bar 51
    early = engine.update(*layers(up.case.truncated(56)), late_h4.run(), up.spec)
    assert early.candidates == ()  # H4 unavailable -> nothing was created
    later = engine.update(up.series, up.swing, up.dow, up.tl, up.h4, up.spec)
    assert later.bar_records[:56] == early.bar_records  # past evaluations kept as decided
    assert all(c.created_bar_index >= 56 for c in later.candidates)
    batch = up.res  # a batch run with the complete H4 data decides bar 51 differently
    assert min(c.created_bar_index for c in batch.candidates) == 51


# -- adversarial / temporal ----------------------------------------------------------------------


def test_unsorted_or_duplicated_bars_cannot_reach_the_engine(up):
    frame = up.series.frame
    with pytest.raises(ValueError):
        CandleSeries(
            up.series.symbol,
            up.series.timeframe,
            frame.iloc[::-1],
            up.series.as_of,
            up.series.quality,
        )
    with pytest.raises(ValueError):
        CandleSeries(
            up.series.symbol,
            up.series.timeframe,
            pd.concat([frame.iloc[:5], frame.iloc[4:]]),
            up.series.as_of,
            up.series.quality,
        )


def test_pivot_seen_but_not_yet_confirmed_is_never_used(up):
    # H2 (bar 52, high 113) is confirmed on bar 54: at the close of bar 53 the leg is still
    # L1 -> H1 and no candidate refers to H2
    st = up.res.state_at(up.close_time(53))
    h2_id = next(s.swing_id for s in up.dow.labeled_swings if s.pivot_bar_index == 52)
    assert all(h2_id not in (c.leg.start_swing_id, c.leg.end_swing_id) for c in st.active)
    assert {c.leg.end_price for c in st.active} == {109.0}


def test_wick_beyond_h1_without_close_builds_no_line_and_no_candidate():
    closes = list(T_CLOSES)
    closes[11] = 109.0  # close EQUAL to H1 (109) with a wick to 109.6: no break (TREND-007)
    case = padded(
        Case(rows=rows_from_closes(closes, {**T_HIGHS, 11: 109.6}, T_LOWS), specs=list(T_SPECS)),
        PAD,
    )
    r = entry_run(case, h4_case())
    # the close break comes on case bar 12 (112 > 109): line and candidates start at bar 52
    assert r.res.bar_records[51].reasons == ("trend_filter:no_active_BULL_line",)
    assert min(c.created_bar_index for c in r.res.candidates) == 52


def test_close_through_protected_hl_on_the_touch_bar(up):
    # bar 61: the bar touches the leg-3 zones intrabar, then closes 101 < protected HL 103
    replay = replay_bar_touches(up.res, up.series, up.spec)
    on61 = [e for e in replay.events if e.bar_index == 61]
    assert on61 and all(e.intrabar_order_unknown for e in on61)
    for e in on61:
        for cid in e.candidate_ids:
            c = up.res.candidate(cid)
            assert EndReason.PROTECTED_BROKEN.value in c.end_reasons
            assert c.ended_at == e.observed_at and e.window_start < c.ended_at
    later = [e for e in replay.events if e.bar_index > 61]
    assert later == []  # nothing survives the break


def test_quotes_passing_through_the_zone_between_observations_are_no_touch(up):
    st = up.res.state_at(up.close_time(51))
    z = next(z for z in alertable_zones(st) if z.members[0].fraction == "1/2")  # [102.4, 103.6]
    for minutes, bid in ((1, 103.8), (2, 102.2)):  # above, then below: the zone was skipped
        t = st.as_of + pd.Timedelta(minutes=minutes)
        q = MarketQuote(st.symbol, QuoteStatus.VALID, t, bid=bid, ask=bid + 0.3, quote_time=t)
        assert evaluate_touch(z, TouchObservation.from_quote(q), st).outcome is (
            TouchOutcome.NO_TOUCH
        )


def test_entry_003_zero_bar_spread_leaves_atr_term():
    r = entry_run(scenario_e(), h4_case(), spread_points=0)
    for c in r.res.candidates:
        assert c.spread == 0.0 and c.half_width == pytest.approx(max(0.10 * c.atr14, 0.02))


def test_gen_02_other_tick_sizes():
    # tick 0.1: epsilon = max(0.2, 0.02 ATR) < 0.5 = L2 - L1 -> L2 is HL, h = max(0.6, 0.2)
    r = entry_run(scenario_e(tick=0.1), h4_case(), spec=make_spec(tick_size=0.1))
    assert r.res.candidates
    assert all(c.half_width == pytest.approx(0.6) and c.tick_size == 0.1 for c in r.res.candidates)
    # tick 0.25: epsilon = 0.5 -> L2 97.5 vs L1 97 is EL (DOW-11), no line, no candidate
    q = entry_run(scenario_e(tick=0.25), h4_case(), spec=make_spec(tick_size=0.25))
    assert q.res.candidates == ()
    assert "trend_filter:no_active_BULL_line" in q.res.bar_records[51].reasons


@pytest.mark.parametrize("monday", ["2026-03-23", "2026-10-19"])
def test_dst_weekend_inside_a_life_cycle(monday):
    base = scenario_w(pad=93)
    h4b = h4_case(extra=H4_EXTRA * 2)
    plain = entry_run(base, h4b)
    dst = entry_run(
        DstCase(rows=base.rows, specs=base.specs, monday=monday),
        DstCase(rows=h4b.rows, specs=h4b.specs, timeframe="H4", monday=monday),
    )
    key = [
        (
            c.source,
            c.fraction,
            c.created_bar_index,
            c.ended_bar_index,
            c.zone_low,
            c.zone_high,
            c.status,
        )
        for c in plain.res.candidates
    ]
    assert key == [
        (
            c.source,
            c.fraction,
            c.created_bar_index,
            c.ended_bar_index,
            c.zone_low,
            c.zone_high,
            c.status,
        )
        for c in dst.res.candidates
    ]
    for c in dst.res.candidates:
        assert c.h4_as_of <= c.created_at  # only H4 bars closed at the H1 close
        if c.status.value == "EXPIRED":
            assert c.ended_bar_index - c.created_bar_index == 12  # real bars, not hours


def test_blocked_entry_status_reported_without_candidates(up):
    res = analyze_entries(up.series, up.swing, up.dow, up.tl, up.dow, up.spec, settings=SETTINGS)
    assert res.status is EntryStatus.BLOCKED and res.candidates == () and res.snapshot is None
