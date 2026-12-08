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
from gold_forecast.strategy.entry.touch import ObservationKind, TouchObservation
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.risk.models import RiskStatus, StopSource
from gold_forecast.strategy.tl import LineStatus, TlRiskEngine
from tl_fixtures import BASE, M15, SETTINGS, Bar, close_time, make_series, make_spec, quote, run

pytestmark = pytest.mark.usefixtures("no_network")

# bullish line A-C of BASE, top 125 after the line, slow pullback to the line by bar 43
READY = BASE[:30] + [112, 117, 122, 125] + [round(125 - 1.8 * (k - 33), 1) for k in range(34, 44)]
TOUCH_AT = close_time(43) + pd.Timedelta(minutes=7, seconds=30)  # x = 44.5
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


def touch_quote(r, at=TOUCH_AT, offset=-0.2):  # noqa: ANN001, ANN201
    state = r.state_at(close_time(43))
    ((ap, line),) = r.tradable(state)
    x = 43 + 1 + (at - close_time(43)) / M15.duration
    return quote(at, line.value_at(x) + ap.half_width + offset)


# -- unchanged Risk (DEC-STRAT-002 §7) ------------------------------------------------------


def test_risk_stop_is_below_the_wick_of_the_latest_hl_with_the_existing_buffer():
    r = run(READY)
    state = r.state_at(close_time(43))
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(touch_quote(r))).events
    plan = TlRiskEngine(run=r, series=make_series(READY), spec=make_spec(), settings=RISK).assess(
        ev
    )
    assert plan.status is RiskStatus.VALID, plan.reject_reasons
    assert plan.stop.source is StopSource.STRUCTURAL and plan.stop.pivot_bar_index == 26
    assert plan.stop.price == pytest.approx(97.4)  # wick of C (body low 97.9)
    buffer = max(RISK.buffer_atr_mult * plan.atr14, ev.spread_used, 2 * 0.1)
    assert plan.sl_buffer == pytest.approx(buffer)
    assert plan.sl_price == pytest.approx(96.5)  # 97.4 - 0.88 rounded away from the entry
    assert plan.rr_net >= 2.0 and plan.tp_rule.value == "TP_2R"
    assert plan.reference_candidate_id == ev.zone_id
    assert plan.setup_created_at == close_time(29)  # approach armed at the line's birth


def test_risk_rejects_with_the_same_reasons_as_before():
    r = run(BASE)  # pullback while B (106) and the top 110 are still above the entry
    state = r.state_at(close_time(34))
    ((ap, line),) = r.tradable(state)
    at = close_time(34) + pd.Timedelta(minutes=1)
    obs = TouchObservation.from_quote(quote(at, line.value_at(35 + 1 / 15) + ap.half_width - 0.2))
    (ev,) = r.detect_quote_touches(state, obs).events
    plan = TlRiskEngine(run=r, series=make_series(BASE), spec=make_spec(), settings=RISK).assess(ev)
    assert plan.status is RiskStatus.REJECTED and "obstacle_before_2r" in plan.reject_reasons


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
    assert stored["dow"]["trend"] == "UP" and stored["lines"][0]["status"] == "ACTIVE"


def test_consumed_approach_survives_a_restart_and_needs_a_reset_bar(tmp_path):
    series = make_series(READY, as_of=TOUCH_AT)
    signals, runtime = tmp_path / "signals", tmp_path / "runtime"
    runner_for(series, signals, runtime).run_cycle()
    # Bar 44 bounces -> bar 43 becomes Candidate E and supersedes A-C with C-E; the consumed
    # approach of A-C must survive the restart and never re-arm on A-C.
    later = READY + [110.0, 112.0]
    at = close_time(45) + pd.Timedelta(minutes=1)
    longer = make_series(later, as_of=at)
    runner = runner_for(longer, signals, runtime, at=at, q=quote(at, 200.0))
    runner.run_cycle()
    r = runner._engines.layers.entry_run  # noqa: SLF001 - inspection only
    ac = r.trendlines[0]
    (first,) = [a for a in r.approaches_by_id.values() if a.line_id == ac.line_id]
    assert first.consumed_at == TOUCH_AT
    assert ac.status is LineStatus.SUPERSEDED
    # And the newly created C-E line arms cleanly on bar 44 (outside C-E + h)
    ce = r.trendlines[1]
    assert ce.status is LineStatus.ACTIVE
    assert [a.armed_index for a in r.approaches_by_id.values() if a.line_id == ce.line_id] == [44]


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
    # bar 43 (body 106.9...107.1) reaches the band with its low wick 106.4 <= 106.4 + h
    items = READY + [112, 116, 120, 124, 128, 130]  # bar 130 opens 129.9, high 130.6 >= TP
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
    assert ev.bar_index == 43 and ev.observed_at == close_time(43)
    assert ev.state_as_of == close_time(42)  # state of the previous close (no look-ahead)
    (trade,) = result.trades
    assert trade.exit_reason.value == "TP" and trade.r_multiple > 1.9
    assert result.decisions == {"BLOCKED": 1}  # valid plan, live gates refuse a bar touch
