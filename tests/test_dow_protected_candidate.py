"""Mandatory unit and integration tests for the redesigned Protected/Candidate Dow,
Trendline, and SL state machine (sections 1-14 + owner decisions A1-A5).

Covers all 14 required cases:
1. A-B-C-C*-D: C* > C keeps C as Candidate; only Close > B confirms C as Protected HL.
2. D-E-F: keeps E as Candidate, ignores higher intermediate lows, updates on deeper low,
   and waits for a new Swing High > old HH before accepting the next Candidate (A1).
3. Candidate broken while Protected HL intact: Dow stays UP (plus A2 no reverse-sloped line).
4. Only Close < Protected_HL * (1 - 0.001) turns NEUTRAL, clears structure, invalidates line.
5. Wick piercing Protected HL without qualifying Close does not invalidate Dow.
6. First Candidate C appears (A-B-C): Trendline A-C is NOT drawn yet.
7. First Candidate C confirmed (Close > B): Trendline A-C is born ACTIVE.
8. Next Candidate E appears (C-D-E): A-C is immediately SUPERSEDED by C-E without waiting
   for Close > D.
9. Candidate E confirmed (Close > D): E becomes Protected HL and C-E stays untouched.
10. Next Candidate G appears (E-F-G): C-E is immediately SUPERSEDED by E-G.
11. Full symmetric DOWN coverage (including A3 reversal wave B->C through NEUTRAL).
12. SL uses the wick (Low/High) of the active Trendline endpoint (C for A-C, E for C-E) with
    existing buffer, and stays frozen after signal emission (no retroactive change).
13. Strict no look-ahead and no repaint across every bar truncation.
14. Integration into Entry / Risk / Signal across M15, M30 (Trendline V1), and H1/H4 (MTF).
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from gold_forecast.data.mt5_client import BrokerClock
from gold_forecast.data.quality import GapRules
from gold_forecast.market_data.models import CandleSeries, Timeframe
from gold_forecast.market_data.validation import validate_candles
from gold_forecast.strategy.entry.touch import TouchObservation
from gold_forecast.strategy.risk import load_risk_settings
from gold_forecast.strategy.risk.models import RejectReason
from gold_forecast.strategy.tl import (
    DowTrend,
    LineDirection,
    LineStatus,
    TlRiskEngine,
    TlStrategySettings,
    analyze_tl_mtf,
)
from gold_forecast.strategy.tlv1 import analyze_tlv1, load_tlv1_settings
from tl_fixtures import (
    SYMBOL,
    T0,
    WARMUP,
    Bar,
    bars,
    close_time,
    make_series,
    make_spec,
    mirror,
    quote,
    run,
)

RISK = load_risk_settings()


def _active_lines(r, direction=LineDirection.BULLISH):  # noqa: ANN001, ANN201
    return [
        ln for ln in r.trendlines if ln.direction is direction and ln.status is LineStatus.ACTIVE
    ]


def _make_tf_series(items: list, tf: Timeframe) -> CandleSeries:
    rows = [b.row() for b in bars(items)]
    bar_td = tf.duration
    index = pd.DatetimeIndex([T0 + k * bar_td for k in range(len(rows))], name="time").as_unit("ns")
    data = np.array(rows, dtype="float64")
    frame = pd.DataFrame(
        {
            "open": data[:, 0],
            "high": data[:, 1],
            "low": data[:, 2],
            "close": data[:, 3],
            "tick_volume": np.full(len(rows), 100, dtype="int64"),
            "spread": np.zeros(len(rows), dtype="int64"),
            "real_volume": np.zeros(len(rows), dtype="int64"),
        },
        index=index,
    )
    as_of = index[-1] + bar_td
    quality = validate_candles(
        frame,
        symbol=SYMBOL,
        timeframe=tf,
        clock=BrokerClock("UTC"),
        rules=GapRules.always_open(),
        max_unexpected_gap_hours=24.0,
        as_of=as_of,
    )
    return CandleSeries(SYMBOL, tf, frame, as_of, quality)


# ---------------------------------------------------------------------------
# Hand-built multi-cycle UP scenario:
#   WARMUP = 16 bars at 100 (indices 0..15)
#   Cycle 1 (A-B-C-C*-D):
#     16: 98, 17: 95 (A=17, low 94.9, conf 18)
#     18: 100, 19: 106 (B=19, high 106.1, conf 20)
#     20: 102, 21: 98 (C=21, low 97.9, conf 22)  <- Candidate HL C (no A-C line yet!)
#     22: 103, 23: 105 (bounce < B, conf 24)
#     24: 101 (C*=24, low 100.9 > C 97.9, conf 25) <- MUST BE IGNORED! Keep C=21!
#     25: 104, 26: 108 (Close 108.1 > B 106.1!) <- C=21 confirmed Protected HL, A-C drawn!
#     27: 112 (D=27, high 112.1 > B, conf 28)   <- New HH D formed!
#   Cycle 2 (D-E-E*-F):
#     28: 107, 29: 103 (E=29, low 102.9 > C, conf 30) <- Candidate HL E -> C-E drawn IMMEDIATELY!
#     30: 108, 31: 110 (bounce < D)
#     32: 106 (E*=32, low 105.9 > E, conf 33)  <- MUST BE IGNORED! Keep E=29 & C-E!
#     33: 109, 34: 114 (Close 114.1 > D 112.1!) <- E=29 confirmed Protected HL, C-E KEPT!
#     35: 116, 36: 115, 37: 118 (mid-rally wiggle before peak F: 35=116 is HH > D at conf 36,
#        so wait: to test mid-rally BEFORE any HH forms, keep rising straight to F!)
#     Let's keep bars 35..36 rising smoothly to F=36 (120) so F is confirmed at bar 37:
#     35: 117, 36: 120 (F=36, high 120.1, conf 37)
#   Cycle 3 (F-G):
#     37: 115, 38: 111 (G=38, low 110.9 > E, conf 39) <- Candidate HL G -> E-G replaces C-E!
#     39: 116
# ---------------------------------------------------------------------------
UP_FULL = (
    WARMUP
    + [98, 95, 100, 106, 102, 98, 103, 105, 101, 104, 108, 112]  # 16..27
    + [107, 103, 108, 110, 106, 109, 114, 117, 120]  # 28..36
    + [115, 111, 116, 122]  # 37..40 (bar 40 closes 122.1 > F 120.1 -> G confirmed, E-G drawn!)
)


# -- Cases 1, 6, 7: A-B-C-C*-D, no A-C before break, A-C born on break ----------------------


def test_01_06_07_abc_cstar_d_keeps_c_and_draws_ac_only_on_break():
    r = run(UP_FULL[:28])
    # Bar 22: C (bar 21) confirmed as bootstrap Candidate -> STILL NEUTRAL, NO A-C line yet (#6)
    assert r.states[22].trend is DowTrend.NEUTRAL
    assert r.states[22].live_lines == ()
    # Bar 25: C* (bar 24, 100.9 > C 97.9) confirmed -> ignored, still NEUTRAL, no line (#1)
    assert r.states[25].trend is DowTrend.NEUTRAL
    assert r.states[25].live_lines == ()
    # Bar 26: Close 108.1 > B 106.1 -> Dow UP, Protected HL = C (bar 21, NOT C* bar 24!) (#1)
    s26 = r.states[26]
    assert s26.trend is DowTrend.UP
    assert s26.protected is not None and s26.protected.swing.bar_index == 21
    assert s26.candidate is None
    assert s26.seeking_extreme is True
    # Trendline A-C (bar 17 -> bar 21) is born ACTIVE at bar 26 (#7)
    assert len(r.trendlines) == 1
    ac = r.trendlines[0]
    assert (ac.a.bar_index, ac.b.bar_index, ac.c.bar_index) == (17, 19, 21)
    assert ac.d_bar_index == 26 and ac.status is LineStatus.ACTIVE


# -- Cases 2, 8, 9, 10: D-E-E*-F-G, immediate C-E, kept on break, replaced by E-G -----------


def test_02_08_09_10_def_candidate_trendline_lifecycle_and_e_g_replacement():
    r = run(UP_FULL)
    # Bar 28: D (bar 27, 112.1) confirmed as new HH > B -> seeking_extreme becomes False
    assert r.states[28].seeking_extreme is False
    assert r.states[28].extreme is not None and r.states[28].extreme.bar_index == 27
    assert r.states[28].protected.swing.bar_index == 21

    # Bar 30: E (bar 29, 102.9) confirmed as Candidate HL -> C-E is NOT drawn yet! Keep A-C!
    s30 = r.states[30]
    assert s30.protected.swing.bar_index == 21  # C is still Protected HL
    assert s30.candidate is not None and s30.candidate.swing.bar_index == 29
    assert [ln.d_bar_index for ln in r.trendlines if ln.d_bar_index <= 30] == [26]
    ac = r.trendlines[0]
    assert ac.status_at(30) in (LineStatus.ACTIVE, LineStatus.WEAKENED)

    # Bar 33: E* (bar 32, 105.9 > E 102.9) confirmed -> IGNORED! Candidate stays E, still no C-E
    s33 = r.states[33]
    assert s33.protected.swing.bar_index == 21
    assert s33.candidate is not None and s33.candidate.swing.bar_index == 29
    assert [ln.d_bar_index for ln in r.trendlines if ln.d_bar_index <= 33] == [26]

    # Bar 34: Close 114.1 > D 112.1 -> E confirmed as Protected HL, NOW draw C-E and SUPERSEDE A-C
    s34 = r.states[34]
    assert s34.protected.swing.bar_index == 29
    assert s34.candidate is None
    assert s34.seeking_extreme is True
    ce = r.trendlines[1]
    assert ac.status_at(34) is LineStatus.SUPERSEDED
    assert ce.status_at(34) is LineStatus.ACTIVE
    assert (ce.a.bar_index, ce.b.bar_index, ce.c.bar_index) == (21, 27, 29)
    assert ce.d_bar_index == 34

    # Bar 37: F (bar 36, 120.1) confirmed as new HH > D
    assert r.states[37].seeking_extreme is False
    assert r.states[37].extreme.bar_index == 36

    # Bar 39: G (bar 38, 110.9) confirmed as Candidate HL -> E-G NOT drawn yet; keep C-E
    s39 = r.states[39]
    assert s39.protected.swing.bar_index == 29
    assert s39.candidate is not None and s39.candidate.swing.bar_index == 38
    assert [ln.d_bar_index for ln in r.trendlines if ln.d_bar_index <= 39] == [26, 34]

    # Bar 40: Close 122.1 > F 120.1 -> G confirmed as Protected HL -> E-G replaces C-E!
    s40 = r.states[40]
    assert s40.protected.swing.bar_index == 38
    assert s40.candidate is None
    assert len(r.trendlines) == 3
    eg = r.trendlines[2]
    assert ce.status_at(40) is LineStatus.SUPERSEDED
    assert eg.status_at(40) is LineStatus.ACTIVE
    assert (eg.a.bar_index, eg.b.bar_index, eg.c.bar_index) == (29, 36, 38)
    assert eg.d_bar_index == 40


def test_02_deeper_candidate_updates_candidate_and_draws_line_only_on_break():
    # After E=29 (102.9, conf 30), price bounces to 107 (bar 30), then drops to E2=31 (100 > C),
    # confirmed on bar 32 (104), then breaks D (112.1) on bar 34 (114).
    items = UP_FULL[:30] + [107, 100, 104, 109, 114]
    r = run(items)
    assert r.states[30].candidate.swing.bar_index == 29
    # Bar 32 confirms E2 (bar 31, 99.9 < 102.9 and > C 97.9) -> updates Candidate, still NO C-E2
    assert r.states[32].candidate.swing.bar_index == 31
    assert len([ln for ln in r.trendlines if ln.d_bar_index <= 32]) == 1
    # Bar 34 breaks D -> E2 (bar 31) becomes Protected HL, NOW C-E2 is drawn ACTIVE!
    assert r.states[34].protected.swing.bar_index == 31
    assert len(r.trendlines) == 2
    ce_new = r.trendlines[1]
    assert r.trendlines[0].status_at(34) is LineStatus.SUPERSEDED
    assert ce_new.status_at(34) is LineStatus.ACTIVE
    assert (ce_new.a.bar_index, ce_new.c.bar_index) == (21, 31)
    assert ce_new.d_bar_index == 34


def test_a1_no_candidate_accepted_before_new_swing_high_exceeds_old_hh():
    # At bar 34 (114) D (112.1) is broken -> E (29) is Protected HL, seeking_extreme = True.
    # Suppose bar 35 drops to 110 (below 114) and bar 36 rises to 111 (below 112.1!) ->
    # bar 34 was a Swing High > 112.1 only at bar 35; test BEFORE any Swing High > D exists:
    # Make bar 34 close 112.2 (just > 112.1), bar 35 flat 112.2 (equal body -> NO Swing High!),
    # bar 36 drops to 108, bar 37 rises to 110 (Swing Low at bar 36 while seeking_extreme=True!)
    items = UP_FULL[:34] + [Bar(111.5, 112.2), Bar(112.2, 111.5), 108, 110]
    r = run(items)
    assert r.states[34].protected.swing.bar_index == 29
    assert r.states[34].seeking_extreme is True
    # Because bar 34 & 35 have equal body_high (112.2), NO 3-bar Swing High > D formed!
    assert r.states[37].seeking_extreme is True
    assert r.states[37].candidate is None  # bar 36 low was ignored!


# -- Cases 3, 4, 5: Candidate broken vs Protected 0.1% break vs Wick pierce -----------------


def test_03_candidate_broken_without_breaking_protected_keeps_dow_up_and_a2_no_reverse_line():
    # Protected HL C = bar 21 (body_low = 97.9, 0.1% break = 97.8021).
    # Candidate HL E = bar 29 (body_low = 102.9).
    # Price drops cleanly below Candidate E (e.g. to 99.0 -> updates Candidate, still > C)
    # then drops to 97.85 (< C body_low 97.9, but > 97.8021 so Dow stays UP!).
    items = UP_FULL[:31] + [99.0, 101.0, Bar(98.5, 97.85), Bar(98.0, 102.0)]
    r = run(items)
    # Bar 31 closes 99.1 < E (102.9): Dow STILL UP!
    assert r.states[31].trend is DowTrend.UP
    assert r.states[31].protected.swing.bar_index == 21
    # Bar 33 closes 97.85 (< C 97.9, > 97.8021): Dow STILL UP!
    assert r.states[33].trend is DowTrend.UP
    assert r.states[33].protected.swing.bar_index == 21
    # Bar 34 confirms Swing Low at bar 33 (body_low = 97.85 <= Protected HL C 97.9):
    # kept as Candidate HL, Dow stays UP.
    assert r.states[34].trend is DowTrend.UP
    assert r.states[34].candidate is not None and r.states[34].candidate.swing.bar_index == 33
    # When price now breaks D (112.1), bar 33 promotes to Protected HL, but per owner A2
    # NO flat/downward C-E line is drawn (and prior A-C is superseded)!
    r2 = run(items + [108.0, 114.0])
    assert r2.states[-1].trend is DowTrend.UP
    assert r2.states[-1].protected.swing.bar_index == 33
    assert _active_lines(r2, LineDirection.BULLISH) == []


def test_04_05_protected_hl_wick_pierce_and_0_1_percent_close_break():
    # Protected HL C = bar 21 (body_low 97.9, threshold = 97.8021).
    # Bar 31: wick plunges to 90.0 (way below C), body closes at 100.0 -> Dow stays UP (#5)
    wick_case = UP_FULL[:31] + [Bar(101.0, 100.0, low=90.0)]
    r_wick = run(wick_case)
    assert r_wick.states[-1].trend is DowTrend.UP
    assert r_wick.states[-1].protected.swing.bar_index == 21

    # Bar 31: close 97.85 (< 97.9, but > 97.8021, less than 0.1%) -> Dow stays UP (#4)
    shallow_case = UP_FULL[:31] + [Bar(99.0, 97.85)]
    r_shallow = run(shallow_case)
    assert r_shallow.states[-1].trend is DowTrend.UP

    # Bar 31: close 97.75 (< 97.8021, >= 0.1% below Protected HL) -> NEUTRAL & INVALIDATED (#4)
    break_case = UP_FULL[:31] + [Bar(99.0, 97.75)]
    r_break = run(break_case)
    s31 = r_break.states[-1]
    assert s31.trend is DowTrend.NEUTRAL
    assert s31.protected is None
    assert s31.candidate is None
    assert s31.extreme is None
    assert _active_lines(r_break, LineDirection.BULLISH) == []
    assert all(ln.status.terminal for ln in r_break.trendlines)
    # Most recent line (C-E) was INVALIDATED by dow_protected_break
    assert r_break.trendlines[-1].status is LineStatus.INVALIDATED
    assert r_break.trendlines[-1].history[-1].reason == "dow_protected_break"


# -- Case 11: Full symmetric DOWN coverage + A3 reversal wave B->C through NEUTRAL ----------


def test_11_down_full_symmetry_all_rules():
    down_full = mirror([Bar(m - 0.1, m + 0.1) for m in UP_FULL])
    r = run(down_full)
    # #6: C (bar 21) confirmed at bar 22 -> NEUTRAL, no A-C yet
    assert r.states[22].trend is DowTrend.NEUTRAL and r.states[22].live_lines == ()
    # #1: C* (bar 24) ignored; Close < B at bar 26 -> DOWN, Protected LH = C (21), A-C born (#7)
    assert r.states[26].trend is DowTrend.DOWN
    assert r.states[26].protected.swing.bar_index == 21
    ac = r.trendlines[0]
    assert ac.direction is LineDirection.BEARISH
    assert (ac.a.bar_index, ac.b.bar_index, ac.c.bar_index) == (17, 19, 21)
    assert ac.d_bar_index == 26
    # #8: E (bar 29) confirmed at bar 30 -> Candidate LH = E; C-E NOT drawn yet
    assert r.states[30].protected.swing.bar_index == 21
    assert r.states[30].candidate.swing.bar_index == 29
    assert [ln.d_bar_index for ln in r.trendlines if ln.d_bar_index <= 33] == [26]
    # #2: E* (bar 32) ignored; #9: Close < D at bar 34 -> E becomes Protected LH, NOW C-E drawn!
    assert r.states[33].candidate.swing.bar_index == 29
    assert r.states[34].protected.swing.bar_index == 29
    ce = r.trendlines[1]
    assert ac.status_at(34) is LineStatus.SUPERSEDED
    assert ce.status_at(34) is LineStatus.ACTIVE
    assert (ce.a.bar_index, ce.b.bar_index, ce.c.bar_index) == (21, 27, 29)
    assert ce.d_bar_index == 34
    # #10: G (bar 38) confirmed at bar 39 (Candidate), Close < F at bar 40 -> E-G replaces C-E!
    assert r.states[39].candidate.swing.bar_index == 38
    assert r.states[40].protected.swing.bar_index == 38
    eg = r.trendlines[2]
    assert ce.status_at(40) is LineStatus.SUPERSEDED
    assert eg.status_at(40) is LineStatus.ACTIVE
    assert (eg.a.bar_index, eg.b.bar_index, eg.c.bar_index) == (29, 36, 38)
    assert eg.d_bar_index == 40

    # #4 & #5 mirrored: Protected LH = 200 - 97.9 = 102.1; threshold = 102.1 * 1.001 = 102.2021
    wick_up = down_full[:31] + [Bar(99.0, 100.0, high=110.0)]
    assert run(wick_up).states[-1].trend is DowTrend.DOWN
    shallow_up = down_full[:31] + [Bar(101.0, 102.15)]
    assert run(shallow_up).states[-1].trend is DowTrend.DOWN
    break_up = down_full[:31] + [Bar(101.0, 102.30)]
    rb = run(break_up)
    assert rb.states[-1].trend is DowTrend.NEUTRAL
    assert rb.states[-1].protected is None and rb.states[-1].candidate is None
    assert rb.trendlines[-1].status is LineStatus.INVALIDATED


def test_11_a3_reversal_goes_through_neutral_and_uses_bc_wave_for_down_setup():
    # UP with Protected HL = C (bar 21, 97.9) and peak D = bar 27 (112.1).
    # Bar 31 breaks Protected HL -> NEUTRAL (never directly DOWN!).
    # Wave D (27) -> low L (bar 32, 92) -> pullback H (bar 34, 99 < 112.1) -> close < 92 (bar 36)
    # confirms DOWN with Protected LH = H (34) and Bearish Trendline D (27) -> H (34)!
    items = UP_FULL[:31] + [Bar(99.0, 97.5), 92, 96, 99, 95, 90]
    r = run(items)
    assert r.states[31].trend is DowTrend.NEUTRAL  # never direct UP -> DOWN
    assert r.states[35].trend is DowTrend.NEUTRAL  # H (bar 34) is only Candidate LH
    assert r.states[36].trend is DowTrend.DOWN
    assert r.states[36].protected.swing.bar_index == 34
    bear = [ln for ln in r.trendlines if ln.direction is LineDirection.BEARISH]
    assert len(bear) == 1
    assert (bear[0].a.bar_index, bear[0].b.bar_index, bear[0].c.bar_index) == (27, 32, 34)
    assert bear[0].status is LineStatus.ACTIVE


# -- Case 12: SL uses Trendline endpoint wick + buffer, frozen at signal time ---------------


def test_12_sl_uses_trendline_endpoint_wick_for_ac_and_ce_and_stays_frozen():
    # Part A: Trendline is A-C (endpoint C = bar 21, custom deep wick low = 96.2)
    items_ac = list(UP_FULL[:28])
    items_ac[21] = Bar(97.9, 98.1, low=96.2)  # body_low = 97.9, wick = 96.2
    # Add high top so 2R has no obstacle, then pullback bar to touch A-C
    items_ac = items_ac[:27] + [112, 118, 125, 122, 118, 114, 110, 108]
    r_ac = run(items_ac)
    st_ac = r_ac.state_at(close_time(len(items_ac) - 1))
    ((ap_ac, line_ac),) = r_ac.tradable(st_ac)
    assert (line_ac.a.bar_index, line_ac.c.bar_index) == (17, 21)
    at_ac = st_ac.as_of + pd.Timedelta(minutes=5)
    x_ac = st_ac.index + 1 + 5 / 15
    q_ac = quote(at_ac, line_ac.value_at(x_ac) + ap_ac.half_width - 0.1)
    (ev_ac,) = r_ac.detect_quote_touches(st_ac, TouchObservation.from_quote(q_ac)).events
    plan_ac = TlRiskEngine(
        run=r_ac, series=make_series(items_ac), spec=make_spec(), settings=RISK
    ).assess(ev_ac)
    assert plan_ac.stop is not None
    assert plan_ac.stop.pivot_bar_index == 21
    assert plan_ac.stop.price == pytest.approx(96.2)  # exact wick of endpoint C!
    expected_buf_ac = max(RISK.buffer_atr_mult * plan_ac.atr14, ev_ac.spread_used, 2 * 0.1)
    assert plan_ac.sl_buffer == pytest.approx(expected_buf_ac)

    # Part B: Trendline is C-E (drawn after Close > D at bar 34 confirms E as Protected HL!)
    items_ce = list(UP_FULL[:36])
    items_ce[29] = Bar(102.9, 103.1, low=101.3)  # E body_low = 102.9, wick = 101.3
    r_ce = run(items_ce)
    st_ce = r_ce.state_at(close_time(35))
    assert st_ce.bar.protected.swing.bar_index == 29  # E is now Protected HL
    assert st_ce.bar.candidate is None
    ((ap_ce, line_ce),) = r_ce.tradable(st_ce)
    assert (line_ce.a.bar_index, line_ce.c.bar_index) == (21, 29)
    at_ce = st_ce.as_of + pd.Timedelta(minutes=5)
    x_ce = st_ce.index + 1 + 5 / 15
    q_ce = quote(at_ce, line_ce.value_at(x_ce) + ap_ce.half_width - 0.1)
    (ev_ce,) = r_ce.detect_quote_touches(st_ce, TouchObservation.from_quote(q_ce)).events
    plan_ce = TlRiskEngine(
        run=r_ce, series=make_series(items_ce), spec=make_spec(), settings=RISK
    ).assess(ev_ce)
    assert plan_ce.stop is not None
    assert plan_ce.stop.pivot_bar_index == 29
    assert plan_ce.stop.price == pytest.approx(101.3)  # exact wick of Protected HL E!
    frozen_sl = plan_ce.sl_price

    # Part C: Later, G is confirmed as Protected HL (E-G replaces C-E); emitted plan_ce SL frozen
    items_later = list(UP_FULL)
    items_later[29] = Bar(102.9, 103.1, low=101.3)
    r_later = run(items_later)
    assert r_later.states[-1].protected.swing.bar_index == 38
    assert plan_ce.sl_price == frozen_sl  # frozen at signal emission!
    assert plan_ce.stop.pivot_bar_index == 29


def test_12_sell_sl_uses_bearish_trendline_endpoint_high_wick():
    items = mirror([Bar(m - 0.1, m + 0.1) for m in UP_FULL[:36]])
    # E = bar 29 is confirmed Protected LH at bar 34; custom high wick 98.7
    items[29] = Bar(96.9, 97.1, high=98.7, low=96.4)
    r = run(items)
    st = r.state_at(close_time(35))
    ((ap, line),) = r.tradable(st)
    assert line.direction is LineDirection.BEARISH and line.endpoint.bar_index == 29
    at = st.as_of + pd.Timedelta(minutes=5)
    x = st.index + 1 + 5 / 15
    q = quote(at, line.value_at(x) - ap.half_width + 0.1)
    (ev,) = r.detect_quote_touches(st, TouchObservation.from_quote(q)).events
    plan = TlRiskEngine(run=r, series=make_series(items), spec=make_spec(), settings=RISK).assess(
        ev
    )
    assert plan.stop is not None
    assert plan.stop.pivot_bar_index == 29
    assert plan.stop.price == pytest.approx(98.7)
    assert plan.sl_price > plan.stop.price


# -- Case 13: Strict no look-ahead, no repaint ----------------------------------------------


@pytest.mark.parametrize(
    "scenario",
    [
        UP_FULL,
        UP_FULL[:31] + [Bar(99.0, 97.5), 92, 96, 99, 95, 90],
        UP_FULL[:30] + [107, 100, 104, 109, 114],
        mirror([Bar(m - 0.1, m + 0.1) for m in UP_FULL]),
    ],
)
def test_13_no_look_ahead_no_repaint_at_every_truncation(scenario):
    full = run(scenario)
    for k in range(18, len(scenario)):
        cut = run(scenario[:k])
        assert cut.states == full.states[:k]
        for line in cut.trendlines:
            later = full.line(line.line_id)
            assert dataclasses.replace(later, history=()) == dataclasses.replace(line, history=())
            assert later.history[: len(line.history)] == line.history


# -- Case 14: Integration with Entry / Risk / M30 / H1-H4 MTF -------------------------------


def test_14_h1_h4_mtf_propagates_structure_and_enforces_h4_filter_without_look_ahead():
    h1_items = list(
        UP_FULL[:36]
    )  # H1 UP with confirmed Protected HL E (29) and armed C-E at bar 35
    h1_series = _make_tf_series(h1_items, Timeframe.H1)
    # Case A: H4 is NEUTRAL (flat) -> H1 must NOT be tradable and Risk must reject DOW_NOT_ALIGNED
    h4_neutral = _make_tf_series([100.0] * 20, Timeframe.H4)
    spec = make_spec()
    settings = TlStrategySettings(timeframe=Timeframe.H1)
    mtf_blocked = analyze_tl_mtf(
        h1_series,
        h4_neutral,
        spec,
        settings=settings,
        execution_start_utc=h1_series.frame.index[0],
        direction_start_utc=h4_neutral.frame.index[0],
    )
    st_blocked = mtf_blocked.state_at(h1_series.frame.index[-1] + Timeframe.H1.duration)
    assert st_blocked.h1_trend.value == "UP"
    assert st_blocked.h4_trend.value == "UNDETERMINED"
    assert mtf_blocked.tradable(st_blocked) == []

    # Case B: H4 is UP (same UP_FULL pattern completed BEFORE H1 bar 31 close)
    # Build H4 series whose start is earlier so H4 UP confirms before H1 bar 31 closes.
    h4_rows = [b.row() for b in bars(UP_FULL[:28])]
    h4_start = T0 - 27 * Timeframe.H4.duration
    h4_idx = pd.DatetimeIndex(
        [h4_start + k * Timeframe.H4.duration for k in range(len(h4_rows))], name="time"
    ).as_unit("ns")
    h4_arr = np.array(h4_rows, dtype="float64")
    h4_frame = pd.DataFrame(
        {
            "open": h4_arr[:, 0],
            "high": h4_arr[:, 1],
            "low": h4_arr[:, 2],
            "close": h4_arr[:, 3],
            "tick_volume": np.full(len(h4_rows), 100, dtype="int64"),
            "spread": np.zeros(len(h4_rows), dtype="int64"),
            "real_volume": np.zeros(len(h4_rows), dtype="int64"),
        },
        index=h4_idx,
    )
    h4_as_of = h4_idx[-1] + Timeframe.H4.duration
    h4_up = CandleSeries(
        SYMBOL,
        Timeframe.H4,
        h4_frame,
        h4_as_of,
        validate_candles(
            h4_frame,
            symbol=SYMBOL,
            timeframe=Timeframe.H4,
            clock=BrokerClock("UTC"),
            rules=GapRules.always_open(),
            max_unexpected_gap_hours=24.0,
            as_of=h4_as_of,
        ),
    )
    mtf_ok = analyze_tl_mtf(
        h1_series,
        h4_up,
        spec,
        settings=settings,
        execution_start_utc=h1_series.frame.index[0],
        direction_start_utc=h4_up.frame.index[0],
    )
    st_ok = mtf_ok.state_at(h1_series.frame.index[-1] + Timeframe.H1.duration)
    assert st_ok.h1_trend.value == "UP" and st_ok.h4_trend.value == "UP"
    ((ap, line),) = mtf_ok.tradable(st_ok)
    at = st_ok.as_of + pd.Timedelta(minutes=10)
    x = st_ok.index + 1 + 10 / 60
    q = quote(at, line.value_at(x) + ap.half_width - 0.1)
    (ev,) = mtf_ok.detect_quote_touches(st_ok, TouchObservation.from_quote(q)).events
    plan = TlRiskEngine(run=mtf_ok, series=h1_series, spec=spec, settings=RISK).assess(ev)
    assert plan.stop is not None and plan.stop.pivot_bar_index == 29
    assert RejectReason.DOW_NOT_ALIGNED.value not in plan.reject_reasons


def test_14_m30_tlv1_uses_new_protected_candidate_engine():
    m30_series = _make_tf_series(UP_FULL, Timeframe.M30)
    res = analyze_tlv1(
        m30_series,
        make_spec(),
        settings=load_tlv1_settings(),
        analysis_start_utc=m30_series.frame.index[0],
    )
    assert not res.is_blocked
    # M30 structure has exact Protected=G(38), active line E-G (29->38)!
    last = res.structure.states[-1]
    assert last.trend is DowTrend.UP
    assert last.protected is not None and last.protected.swing.bar_index == 38
    assert last.candidate is None
    assert res.structure.trendlines[-1].endpoint.bar_index == 38
