"""Trendline Strategy V2 end to end: unchanged Risk, Signal, paper run, restart, backtest.

No network: fake fetchers return hand series / quotes; Telegram is never built (notifier None).
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from gold_forecast.backtest import load_backtest_settings
from gold_forecast.backtest.trendline import run_tl_backtest
from gold_forecast.runtime.paper import CycleStatus, PaperRunner
from gold_forecast.runtime.tl_live import TlLiveAnalyzer
from gold_forecast.runtime.trendline_store import TrendlineStore, repaint_problems
from gold_forecast.signals import SignalStore, load_signal_settings
from gold_forecast.signals.models import SignalOutcome
from gold_forecast.strategy.dow.models import StructureLabel
from gold_forecast.strategy.entry.touch import ObservationKind, TouchObservation
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.risk.models import OpposingLevel, RiskStatus, StopSource, TargetRule
from gold_forecast.strategy.risk.pricing import CostModel
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.tl import DowTrend, LineStatus, TlRiskEngine
from gold_forecast.strategy.tl.risk import plan_zone_target
from gold_forecast.strategy.trendline.filters import Side
from tl_fixtures import (
    BASE,
    M15,
    SETTINGS,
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

pytestmark = pytest.mark.usefixtures("no_network")


def zone_scenario(top: float = 1400.0) -> list:
    """Old top ``top`` (bar 18) above an uptrend; line A (27) - C (34) born at D (37); the
    leg top 890 (bar 38) pulls back to the line by bar 42. ``top`` 1400 -> TP 1388.8, net
    R:R 3.41; ``top`` 1300 (and LH1 / B lowered to keep the structure) -> R:R 2.96."""
    lh1, b, d = (820, 860, 870) if top >= 1400 else (780, 840, 850)
    return WARMUP + [
        500, 900, top,  # 16..18: old top (resistance zone)
        1100, 700, 450,  # 19..21: L1 450
        600, lh1,  # 22..23: LH1 (pullback >= 0.382 of top -> L1)
        600, 440,  # 24..25: close below L1 -> L1 / LH1 confirmed
        420, 400,  # 26..27: bottom A 400
        550, 700, lh1 + 10,  # 28..30: close beyond LH1 * 1.001 -> A confirmed (turn)
        b,  # 31: B
        700, 600, 520,  # 32..34: C 520
        600, 700, d,  # 35..37: close beyond B -> HH B + HL C, line A-C (D = 37)
        890, 830, 765, 705, 668,  # 38..42: leg top 890, pullback toward the line
    ]  # fmt: skip


READY = zone_scenario()
LAST = len(READY) - 1  # 42
TOUCH_AT = close_time(LAST) + pd.Timedelta(minutes=7, seconds=30)  # x = 43.5
RISK = load_risk_settings()
SIGNAL = load_signal_settings().for_timeframe(M15)
LEVERAGE = load_leverage_settings()


class Manifest:
    """The two manifest fields the live analyzer reads."""

    def __init__(self, start: pd.Timestamp) -> None:
        self.analysis_start_utc = start

        class _S:
            value = "PASSED"

        self.atr_parity_status = _S()


def touch_quote(r, at=TOUCH_AT, offset=-0.2, last=LAST):  # noqa: ANN001, ANN201
    state = r.state_at(close_time(last))
    ((ap, line),) = r.tradable(state)
    x = last + 1 + (at - close_time(last)) / M15.duration
    return quote(at, line.value_at(x) + ap.half_width + offset)


def plan_for(items, last=LAST):  # noqa: ANN001, ANN201
    r = run(items)
    state = r.state_at(close_time(last))
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(touch_quote(r))).events
    engine = TlRiskEngine(run=r, series=make_series(items), spec=make_spec(), settings=RISK)
    return engine.assess(ev), ev


# -- unchanged Risk (DEC-STRAT-002 §7) ------------------------------------------------------


def test_risk_stop_is_below_the_wick_of_the_latest_hl_and_tp_at_the_old_resistance_zone():
    plan, ev = plan_for(READY)
    assert plan.status is RiskStatus.VALID, plan.reject_reasons
    assert plan.stop.source is StopSource.STRUCTURAL and plan.stop.pivot_bar_index == 34
    assert plan.stop.price == pytest.approx(519.4)  # wick of C (body low 519.9)
    buffer = max(RISK.buffer_atr_mult * plan.atr14, ev.spread_used, 2 * 0.1)
    assert plan.sl_buffer == pytest.approx(buffer)
    # TL2-026/027: nearest old confirmed high above the leg top 890.1 = the top 1400 (bar 18),
    # TP = its body 1400.1 - 0.10 * ATR14, rounded toward the entry
    assert plan.extension_level.pivot_bar_index == 18
    assert plan.extension_level.price == pytest.approx(1400.1)
    tp = 1400.1 - 0.10 * plan.atr14
    assert tp - 0.1 < plan.tp_price <= tp and plan.tp_rule.value == "TP_RESISTANCE_ZONE"
    assert plan.rr_net >= 3.0 and plan.obstacles == ()  # B / leg top below the zone: no obstacle
    assert plan.tp_2r_price is None and plan.tp_price < plan.tp_4r_price  # zone nearer than 4R
    assert plan.reference_candidate_id == ev.zone_id
    assert plan.setup_created_at == close_time(37)  # approach armed at the line's birth


def test_net_rr_below_3_at_the_zone_gives_no_signal():
    plan, _ = plan_for(zone_scenario(top=1300.0))  # TP 1289.5 -> net R:R 2.96
    assert plan.status is RiskStatus.REJECTED
    assert plan.reject_reasons == ("net_rr_below_min",) and 2.5 < plan.rr_net < 3.0


def test_no_old_high_above_the_leg_top_targets_net_4r():
    r = run(BASE)  # nothing confirmed above the leg top 110: no resistance zone -> net 4R
    state = r.state_at(close_time(34))
    ((ap, line),) = r.tradable(state)
    at = close_time(34) + pd.Timedelta(minutes=1)
    obs = TouchObservation.from_quote(quote(at, line.value_at(35 + 1 / 15) + ap.half_width - 0.2))
    (ev,) = r.detect_quote_touches(state, obs).events
    plan = TlRiskEngine(run=r, series=make_series(BASE), spec=make_spec(), settings=RISK).assess(ev)
    assert plan.status is RiskStatus.VALID, plan.reject_reasons
    assert plan.tp_rule.value == "TP_4R_NO_ZONE" and plan.extension_level is None
    assert plan.tp_price == plan.tp_4r_price and 3.9 < plan.rr_net <= 4.0


def _level(price: float, kind: PivotKind) -> OpposingLevel:
    return OpposingLevel(
        swing_id=f"x-{price}",
        kind=kind,
        label=StructureLabel.LH,
        price=price,
        pivot_bar_index=1,
        confirmed_at=close_time(1),
    )


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_zone_target_is_capped_at_net_4r_and_4r_without_zone(side):
    sign = 1.0 if side is Side.BUY else -1.0
    entry, stop = 1000.0, 1000.0 - sign * 10.0
    costs = CostModel(side, 0.1, 0.0005, 0.0005)
    kind = PivotKind.HIGH if side is Side.BUY else PivotKind.LOW
    common = {"max_r": 4.0, "offset_atr_mult": 0.10, "tick_size": 0.1}

    def plan(*prices):  # noqa: ANN002, ANN202
        levels = tuple(_level(p, kind) for p in prices)
        return plan_zone_target(side, entry, stop, costs, levels, 5.0, **common)

    near = plan(1000.0 + sign * 30.0, 1000.0 + sign * 80.0)  # nearest zone wins, < 4R
    assert near.rule is TargetRule.TP_RESISTANCE_ZONE
    assert near.tp == pytest.approx(1000.0 + sign * 30.0 - sign * 0.5)
    far = plan(1000.0 + sign * 200.0)  # zone beyond net 4R -> TP at 4R
    assert far.rule is TargetRule.TP_4R_CAP and far.tp == far.tp_max
    assert far.tp_zone == pytest.approx(1000.0 + sign * 199.5)
    none = plan()
    assert none.rule is TargetRule.TP_4R_NO_ZONE and none.tp == none.tp_max and none.zone is None
    reward = costs.reward(entry, none.tp) / costs.risk(entry, stop)
    assert 3.95 < reward <= 4.0  # rounded toward the entry: never beyond net 4R


def test_turn_never_starts_a_trend_only_a_confirmed_pair_does():
    r = run(READY)
    # bar 30 closes above LH 820 * 1.001: the bottom 400 is confirmed (LL after LH) but the
    # Dow must not turn DOWN at a bullish turn; UP comes with the pair HH B + HL C at D (37)
    s30 = r.states[30]
    assert [(x.label.value, x.swing.bar_index) for x in s30.sequence[-2:]] == [
        ("LH", 23), ("LL", 27),
    ]  # fmt: skip
    assert all(st.trend is DowTrend.NEUTRAL for st in r.states[:37])
    assert r.states[37].trend is DowTrend.UP


def test_sell_target_is_the_nearest_old_low_below_the_leg_bottom_symmetric():
    items = mirror(bars(READY), axis=2000.0)
    r = run(items)
    state = r.state_at(close_time(LAST))
    ((ap, line),) = r.tradable(state)
    x = LAST + 1 + (TOUCH_AT - close_time(LAST)) / M15.duration
    q = quote(TOUCH_AT, line.value_at(x) - ap.half_width + 0.2)  # Bid inside the band
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(q)).events
    plan = TlRiskEngine(run=r, series=make_series(items), spec=make_spec(), settings=RISK).assess(
        ev
    )
    assert ev.side.value == "SELL" and plan.status is RiskStatus.VALID, plan.reject_reasons
    assert plan.extension_level.pivot_bar_index == 18  # old low 600 (mirror of the top 1400)
    tp = plan.extension_level.price + 0.10 * plan.atr14
    assert tp <= plan.tp_price < tp + 0.1 and plan.rr_net >= 3.0


# -- paper run, de-duplication, restart (Prompt 22 §8.9) ------------------------------------


def runner_for(series, store_dir, runtime_dir, at=TOUCH_AT, q=None):  # noqa: ANN001, ANN201
    analyzer = TlLiveAnalyzer(
        spec=make_spec(),
        manifest=Manifest(series.frame.index[0]),
        settings=SETTINGS,
        store=TrendlineStore(runtime_dir),
    )
    q = q or touch_quote(run(READY), at=at)
    runner = PaperRunner(
        symbol="BTCUSDT",
        fetch_series=lambda now: (series, series),
        fetch_quote=lambda now: q,
        analyze=analyzer,
        missing_hours=lambda state_as_of, observed_at: 0,
        risk_settings=RISK,
        signal_settings=SIGNAL,
        leverage_settings=LEVERAGE,
        signal_store=SignalStore(store_dir),
        clock=lambda: at + pd.Timedelta(seconds=2),
    )
    analyzer.ledger_source = lambda: runner.ledger
    return runner


def test_paper_run_sends_one_ready_signal_and_never_twice_even_after_restart(tmp_path):
    series = make_series(READY, as_of=TOUCH_AT)
    signals, runtime = tmp_path / "signals", tmp_path / "runtime"
    first = runner_for(series, signals, runtime)
    report = first.run_cycle()
    assert report.status is CycleStatus.OK, report.reasons
    (d,) = report.decisions
    assert d.outcome == SignalOutcome.READY.value and d.is_new and d.deliverable
    again = first.run_cycle()  # same quote, same bar: already decided
    assert all(not x.is_new for x in again.decisions)
    restarted = runner_for(series, signals, runtime)  # new process, same stores
    report = restarted.run_cycle()
    assert report.status is CycleStatus.OK and all(not x.is_new for x in report.decisions)
    assert len(restarted.ledger.decisions) == 1
    stored = json.loads((runtime / "trendlines.json").read_text(encoding="utf-8"))
    bull = [ln for ln in stored["lines"] if ln["direction"] == "BULLISH"]
    assert stored["dow"]["trend"] == "UP" and [ln["status"] for ln in bull] == ["ACTIVE"]


def test_consumed_approach_survives_a_restart_and_needs_a_reset_bar(tmp_path):
    series = make_series(READY, as_of=TOUCH_AT)
    signals, runtime = tmp_path / "signals", tmp_path / "runtime"
    runner_for(series, signals, runtime).run_cycle()
    later = READY + [700.0, 760.0]  # bar 43 opens before the touch, bar 44 after it
    at = close_time(44) + pd.Timedelta(minutes=1)
    longer = make_series(later, as_of=at)
    runner = runner_for(longer, signals, runtime, at=at, q=quote(at, 5000.0))
    runner.run_cycle()
    r = runner._engines.layers.entry_run  # noqa: SLF001 - inspection only
    buys = [a for a in r.approaches_by_id.values() if a.side.value == "BUY"]
    (first,) = [a for a in buys if a.number == 1]
    assert first.consumed_at == TOUCH_AT
    assert [a.armed_index for a in buys if a.number == 2] == [44]


def test_tampered_trendline_store_blocks_the_run(tmp_path):
    series = make_series(READY, as_of=TOUCH_AT)
    signals, runtime = tmp_path / "signals", tmp_path / "runtime"
    runner_for(series, signals, runtime).run_cycle()
    path = runtime / "trendlines.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["lines"][0]["equation"]["y_c"] += 1.0  # a moved line = repaint
    path.write_text(json.dumps(data), encoding="utf-8")
    report = runner_for(series, signals, runtime).run_cycle()
    assert report.status is CycleStatus.ANALYSIS_BLOCKED
    assert any("trendline_repaint:geometry" in r for r in report.reasons)


def test_invalidated_line_is_never_reactivated_by_the_store_check():
    dead = run(BASE + [Bar(99.0, 97.75)])
    stored = dead.to_view(max_lines=100)
    alive = run(BASE)  # same anchor, the line still ACTIVE: not a continuation of the store
    stored_line = stored["lines"][0]
    assert stored_line["status"] == LineStatus.INVALIDATED.value
    problems = repaint_problems(alive, stored)
    assert problems == (f"trendline_repaint:history:{stored_line['line_id']}",)


# -- backtest bar model (Prompt 21 §9) ------------------------------------------------------


def test_backtest_bar_model_touch_is_known_at_the_bar_close_and_simulated():
    # bar 42 (body 667.9...668.1) reaches the band with its low wick 667.4 <= 657.0 + h
    items = READY + [800, 1000, 1200, 1300, Bar(1350.0, 1385.0, high=1395.0)]  # high >= TP
    series = make_series(items)
    result, replay = run_tl_backtest(
        series,
        spec=make_spec(),
        analysis_start_utc=series.frame.index[0],
        strategy_settings=SETTINGS,
        risk_settings=RISK,
        signal_settings=SIGNAL,
        leverage_settings=LEVERAGE,
        settings=load_backtest_settings(),
    )
    (ev,) = replay.events
    assert ev.observation_kind is ObservationKind.CLOSED_BAR and ev.intrabar_order_unknown
    assert ev.bar_index == 42 and ev.observed_at == close_time(42)
    assert ev.state_as_of == close_time(41)  # state of the previous close (no look-ahead)
    (trade,) = result.trades
    assert trade.exit_reason.value == "TP" and trade.r_multiple > 2.9
    assert result.decisions == {"BLOCKED": 1}  # valid plan, live gates refuse a bar touch
