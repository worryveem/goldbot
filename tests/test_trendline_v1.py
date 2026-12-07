"""Trendline V1 on M30 (DEC-STRAT-008): settings, H1 filter, volatility, Risk, Signal, live run."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from gold_forecast.data.mt5_client import BrokerClock
from gold_forecast.data.quality import GapRules
from gold_forecast.management.control import bot_targets
from gold_forecast.market_data.models import (
    EXECUTION_TIMEFRAMES,
    CandleSeries,
    Timeframe,
    run_manifests,
)
from gold_forecast.market_data.validation import validate_candles
from gold_forecast.runtime.heartbeat import BotStatusWriter
from gold_forecast.runtime.paper import CycleStatus, PaperRunner, market_data_fetchers
from gold_forecast.runtime.tlv1_live import TlV1LiveAnalyzer, TlV1TrendlineStore
from gold_forecast.signals import SignalEngine, SignalStore, load_signal_settings
from gold_forecast.signals.models import SignalOutcome
from gold_forecast.strategy.entry.touch import TouchObservation
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.risk.models import (
    ATR_STOP_ALGORITHM,
    RiskPlan,
    RiskStatus,
    TargetRule,
)
from gold_forecast.strategy.risk.pricing import CostModel
from gold_forecast.strategy.tl.models import DowTrend
from gold_forecast.strategy.tlv1 import (
    TlV1ConfigError,
    TlV1RiskEngine,
    TlV1RunResult,
    TlV1Settings,
    analyze_tlv1,
    h1_from_m30,
    load_tlv1_settings,
    replay_tlv1_bar_touches,
)
from gold_forecast.strategy.trendline.filters import Side
from tl_fixtures import BASE, SYMBOL, T0, bars, make_spec, mirror, quote

pytestmark = pytest.mark.usefixtures("no_network")

M30 = Timeframe.M30
BAR = M30.duration
V1 = TlV1Settings()
RISK = load_risk_settings()
SIGNAL = load_signal_settings().for_timeframe(M30)
LEVERAGE = load_leverage_settings()
# bullish line A-C of BASE, top 125 after the line, slow pullback to the line by bar 43
READY = BASE[:30] + [112, 117, 122, 125] + [round(125 - 1.8 * (k - 33), 1) for k in range(34, 44)]
TOUCH_AT = T0 + 44 * BAR + pd.Timedelta(minutes=15)  # x = 44.5


def close_time(i: int) -> pd.Timestamp:
    return T0 + (i + 1) * BAR


def make_m30(items: list, *, as_of: pd.Timestamp | None = None, drop: tuple = ()) -> CandleSeries:
    rows = [b.row() for b in bars(items)]
    index = pd.DatetimeIndex([T0 + k * BAR for k in range(len(rows))], name="time").as_unit("ns")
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
    frame = frame.drop(index=[index[i] for i in drop])
    as_of = as_of if as_of is not None else index[-1] + BAR
    quality = validate_candles(
        frame,
        symbol=SYMBOL,
        timeframe=M30,
        clock=BrokerClock("UTC"),
        rules=GapRules.always_open(),
        max_unexpected_gap_hours=2.0,
        as_of=as_of,
    )
    return CandleSeries(SYMBOL, M30, frame, as_of, quality)


@dataclasses.dataclass(frozen=True)
class FixedFilters(TlV1RunResult):
    """A V1 run whose H1 Dow is fixed (the H1 scenario is tested separately)."""

    fixed: DowTrend = DowTrend.UP

    def direction_at(self, t: pd.Timestamp) -> DowTrend:  # noqa: ARG002
        return self.fixed


def v1_run(items=READY, *, h1=DowTrend.UP, median_ratio=0.5, settings=V1):  # noqa: ANN001, ANN201
    series = make_m30(items)
    r = analyze_tlv1(
        series,
        make_spec(),
        settings=settings,
        analysis_start_utc=series.frame.index[0],
        atr_parity_status="PASSED",
    )
    median = r.atr * median_ratio if median_ratio is not None else r.atr * np.nan
    return FixedFilters(
        r.settings, r.structure, r.direction, r.atr, median, r.problems, fixed=h1
    ), series


def touch_event(r, at=TOUCH_AT, offset=-0.2):  # noqa: ANN001, ANN201
    state = r.state_at(close_time(43))
    ((ap, line),) = r.structure.tradable(state)
    x = 43 + 1 + (at - close_time(43)) / BAR
    q = quote(at, line.value_at(x) + ap.half_width + offset)
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(q)).events
    return ev, q


def assess(r, series, ev, risk=RISK):  # noqa: ANN001, ANN201
    return TlV1RiskEngine(run=r, series=series, spec=make_spec(), settings=risk).assess(ev)


# -- configuration (TLV1-001...010) -----------------------------------------------------------


def test_repository_config_is_the_frozen_trendline_v1():
    s = load_tlv1_settings()
    assert s.timeframe is M30 and s.direction_timeframe is Timeframe.H1
    assert (s.stop_atr_mult, s.target_net_rr, s.min_ratio) == (2.5, 4.0, 1.0)
    assert (s.median_window_bars, s.median_min_bars) == (30 * 48, 10 * 48)
    assert s.max_open_signals is None
    assert s.symbols == ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")
    assert s.structure.timeframe is M30 and s.structure.dow_break_pct == 0.001
    assert s.params_hash == V1.params_hash  # defaults restate the config


@pytest.mark.parametrize(
    "change",
    [
        {"stop_atr_mult": 2.0},
        {"target_net_rr": 2.0},
        {"min_ratio": 1.2},
        {"median_window_days": 20},
        {"max_open_signals": 1},
        {"direction_timeframe": Timeframe.H4},
        {"timeframe": Timeframe.M15},
    ],
)
def test_another_value_is_another_variant_and_is_refused(change):
    with pytest.raises(TlV1ConfigError):
        dataclasses.replace(V1, **change)


def test_symbols_are_validated_and_do_not_change_the_identity():
    assert dataclasses.replace(V1, symbols=("BTCUSDT",)).params_hash == V1.params_hash
    for bad in ((), ("btcusdt",), ("BTCUSDT", "BTCUSDT")):
        with pytest.raises(TlV1ConfigError):
            dataclasses.replace(V1, symbols=bad)


def test_m30_is_an_execution_timeframe_filtered_by_h1_without_an_h1_manifest():
    assert EXECUTION_TIMEFRAMES[M30] is Timeframe.H1
    assert run_manifests(M30) == (M30,)
    assert run_manifests(Timeframe.H1) == (Timeframe.H1, Timeframe.H4)
    assert run_manifests(Timeframe.M15) == (Timeframe.M15,)
    assert SIGNAL.direction_timeframe is Timeframe.H1


# -- H1 filter built from closed M30 bars (TLV1-003) ------------------------------------------


def test_h1_bars_need_both_closed_m30_bars_of_the_hour():
    series = make_m30([100 + k for k in range(9)], drop=(4,))  # 9 bars, bar 4 missing
    h1 = h1_from_m30(series)
    assert h1.timeframe is Timeframe.H1
    # hours 0, 1, 3 complete; hour 2 lost bar 4; bar 8 alone (hour 4 not closed) -> no bar
    assert list(h1.frame.index) == [T0, T0 + pd.Timedelta(hours=1), T0 + pd.Timedelta(hours=3)]
    first = h1.frame.iloc[0]
    m30 = series.frame
    assert first.open == m30.open.iloc[0] and first.close == m30.close.iloc[1]
    assert first.high == m30.high.iloc[:2].max() and first.low == m30.low.iloc[:2].min()
    assert h1.frame.index[-1] + Timeframe.H1.duration <= series.as_of


def test_h1_trend_is_read_only_from_h1_bars_closed_at_the_state_time():
    series = make_m30(READY)
    r = analyze_tlv1(series, make_spec(), settings=V1, analysis_start_utc=series.frame.index[0])
    d = r.direction
    assert d.timeframe is Timeframe.H1 and d.bars_processed == len(READY) // 2
    t = close_time(40)  # an M30 close in the middle of an hour
    i = d.last_index_at(t)
    assert d.close_time(i) <= t < d.close_time(i) + Timeframe.H1.duration
    assert r.direction_at(t) is d.states[i].trend
    assert r.direction_at(T0) is DowTrend.NEUTRAL  # no H1 bar closed yet
    state = r.state_at(t)
    assert state.h4_trend is r.direction_at(state.as_of).trend_state  # Signal reads H1


def test_volatility_median_needs_ten_days_of_atr():
    series = make_m30(READY)
    r = analyze_tlv1(series, make_spec(), settings=V1, analysis_start_utc=series.frame.index[0])
    atr, med = r.volatility_at(40)
    assert np.isfinite(atr) and np.isnan(med)  # 44 bars << 480 bars of 10 days


# -- Risk (TLV1-004...008) --------------------------------------------------------------------


def test_valid_plan_has_the_atr_stop_and_the_net_4r_target():
    r, series = v1_run()
    ev, _ = touch_event(r)
    plan = assess(r, series, ev)
    assert plan.status is RiskStatus.VALID, plan.reject_reasons
    entry = plan.worst_entry
    assert entry == ev.entry_high and plan.side is Side.BUY
    raw = entry - 2.5 * plan.atr14
    assert plan.sl_price_raw == pytest.approx(raw)
    assert raw - 0.1 < plan.sl_price <= raw + 1e-9  # rounded away from the entry
    assert plan.stop is None and plan.sl_buffer is None
    assert plan.tp_rule is TargetRule.TP_NET_FIXED and plan.algorithm_id == ATR_STOP_ALGORITHM
    assert 4.0 <= plan.rr_net < 4.0 + 0.01
    costs = CostModel(Side.BUY, 0.1, RISK.fees.entry_rate, RISK.fees.exit_rate)
    assert plan.tp_price == pytest.approx(costs.target_for_r(entry, plan.sl_price, 4.0), abs=0.1)
    assert plan.setup_created_at == close_time(29)  # ATR14 frozen at arming
    assert plan.opposing_levels == () and plan.obstacles == () and plan.pre_entry_hit is None


def test_no_obstacle_rule_where_tl2_rejects_obstacle_before_2r():
    r, series = v1_run(BASE)
    state = r.state_at(close_time(34))
    ((ap, line),) = r.structure.tradable(state)
    at = close_time(34) + pd.Timedelta(minutes=2)
    q = quote(at, line.value_at(35 + 1 / 15) + ap.half_width - 0.2)
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(q)).events
    plan = assess(r, series, ev)
    assert "obstacle_before_2r" not in plan.reject_reasons
    assert plan.status is RiskStatus.VALID, plan.reject_reasons


@pytest.mark.parametrize(
    ("h1", "ratio", "reason"),
    [
        (DowTrend.NEUTRAL, 0.5, "dow_not_aligned"),
        (DowTrend.DOWN, 0.5, "dow_not_aligned"),
        (DowTrend.UP, 1.5, "volatility_below_median"),
        (DowTrend.UP, None, "volatility_unavailable"),
    ],
)
def test_filters_reject_the_touch(h1, ratio, reason):
    r, series = v1_run(h1=h1, median_ratio=ratio)
    ev, _ = touch_event(r)
    plan = assess(r, series, ev)
    assert plan.status is RiskStatus.REJECTED and reason in plan.reject_reasons


def test_volatility_equal_to_the_median_passes():
    r, series = v1_run(median_ratio=1.0)
    ev, _ = touch_event(r)
    assert assess(r, series, ev).status is RiskStatus.VALID


def test_absent_fees_reject_every_setup():
    r, series = v1_run()
    ev, _ = touch_event(r)
    plan = assess(r, series, ev, dataclasses.replace(RISK, fees=None))
    assert plan.status is RiskStatus.REJECTED
    assert "cost_model_incomplete" in plan.reject_reasons


def test_spread_wider_than_015_atr_is_still_rejected():
    r, series = v1_run()
    state = r.state_at(close_time(43))
    ((ap, line),) = r.structure.tradable(state)
    spread = 0.2 * ap.atr14
    q = quote(TOUCH_AT, line.value_at(44.5) + ap.half_width - spread - 0.2, spread=spread)
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(q)).events
    assert "spread_exceeds_max_atr" in assess(r, series, ev).reject_reasons


def test_pivot_stop_plans_still_need_a_stop_reference():
    r, series = v1_run()
    ev, _ = touch_event(r)
    plan = assess(r, series, ev)
    with pytest.raises(ValueError, match="stop reference"):
        dataclasses.replace(plan, algorithm_id=RISK.algorithm_id)


# -- Signal / live run ------------------------------------------------------------------------


def test_signal_engine_gives_an_m30_signal_with_the_h1_direction():
    r, series = v1_run()
    ev, _ = touch_event(r)
    engine = SignalEngine(
        risk_engine=TlV1RiskEngine(run=r, series=series, spec=make_spec(), settings=RISK),
        entry_run=r,
        settings=SIGNAL,
        leverage_settings=LEVERAGE,
    )
    processing = engine.process(ev, processed_at=TOUCH_AT + pd.Timedelta(seconds=2))
    d = processing.decision
    assert d.outcome is SignalOutcome.READY, (d.gate_reasons, d.risk_reasons)
    assert d.timeframe is M30 and d.signal.tp_rule == "TP_NET_FIXED"


def test_a_filtered_touch_is_decided_and_consumes_its_approach():
    r, series = v1_run(h1=DowTrend.DOWN)
    ev, _ = touch_event(r)
    engine = SignalEngine(
        risk_engine=TlV1RiskEngine(run=r, series=series, spec=make_spec(), settings=RISK),
        entry_run=r,
        settings=SIGNAL,
        leverage_settings=LEVERAGE,
    )
    d = engine.process(ev, processed_at=TOUCH_AT + pd.Timedelta(seconds=2)).decision
    assert d.outcome is SignalOutcome.REJECTED and "dow_not_aligned" in d.risk_reasons
    assert ev.zone_id in engine.ledger.setup_identities


class Manifest:
    def __init__(self, start: pd.Timestamp) -> None:
        self.analysis_start_utc = start

        class _S:
            value = "PASSED"

        self.atr_parity_status = _S()


def test_paper_cycle_records_one_decision_and_writes_the_v1_snapshot(tmp_path):
    series = make_m30(READY, as_of=TOUCH_AT)
    r = analyze_tlv1(series, make_spec(), settings=V1, analysis_start_utc=series.frame.index[0])
    _, q = touch_event(r)
    analyzer = TlV1LiveAnalyzer(
        spec=make_spec(),
        manifest=Manifest(series.frame.index[0]),
        settings=V1,
        store=TlV1TrendlineStore(tmp_path / "runtime"),
    )
    runner = PaperRunner(
        symbol=SYMBOL,
        fetch_series=lambda now: (series, series),
        fetch_quote=lambda now: q,
        analyze=analyzer,
        missing_hours=lambda state_as_of, observed_at: 0,
        risk_settings=RISK,
        signal_settings=SIGNAL,
        leverage_settings=LEVERAGE,
        signal_store=SignalStore(tmp_path / "signals"),
        clock=lambda: TOUCH_AT + pd.Timedelta(seconds=2),
    )
    analyzer.ledger_source = lambda: runner.ledger
    report = runner.run_cycle()
    assert report.status is CycleStatus.OK, report.reasons
    (d,) = report.decisions
    # real H1 Dow of the short fixture is not UP and the median needs 10 days: rejected,
    # and the approach is consumed (no second decision on the next cycle)
    assert d.outcome == SignalOutcome.REJECTED.value and d.is_new
    assert {"volatility_unavailable"} <= set(d.risk_reasons)
    assert all(not x.is_new for x in runner.run_cycle().decisions)
    stored = json.loads((tmp_path / "runtime" / "trendlines.json").read_text(encoding="utf-8"))
    assert stored["timeframe"] == "M30" and stored["trendline_v1"]["target_net_rr"] == 4.0
    assert stored["trendline_v1"]["volatility_ok"] is False


def test_m30_fetchers_read_only_the_m30_series():
    calls = []

    class Service:
        def get_latest_closed_candles(self, tf, count, *, now):  # noqa: ANN001, ANN201
            calls.append(("latest", tf))

        def get_historical_candles(self, tf, start, *, now):  # noqa: ANN001, ANN201
            calls.append(("range", tf))
            return "series"

        def get_current_quote(self, *, now):  # noqa: ANN001, ANN201
            return "quote"

    fetch_series, _ = market_data_fetchers(Service(), h1_start=T0, h4_start=T0, timeframe=M30)
    assert fetch_series(T0) == ("series", "series")
    assert calls == [("latest", M30), ("range", M30)]


def test_backtest_replay_consumes_every_touch_whatever_the_filters():
    series = make_m30(READY + [round(125 - 1.8 * (k - 33), 1) for k in range(44, 46)])
    r, touches = replay_tlv1_bar_touches(
        series, make_spec(), settings=V1, analysis_start_utc=series.frame.index[0]
    )
    assert r.timeframe is M30 and all(t.timeframe is M30 for t in touches)
    assert len({t.zone_id for t in touches}) == len(touches)


def test_dashboard_has_an_m30_target_with_its_own_directories(tmp_path):
    targets = bot_targets(tmp_path / "signals", tmp_path / "runtime")
    m30 = targets["M30"]
    assert m30.needed == (M30,)
    assert m30.signals_dir == tmp_path / "signals" / "m30"
    assert m30.runtime_dir == tmp_path / "runtime" / "m30"
    BotStatusWriter(m30.runtime_dir, mode="multi", interval_seconds=30, sending_enabled=False)


def _script(name: str):  # noqa: ANN202
    path = Path(__file__).resolve().parents[1] / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dashboard_autostart_accepts_m30():
    dashboard = _script("14_management_dashboard.py")
    assert dashboard.parse_autostart("M30:send") == ("M30", True)
    assert dashboard.parse_autostart("m30") == ("M30", False)


def test_paper_run_m30_layout_and_symbols(tmp_path):
    paper = _script("12_paper_run.py")

    class Args:
        symbol = None

    assert paper.m30_symbols(Args()) == ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")
    Args.symbol = "ethusdt"
    assert paper.m30_symbols(Args()) == ("ETHUSDT",)
    assert paper.m30_symbol_dir(tmp_path, "ETHUSDT") == tmp_path / "ethusdt"
    assert paper.run_timeframes(M30) == (M30,)


def test_plan_round_trip_keeps_the_v1_fields():
    r, series = v1_run()
    ev, _ = touch_event(r)
    plan = assess(r, series, ev)
    data = plan.to_dict()
    assert data["tp_rule"] == "TP_NET_FIXED" and data["stop"] is None
    assert data["algorithm_id"] == ATR_STOP_ALGORITHM and data["rule_version"] == "TLV1-1.0"
    assert isinstance(plan, RiskPlan)


def test_sell_target_at_or_below_zero_is_rejected():
    """ZECUSDT backtest 2025: a SELL with the 2.5 ATR stop where ATR is large against the price
    put the net 4R target below zero (-14.4) and the plan was VALID. Now it is REJECTED."""
    low_priced = mirror(bars(READY), axis=130.0)  # same structure, DOWN, prices ~5 ... 35
    r, series = v1_run(low_priced, h1=DowTrend.DOWN)
    state = r.state_at(close_time(43))
    ((ap, line),) = r.structure.tradable(state)
    assert ap.side is Side.SELL
    q = quote(TOUCH_AT, line.value_at(44.5) - ap.half_width + 0.2)
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(q)).events
    entry = ev.entry_low
    assert entry < 10 * ap.atr14  # 4R of a 2.5 ATR stop reaches below zero
    plan = assess(r, series, ev)
    assert plan.status is RiskStatus.REJECTED
    assert "tp_not_positive" in plan.reject_reasons


def test_sell_target_above_zero_stays_valid():
    r, series = v1_run(mirror(bars(READY), axis=400.0), h1=DowTrend.DOWN)
    state = r.state_at(close_time(43))
    ((ap, line),) = r.structure.tradable(state)
    q = quote(TOUCH_AT, line.value_at(44.5) - ap.half_width + 0.2)
    (ev,) = r.detect_quote_touches(state, TouchObservation.from_quote(q)).events
    plan = assess(r, series, ev)
    assert plan.status is RiskStatus.VALID, plan.reject_reasons
    assert plan.side is Side.SELL and plan.tp_price > 0
