"""Entry Zone Engine on hand cases (ENTRY-001...012, ENT-01...08, TREND-005, SWING-022/023).

Scenarios E / S / W and the hand-computed zones are described in ``entry_fixtures``.
Padded bar = case bar + 40. h = 0.60 on every bar (bar spread 0.30 dominates).
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from entry_fixtures import (
    H4_EXTRA,
    PAD,
    H,
    by_source,
    down_run,
    entry_run,
    h4_case,
    scenario_e,
    scenario_s,
    scenario_w,
    up_run,
)
from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.strategy.dow.models import StructureLabel, TrendState
from gold_forecast.strategy.entry import (
    CandidateStatus,
    EndReason,
    EntryEventKind,
    EntrySource,
    EntryStatus,
)
from gold_forecast.strategy.entry.engine import _StructureViews
from gold_forecast.strategy.trendline import Side
from swing_fixtures import make_spec

CZ, HL, TL = "CORRECTION_ZONE", "HL_LH_RETEST", "TRENDLINE_INTERACTION"


@pytest.fixture(scope="module")
def up():
    return up_run()


@pytest.fixture(scope="module")
def down():
    return down_run()


def swing_at(r, bar: int):
    return next(s for s in r.dow.labeled_swings if s.pivot_bar_index == bar)


def zones(cands) -> list[tuple[float, float]]:
    return [(c.zone_low, c.zone_high) for c in sorted(cands, key=lambda c: c.fraction or "")]


# -- A. H4 / H1 trend filter (ENTRY-006, DOW-16, DOW-21) ------------------------------------


def test_entry_006_h4_up_h1_up_gives_only_buy_candidates(up):
    assert up.res.status is EntryStatus.READY and up.res.candidates
    assert {c.side for c in up.res.candidates} == {Side.BUY}
    for c in up.res.candidates:
        rec = up.res.bar_records[c.created_bar_index]
        assert rec.eligible and rec.h1_trend is TrendState.UP and rec.h4_trend is TrendState.UP
        assert c.h1_trend is TrendState.UP and c.h4_trend is TrendState.UP


def test_entry_006_h4_down_h1_down_gives_only_sell_candidates(down):
    assert down.res.candidates and {c.side for c in down.res.candidates} == {Side.SELL}
    assert all(c.h4_trend is TrendState.DOWN for c in down.res.candidates)


def test_entry_006_h4_against_h1_gives_no_candidate():
    r = entry_run(scenario_e(), h4_case(mirrored=True))
    assert r.res.candidates == ()
    assert "h4_DOWN_not_UP" in r.res.bar_records[51].reasons


def test_entry_006_dow_16_21_undetermined_and_transition_give_no_candidate(up):
    for rec in up.res.bar_records:
        if rec.h1_trend in (TrendState.UNDETERMINED, TrendState.TRANSITION):
            assert rec.side is None and not rec.eligible
            assert f"h1_trend:{rec.h1_trend.value}" in rec.reasons
    created = {c.created_bar_index for c in up.res.candidates}
    assert min(created) == 51 and max(created) <= 60  # bar 61 -> TRANSITION


def test_entry_006_h4_warming_up_or_late_is_unavailable_not_guessed():
    warming = entry_run(scenario_e(), h4_case(warmup=500))
    assert warming.res.candidates == ()
    assert "h4_unavailable:h4_WARMING_UP" in warming.res.bar_records[51].reasons
    late = entry_run(scenario_e(), h4_case().truncated(9))  # H4 data ends ~day 2
    assert late.res.candidates == ()
    assert any(r.startswith("h4_unavailable:") for r in late.res.bar_records[51].reasons)


def test_entry_006_h4_transition_cancels_at_the_h1_close_where_the_h4_bar_closed():
    r = entry_run(scenario_e(), h4_case(extra=[98, *H4_EXTRA]))  # H4 close 98 < protected 99
    (violation,) = [e for e in r.h4.state_history() if e.state_after is TrendState.TRANSITION]
    bar = next(i for i, rec in enumerate(r.res.bar_records) if rec.as_of >= violation.event_time)
    assert r.res.bar_records[bar].as_of == violation.event_time  # H1 and H4 close together
    before = r.res.bar_records[bar - 1]
    assert before.h4_trend is TrendState.UP and before.h4_as_of < violation.event_time
    leg2 = by_source(r.res, CZ, created=54)
    assert leg2 and all(c.ended_bar_index == bar for c in leg2)
    assert all(c.end_reasons == (EndReason.ALIGNMENT_LOST.value,) for c in leg2)
    assert all(c.at(r.close_time(bar - 1)).is_active for c in leg2)  # not one bar early


# -- B. Sources -------------------------------------------------------------------------------


def test_entry_001_correction_candidates_bar_51_hand_values(up):
    cz = by_source(up.res, CZ, created=51)
    assert [c.fraction for c in sorted(cz, key=lambda c: c.fraction)] == ["1/2", "1/3", "2/3"]
    by_fraction = {c.fraction: c for c in cz}
    assert (by_fraction["1/3"].zone_low, by_fraction["1/3"].zone_high) == pytest.approx(
        (104.4, 105)
    )
    assert (by_fraction["1/2"].zone_low, by_fraction["1/2"].zone_high) == pytest.approx(
        (102.4, 103.6)
    )
    assert (by_fraction["2/3"].zone_low, by_fraction["2/3"].zone_high) == pytest.approx(
        (101, 101.6)
    )
    assert [by_fraction[f].level_price for f in ("1/3", "1/2", "2/3")] == pytest.approx(
        [105, 103, 101]
    )
    c = by_fraction["1/2"]
    assert (c.corridor_low, c.corridor_high) == pytest.approx((101, 105))
    assert c.leg.start_swing_id == swing_at(up, 45).swing_id  # L1 97
    assert c.leg.end_swing_id == swing_at(up, 47).swing_id  # H1 109
    assert (c.leg.start_price, c.leg.end_price) == (97.0, 109.0)


def test_entry_003_risk_013_entry_009_frozen_h_atr_and_spread(up):
    c = by_source(up.res, CZ, created=51)[0]
    atr = calculate_atr(up.series, 14).values.loc[up.series.frame.index[51]]
    assert c.atr14 == pytest.approx(atr) and 0.10 * atr < 2 * 0.30
    assert c.spread == pytest.approx(0.30) and c.spread_source == "h1_bar_spread"
    assert c.half_width == pytest.approx(H) and c.tick_size == 0.01 and c.price_basis == "bid"


def test_entry_001_new_leg_gives_new_correction_candidates(up):
    cz = {c.fraction: c for c in by_source(up.res, CZ, created=54)}
    # leg L2 97.5 -> H2 113 (span 15.5): 107.8333, 105.25, 102.6667
    assert (cz["1/3"].zone_low, cz["1/3"].zone_high) == pytest.approx(
        (113 - 31 / 6 - H, 113 - 31 / 6)
    )
    assert (cz["1/2"].zone_low, cz["1/2"].zone_high) == pytest.approx((105.25 - H, 105.25 + H))
    assert (cz["2/3"].zone_low, cz["2/3"].zone_high) == pytest.approx(
        (113 - 31 / 3, 113 - 31 / 3 + H)
    )
    for old in by_source(up.res, CZ, created=51):
        assert old.status is CandidateStatus.CANCELLED and old.ended_bar_index == 54
        assert old.end_reasons == (EndReason.LEG_REPLACED.value,)


def test_entry_001_sell_correction_mirrors_buy(down):
    cz = {c.fraction: c for c in by_source(down.res, CZ, created=51)}
    assert (cz["1/3"].zone_low, cz["1/3"].zone_high) == pytest.approx((95, 95.6))
    assert (cz["1/2"].zone_low, cz["1/2"].zone_high) == pytest.approx((96.4, 97.6))
    assert (cz["2/3"].zone_low, cz["2/3"].zone_high) == pytest.approx((98.4, 99))
    assert all(c.leg.direction is TrendState.DOWN for c in cz.values())


def test_entry_002_entry_012_retest_uses_latest_confirmed_hl(up):
    (c,) = by_source(up.res, HL, created=51)
    l2 = swing_at(up, 49)
    assert c.pivot.swing_id == l2.swing_id and c.pivot.label is StructureLabel.HL
    assert (c.zone_low, c.zone_high) == pytest.approx((97.5 - H, 97.5 + H))
    assert c.pivot.pivot_time == up.case.times()[49]  # when it happened
    assert c.pivot.confirmed_at == up.close_time(50)  # when it was confirmed
    assert c.created_at == up.close_time(51)  # when the candidate became available
    # ENTRY-012: the latest HL (L2 97.5) is not the protected HL (L1 97) here
    assert c.protected_price == 97.0 and c.pivot.price == 97.5


def test_entry_012_newer_hl_gives_a_new_retest_candidate(up):
    (c,) = by_source(up.res, HL, created=57)  # L3 103 confirmed on bar 57
    assert c.pivot.swing_id == swing_at(up, 55).swing_id
    assert (c.zone_low, c.zone_high) == pytest.approx((102.4, 103.6))


def test_entry_002_sell_retest_uses_latest_lh(down):
    (c,) = by_source(down.res, HL, created=51)
    assert c.pivot.label is StructureLabel.LH and c.side is Side.SELL
    assert (c.zone_low, c.zone_high) == pytest.approx((102.5 - H, 102.5 + H))


def test_entry_003_trendline_zone_follows_the_line_on_real_bars(up):
    (c,) = by_source(up.res, TL, created=51)
    active = up.tl.state_at(up.close_time(51)).active_bull
    assert c.line.trendline_id == active.trendline_id == c.filter_line_id
    assert c.reference_key == (active.trendline_id, str(active.version), c.leg.leg_id)
    # value(i) = 97 + 0.125 * (i - 45)
    assert c.zone_at(52) == pytest.approx((97.875 - H, 97.875 + H))
    assert (c.zone_low, c.zone_high) == pytest.approx(c.zone_at(52))
    assert c.zone_at(60) == pytest.approx((98.875 - H, 98.875 + H))


def test_trend_005_no_candidate_without_an_active_line(up):
    for bar in (48, 49, 50):  # Dow UP, H4 UP, but only the INACTIVE v1 line / a candidate
        rec = up.res.bar_records[bar]
        assert rec.side is Side.BUY and not rec.eligible
        assert rec.reasons == ("trend_filter:no_active_BULL_line",)
        assert up.tl.state_at(up.close_time(bar)).active_bull is None
    assert up.tl.state_at(up.close_time(50)).candidate_bull is not None  # never used


def test_ent_02_03_correction_zone_exists_far_from_the_line(up):
    c = next(c for c in by_source(up.res, CZ, created=51) if c.fraction == "1/3")
    tl = by_source(up.res, TL, created=51)[0]
    # 1/3 zone [104.4, 105] vs trendline zone [97.275, 98.475]: 5.925 points apart
    assert c.zone_low - tl.zone_at(52)[1] == pytest.approx(104.4 - 98.475)
    assert c.zone_at(52) == c.zone_at(60) == (c.zone_low, c.zone_high)  # fixed zone


def test_ent_05_sources_are_independent(up):
    bar57 = [c.source.value for c in up.res.candidates if c.created_bar_index == 57]
    assert bar57 == [HL]  # a retest alone


def test_entry_013_one_candidate_per_reference_and_leg(up):
    # bar 54: new leg L2 -> H2; the same line v2 and the same HL (L2) get new candidates
    bar54 = [c.source.value for c in up.res.candidates if c.created_bar_index == 54]
    assert bar54 == [TL, CZ, CZ, CZ, HL]
    (tl_old,) = by_source(up.res, TL, created=51)
    (tl_new,) = by_source(up.res, TL, created=54)
    assert tl_new.line.trendline_id == tl_old.line.trendline_id
    assert tl_new.leg.leg_id != tl_old.leg.leg_id and tl_new.candidate_id != tl_old.candidate_id
    # value(55) = 97 + 0.125 * 10 = 98.25; new h/ATR/spread frozen at bar 54
    assert (tl_new.zone_low, tl_new.zone_high) == pytest.approx((98.25 - H, 98.25 + H))
    (hl_old,) = by_source(up.res, HL, created=51)
    (hl_new,) = by_source(up.res, HL, created=54)
    assert hl_new.pivot.swing_id == hl_old.pivot.swing_id == swing_at(up, 49).swing_id
    assert hl_new.reference_key == (hl_old.pivot.swing_id, hl_new.leg.leg_id)
    # never re-created inside the same leg
    rec55 = dict(up.res.bar_records[55].source_reasons)
    assert rec55 == {
        TL: ("reference_already_used",),
        CZ: ("reference_already_used",),
        HL: ("reference_already_used",),
    }
    keys = [(c.side, c.source, c.reference_key) for c in up.res.candidates]
    assert len(keys) == len(set(keys))
    assert len({c.candidate_id for c in up.res.candidates}) == len(up.res.candidates)


def test_entry_005_superseded_line_invalidates_and_new_line_creates():
    r = entry_run(scenario_s(), h4_case())
    v3 = r.tl.state_at(r.close_time(58)).active_bull
    ended = [c for c in r.res.candidates if c.created_bar_index < 58 and c.ended_bar_index == 58]
    # leg-2 trendline + corrections and the L3 retest, all built on the superseded line v2
    assert sorted(c.source.value for c in ended) == [CZ, CZ, CZ, HL, TL]
    assert all(c.end_reasons == (EndReason.TRENDLINE_FILTER_INVALID.value,) for c in ended)
    assert all(c.filter_line_id != v3.trendline_id for c in ended)
    (new_tl,) = by_source(r.res, TL, created=58)
    assert new_tl.line.trendline_id == v3.trendline_id and new_tl.line.version == v3.version
    # v3 through L2 (49, 97.5) and L3 (55, 103): value(59) = 97.5 + 5.5/6 * 10
    assert new_tl.zone_at(59) == pytest.approx((97.5 + 55 / 6 - H, 97.5 + 55 / 6 + H))


def test_entry_005_protected_break_cancels_on_the_break_bar(up):
    leg3 = by_source(up.res, CZ, created=60)
    assert leg3
    for c in leg3:
        assert c.ended_bar_index == 61 and c.ended_at == up.close_time(61)
        assert EndReason.PROTECTED_BROKEN.value in c.end_reasons
        assert EndReason.ALIGNMENT_LOST.value in c.end_reasons
        assert c.at(up.close_time(60)).is_active


def test_dow_19_entry_001_shallow_pullback_keeps_trend_and_candidates_just_expire():
    r = entry_run(scenario_w(), h4_case())
    created = 12 + PAD  # H2 confirmed on case bar 12
    cz = {c.fraction: c for c in by_source(r.res, CZ, created=created)}
    assert (cz["1/3"].zone_low, cz["1/3"].zone_high) == pytest.approx((106.4, 107.0))
    assert (cz["2/3"].zone_low, cz["2/3"].zone_high) == pytest.approx((103.0, 103.6))
    for bar in range(created, created + 13):  # Dow is not touched by a shallow correction
        assert r.dow.structure_at(r.close_time(bar)).trend_state is TrendState.UP
    for c in cz.values():
        assert c.status is CandidateStatus.EXPIRED
        assert c.end_reasons == (EndReason.EXPIRED.value,)


def test_entry_005_expiry_counts_twelve_real_bars_across_a_weekend():
    pad = 93  # creation on case bar 12 = padded bar 105 = Friday; expiry on Monday
    r = entry_run(scenario_w(pad=pad), h4_case(extra=H4_EXTRA * 2))
    created = 12 + pad
    for c in by_source(r.res, CZ, created=created):
        assert c.expiry_bar_index == created + 12
        assert c.ended_bar_index == created + 12 and c.status is CandidateStatus.EXPIRED
        assert c.ended_at == r.close_time(created + 12)
        assert c.ended_at - c.created_at > pd.Timedelta(hours=48)  # weekend not counted
        assert c.at(r.close_time(created + 11)).is_active


def test_swing_022_no_candidate_during_warm_up():
    r = entry_run(scenario_e(warmup=60), h4_case())
    assert r.res.candidates and min(c.created_bar_index for c in r.res.candidates) == 59
    assert "h1_not_ready:WARMING_UP" in r.res.bar_records[51].reasons


def test_swing_023_long_unclassified_gap_cancels_at_the_gap_end():
    # 4 missing grid slots after padded bar 55 -> 5 h between open times > 3 h limit
    case = scenario_e()
    case = dataclasses.replace(case, skip=(56, 57, 58, 59))
    r = entry_run(case, h4_case(), detect_gaps=True)
    gap = next(g for g in r.swing.gaps if g.is_long)
    assert gap.gap_end == r.case.times()[56]
    for c in r.res.candidates:
        if c.created_bar_index <= 55 and c.ended_bar_index == 56:
            assert c.end_reasons == (EndReason.DATA_GAP.value,)
            assert c.ended_at == gap.gap_end < r.close_time(56)
    assert any(EndReason.DATA_GAP.value in c.end_reasons for c in r.res.candidates)


def test_swing_023_short_gap_does_not_cancel():
    case = dataclasses.replace(scenario_e(), skip=(56, 57))  # 3 h between open times: not long
    r = entry_run(case, h4_case(), detect_gaps=True)
    assert not any(g.is_long for g in r.swing.gaps)
    assert not any(EndReason.DATA_GAP.value in c.end_reasons for c in r.res.candidates)


# -- C. Life cycle, events, determinism, no repaint ------------------------------------------


def test_three_sources_coexist_at_bar_51(up):
    st = up.res.state_at(up.close_time(51))
    assert [c.source for c in st.active] == [
        EntrySource.TRENDLINE_INTERACTION,
        EntrySource.CORRECTION_ZONE,
        EntrySource.CORRECTION_ZONE,
        EntrySource.CORRECTION_ZONE,
        EntrySource.HL_LH_RETEST,
    ]
    assert st.eligible and st.side is Side.BUY and st.half_width == pytest.approx(H)
    assert st.alerts_enabled is False and up.res.alerts_enabled is False


def test_every_end_has_one_logged_event_with_reasons(up):
    for c in up.res.candidates:
        events = up.res.events_for(c.candidate_id)
        assert events[0].kind is EntryEventKind.CANDIDATE_CREATED
        assert events[0].event_time == c.created_at
        if c.status is CandidateStatus.ACTIVE:
            assert len(events) == 1
        else:
            assert len(events) == 2 and events[1].reason_codes == c.end_reasons
            assert events[1].event_time == c.ended_at


def test_ids_and_outputs_are_deterministic_across_runs():
    a, b = up_run(), up_run()
    assert [c.to_dict() for c in a.res.candidates] == [c.to_dict() for c in b.res.candidates]
    assert a.res.events == b.res.events and a.res.bar_records == b.res.bar_records


@pytest.mark.parametrize("cut", [50, 51, 52, 54, 55, 57, 58, 60, 61, 62, 69])
def test_eng_31_truncated_run_equals_state_at_no_repaint(up, cut):
    trunc = entry_run(up.case.truncated(cut), h4_case())
    t = up.close_time(cut - 1)
    full = up.res.state_at(t)
    assert [c.to_dict() for c in trunc.res.candidates] == [c.to_dict() for c in full.candidates]
    assert trunc.res.events == full.events
    assert trunc.res.bar_records == up.res.bar_records[:cut]
    assert trunc.res.state.active == full.active


def test_state_at_never_shows_the_future(up):
    with pytest.raises(ValueError):
        up.res.state_at(up.res.observed_until + pd.Timedelta(hours=1))
    st = up.res.state_at(up.close_time(53))
    assert all(c.created_at <= st.as_of for c in st.candidates)
    assert all(e.event_time <= st.as_of for e in st.events)
    assert all(c.status is CandidateStatus.ACTIVE for c in st.active)


def test_structure_views_cache_equals_direct_structure_at(up):
    for r in (up, entry_run(scenario_s(), h4_case())):
        views = _StructureViews(r.dow)
        for i in range(r.res.bars_processed):
            t = r.close_time(i)
            cached, direct = views.at(i, t), r.dow.structure_at(t)
            assert cached.latest_impulse == direct.latest_impulse
            assert cached.labeled_swings == direct.labeled_swings
            assert cached.active_protection == direct.active_protection


def test_gen_02_other_symbol_and_tick_size():
    case = scenario_e(symbol="XAGUSD")
    r = entry_run(case, h4_case(symbol="XAGUSD"), spec=make_spec(symbol="XAGUSD"))
    assert r.res.candidates and {c.symbol for c in r.res.candidates} == {"XAGUSD"}


# -- D. Fail closed on bad input ---------------------------------------------------------------


def test_mismatching_inputs_block_the_run(up):
    from entry_fixtures import SETTINGS
    from gold_forecast.strategy.entry import analyze_entries

    def run(**over):
        args = {
            "series": up.series,
            "swing": up.swing,
            "dow": up.dow,
            "trendlines": up.tl,
            "h4_dow": up.h4,
            "spec": up.spec,
        }
        args.update(over)
        return analyze_entries(**args, settings=SETTINGS)

    assert run(spec=make_spec(symbol="EURUSD")).reasons[0].startswith("symbol_mismatch")
    assert run(spec=make_spec(tick_size=0.1)).reasons[0].startswith("tick_size_mismatch")
    assert run(h4_dow=up.dow).reasons == ("h4_dow_not_h4:H1",)
    assert run(trendlines=entry_run(up.case.truncated(60), h4_case()).tl).is_blocked
    blocked = dataclasses.replace(up.tl, status=up.tl.status.__class__.BLOCKED)
    res = run(trendlines=blocked)
    assert res.is_blocked and "trendlines_blocked" in res.reasons and res.candidates == ()
    assert res.state.status is EntryStatus.BLOCKED and res.state.active == ()
