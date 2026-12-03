"""Touch detection of entry zones (ENTRY-004, ENTRY-007, ENTRY-010, TREND-002, TREND-011).

States come from the hand scenarios of ``entry_fixtures`` (h = 0.60). At the close of bar
51 (scenario E, BUY) the alertable zones for bar 52 are: confluence TRENDLINE n RETEST
[97.275, 98.1] and the correction zones 1/3 [104.4, 105], 1/2 [102.4, 103.6],
2/3 [101, 101.6]. Quote spread 0.30 -> BUY Ask band = analysis zone + 0.30.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from entry_fixtures import H, by_source, down_run, entry_run, h4_case, scenario_e, up_run
from gold_forecast.market_data.models import MarketQuote, QuoteStatus
from gold_forecast.strategy.entry import (
    EntrySource,
    ObservationKind,
    TouchEvent,
    TouchLedger,
    TouchObservation,
    TouchOutcome,
    alertable_zones,
    confluence_id,
    detect_touches,
    evaluate_touch,
    replay_bar_touches,
    touch_event_id,
)
from gold_forecast.strategy.trendline import Side

SPREAD = 0.30


@pytest.fixture(scope="module")
def up():
    return up_run()


@pytest.fixture(scope="module")
def state51(up):
    return up.res.state_at(up.close_time(51))


def quote(state, bid: float, *, spread: float = SPREAD, status=QuoteStatus.VALID, minutes=5):
    t = state.as_of + pd.Timedelta(minutes=minutes)
    return MarketQuote(
        symbol=state.symbol,
        status=status,
        received_at=t,
        bid=bid,
        ask=bid + spread,
        quote_time=t,
        point=0.01,
    )


def obs(state, bid: float, **kwargs) -> TouchObservation:
    return TouchObservation.from_quote(quote(state, bid, **kwargs))


def zone_of(state, *sources: str, fraction: str | None = None):
    for z in alertable_zones(state):
        if [s.value for s in z.sources] == list(sources) and (
            fraction is None or z.members[0].fraction == fraction
        ):
            return z
    raise LookupError(sources)


# -- ENTRY-004: confluence = intersection ------------------------------------------------------


def test_entry_004_overlapping_trendline_and_retest_become_one_intersection_zone(state51):
    zones = alertable_zones(state51)
    conf = zone_of(state51, "TRENDLINE_INTERACTION", "HL_LH_RETEST")
    assert conf.is_confluence and (conf.analysis_low, conf.analysis_high) == pytest.approx(
        (97.275, 98.1)
    )
    assert conf.zone_id == confluence_id(conf.candidate_ids)
    assert conf.line_value == pytest.approx(97.875) and conf.bar_index == 52
    singles = [z for z in zones if not z.is_confluence]
    assert [z.members[0].source for z in singles] == [EntrySource.CORRECTION_ZONE] * 3
    assert not any(z.zone_id in conf.candidate_ids for z in zones)  # members not alone


def test_entry_004_same_source_zones_never_merge_and_maximal_sets_only():
    r = entry_run(scenario_e(), h4_case(), spread_points=300)  # h = 6.0
    st = r.res.state_at(r.close_time(51))
    zones = alertable_zones(st)
    # CZ zones all = corridor [101, 105]; HL [91.5, 103.5]; TL [91.875, 103.875]
    # -> three maximal triples {TL, CZ_f, HL}, common part [101, 103.5]; no CZ-only merge
    assert len(zones) == 3 and all(len(z.members) == 3 for z in zones)
    for z in zones:
        assert z.sources == (
            EntrySource.TRENDLINE_INTERACTION,
            EntrySource.CORRECTION_ZONE,
            EntrySource.HL_LH_RETEST,
        )
        assert (z.analysis_low, z.analysis_high) == pytest.approx((101.0, 103.5))
    # one interaction -> one event; the first zone consumes TL and HL
    detection = detect_touches(st, obs(st, 102.0))
    assert len(detection.events) == 1
    left = alertable_zones(st, detection.ledger.consumed)
    assert [len(z.members) for z in left] == [1, 1]  # two correction zones alone


def test_entry_004_non_overlapping_zones_stay_separate(state51):
    zones = [z for z in alertable_zones(state51) if not z.is_confluence]
    spans = sorted((z.analysis_low, z.analysis_high) for z in zones)
    assert spans == [
        pytest.approx((101, 101.6)),
        pytest.approx((102.4, 103.6)),
        pytest.approx((104.4, 105)),
    ]


# -- ENTRY-010: inside the zone, inclusive, executable side -------------------------------------


@pytest.mark.parametrize(
    ("bid", "outcome"),
    [
        (103.6, TouchOutcome.TOUCH),  # Ask 103.9 = upper edge of the Ask band [102.7, 103.9]
        (102.4, TouchOutcome.TOUCH),  # Ask 102.7 = lower edge
        (103.0, TouchOutcome.TOUCH),
        (103.61, TouchOutcome.NO_TOUCH),  # above the zone
        (102.39, TouchOutcome.NO_TOUCH),  # gapped through / below: not a touch
    ],
)
def test_entry_010_buy_touch_boundaries_on_the_ask_band(state51, bid, outcome):
    z = zone_of(state51, "CORRECTION_ZONE", fraction="1/2")
    ev = evaluate_touch(z, obs(state51, bid), state51)
    assert ev.outcome is outcome
    assert (ev.entry_low, ev.entry_high) == pytest.approx((102.7, 103.9))
    assert ev.probe_low == pytest.approx(bid + SPREAD)


@pytest.mark.parametrize(
    ("bid", "outcome"),
    [(97.6, TouchOutcome.TOUCH), (96.4, TouchOutcome.TOUCH), (97.61, TouchOutcome.NO_TOUCH)],
)
def test_entry_010_sell_touch_boundaries_on_the_bid_band(bid, outcome):
    r = down_run()
    st = r.res.state_at(r.close_time(51))
    z = zone_of(st, "CORRECTION_ZONE", fraction="1/2")  # [96.4, 97.6]
    ev = evaluate_touch(z, obs(st, bid), st)
    assert ev.outcome is outcome and (ev.entry_low, ev.entry_high) == pytest.approx((96.4, 97.6))
    assert z.side is Side.SELL


def test_entry_010_quote_already_inside_at_first_observation_is_the_first_touch(state51):
    detection = detect_touches(state51, obs(state51, 103.0, minutes=0))
    (event,) = detection.events
    assert event.observed_at == state51.as_of and event.kind == "FIRST_TOUCH"


def test_entry_003_contemporaneous_spread_shifts_the_buy_band(state51):
    z = zone_of(state51, "CORRECTION_ZONE", fraction="1/2")
    ev = evaluate_touch(z, obs(state51, 103.0, spread=0.9), state51)
    assert (ev.entry_low, ev.entry_high) == pytest.approx((103.3, 104.5))


def test_trend_002_trendline_touch_needs_the_last_close_on_the_correct_side(state51):
    conf = zone_of(state51, "TRENDLINE_INTERACTION", "HL_LH_RETEST")
    ok = evaluate_touch(conf, obs(state51, 97.5), state51)
    assert ok.outcome is TouchOutcome.TOUCH
    line = conf.members[0].line
    on_line = dataclasses.replace(state51, last_close=line.value_at(state51.bar_index))
    bad = evaluate_touch(conf, obs(on_line, 97.5), on_line)
    assert bad.outcome is TouchOutcome.NO_TOUCH
    assert "last_close_not_on_correct_side_of_line" in bad.reasons


# -- Observation quality (Q-074, ENTRY-007) ------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (QuoteStatus.FRESHNESS_UNKNOWN, "quote_freshness_unknown"),
        (QuoteStatus.STALE, "quote_stale"),
        (QuoteStatus.CLOCK_SKEW, "quote_clock_skew"),
    ],
)
def test_q_074_unusable_quotes_are_never_evaluated(state51, status, reason):
    detection = detect_touches(state51, obs(state51, 103.0, status=status))
    assert detection.events == ()
    assert all(e.outcome is TouchOutcome.NOT_EVALUATED for e in detection.evaluations)
    assert all(reason in e.reasons for e in detection.evaluations)


def test_missing_quote_is_not_evaluated(state51):
    missing = MarketQuote(
        symbol=state51.symbol, status=QuoteStatus.MISSING, received_at=state51.as_of
    )
    ob = TouchObservation.from_quote(missing)
    assert not ob.usable and "quote_incomplete" in ob.reasons
    assert detect_touches(state51, ob).events == ()


def test_observation_older_than_the_state_or_other_symbol_is_refused(state51):
    z = zone_of(state51, "CORRECTION_ZONE", fraction="1/2")
    old = evaluate_touch(z, obs(state51, 103.0, minutes=-5), state51)
    assert old.outcome is TouchOutcome.NOT_EVALUATED and old.reasons == (
        "observation_before_state",
    )
    other = dataclasses.replace(obs(state51, 103.0), symbol="XAGUSD")
    assert evaluate_touch(z, other, state51).reasons == ("symbol_mismatch",)


def test_zone_of_an_older_state_is_not_current(up, state51):
    z = zone_of(state51, "CORRECTION_ZONE", fraction="1/2")
    later = up.res.state_at(up.close_time(52))
    ev = evaluate_touch(z, obs(later, 103.0), later)
    assert ev.outcome is TouchOutcome.NOT_EVALUATED and ev.reasons == ("zone_not_current",)


def test_dow_18_unconvertible_price_basis_is_not_evaluated(state51):
    unknown = dataclasses.replace(state51, price_basis="unknown")
    zone = zone_of(unknown, "CORRECTION_ZONE", fraction="1/2")
    ev = evaluate_touch(zone, obs(unknown, 103.0), unknown)
    assert ev.outcome is TouchOutcome.NOT_EVALUATED
    assert ev.reasons == ("price_basis_unknown_not_convertible",)


def test_q108_last_trade_basis_touch_uses_the_analysis_band(state51):
    # BUY touch on the best Ask inside the analysis band itself (no spread shift, Q-108).
    last = dataclasses.replace(state51, price_basis="last")
    (event,) = detect_touches(last, obs(last, 97.5)).events
    assert (event.entry_low, event.entry_high) == (event.analysis_low, event.analysis_high)
    assert event.price_basis == "last"


# -- Event content, identity and de-duplication ---------------------------------------------------


def test_touch_event_freezes_the_band_and_is_not_an_alert(state51):
    (event,) = detect_touches(state51, obs(state51, 97.5)).events
    assert event.sources == (EntrySource.TRENDLINE_INTERACTION, EntrySource.HL_LH_RETEST)
    assert (event.analysis_low, event.analysis_high) == pytest.approx((97.275, 98.1))
    assert (event.entry_low, event.entry_high) == pytest.approx((97.575, 98.4))  # + spread
    assert event.line_value == pytest.approx(97.875) and event.half_widths == (H, H)
    assert event.observation_kind is ObservationKind.QUOTE and not event.intrabar_order_unknown
    assert event.alert_eligible is False and event.requires_risk_validation is True
    assert event.state_as_of == state51.as_of and event.bar_index == 52
    assert event.to_dict()["entry_low"] == event.entry_low
    with pytest.raises(ValueError):
        dataclasses.replace(event, alert_eligible=True)


def test_touch_event_id_does_not_depend_on_which_quote_touched(state51):
    a = detect_touches(state51, obs(state51, 103.0, minutes=1)).events[0]
    b = detect_touches(state51, obs(state51, 102.9, minutes=30)).events[0]
    assert (
        a.touch_event_id
        == b.touch_event_id
        == touch_event_id(state51.symbol, state51.timeframe, a.zone_id)
    )


def test_polling_and_restart_do_not_duplicate_the_first_touch(state51):
    first = detect_touches(state51, obs(state51, 103.0, minutes=1))
    assert len(first.events) == 1
    again = detect_touches(state51, obs(state51, 103.1, minutes=2), first.ledger)
    assert again.events == ()
    restored = TouchLedger.from_dict(first.ledger.to_dict())  # restart with saved keys
    assert detect_touches(state51, obs(state51, 103.2, minutes=3), restored).events == ()
    with pytest.raises(ValueError):
        first.ledger.add(first.events[0])


def test_touching_one_zone_leaves_the_others_alertable(state51):
    first = detect_touches(state51, obs(state51, 103.0))
    second = detect_touches(state51, obs(state51, 101.3, minutes=10), first.ledger)
    (event,) = second.events
    assert event.candidate_ids != first.events[0].candidate_ids
    assert (event.analysis_low, event.analysis_high) == pytest.approx((101.0, 101.6))


def test_touch_event_refuses_inverted_band(state51):
    (event,) = detect_touches(state51, obs(state51, 103.0)).events
    with pytest.raises(ValueError):
        dataclasses.replace(event, entry_low=event.entry_high + 1)
    assert isinstance(event, TouchEvent)


# -- Closed-bar replay (ENTRY-007 bar model) -------------------------------------------------------


def test_replay_bar_touches_hand_values(up):
    replay = replay_bar_touches(up.res, up.series, up.spec)
    got = [(e.bar_index, e.zone_id) for e in replay.events]
    assert [b for b, _ in got] == [55, 55, 57, 61, 61]
    leg2 = {c.fraction: c for c in by_source(up.res, "CORRECTION_ZONE", created=54)}
    assert got[0][1] == leg2["2/3"].candidate_id and got[1][1] == leg2["1/2"].candidate_id
    # bar 61 (low 100.9) also reaches the leg-3 retest of L3 103 -> [102.4, 103.6]
    (retest_leg3,) = by_source(up.res, "HL_LH_RETEST", created=60)
    assert got[4][1] == retest_leg3.candidate_id
    first = replay.events[0]
    # bar 55 (case 15): low 103.0 reaches 2/3 [102.6667, 103.2667]; Ask band + 0.30
    assert (first.entry_low, first.entry_high) == pytest.approx(
        (113 - 31 / 3 + 0.30, 113 - 31 / 3 + H + 0.30)
    )
    assert all(e.observation_kind is ObservationKind.CLOSED_BAR for e in replay.events)
    assert all(e.intrabar_order_unknown for e in replay.events)
    for e in replay.events:  # never before the candidate existed
        for cid in e.candidate_ids:
            assert up.res.candidate(cid).created_bar_index < e.bar_index


def test_replay_is_deterministic_and_restart_safe(up):
    a = replay_bar_touches(up.res, up.series, up.spec)
    b = replay_bar_touches(up.res, up.series, up.spec)
    assert a.events == b.events
    resumed = replay_bar_touches(up.res, up.series, up.spec, a.ledger)
    assert resumed.events == ()


def test_replay_ignores_candidates_cancelled_by_a_gap_at_the_bar_open(up):
    one_third = next(c for c in by_source(up.res, "CORRECTION_ZONE", 54) if c.fraction == "1/3")
    normal = replay_bar_touches(up.res, up.series, up.spec)
    assert any(one_third.candidate_id in e.candidate_ids for e in normal.events)  # bar 57
    case = dataclasses.replace(scenario_e(), skip=(56, 57, 58, 59))
    r = entry_run(case, h4_case(), detect_gaps=True)
    replay = replay_bar_touches(r.res, r.series, r.spec)
    gapped = r.res.candidate(one_third.candidate_id)  # same id: same data before the gap
    assert gapped.end_reasons == ("data_gap",)
    assert not any(gapped.candidate_id in e.candidate_ids for e in replay.events)
    for e in replay.events:
        for cid in e.candidate_ids:
            c = r.res.candidate(cid)
            assert c.ended_at is None or c.ended_at > r.case.times()[e.bar_index]
