"""Backtest Engine V1.1 (Context 10): sequential simulation with the live engines only.

Pipeline (ENG-33 - the same code as live, no backtest-only branch that could look ahead):
Market Data (``CandleSeries`` H1 / H4 from ``MarketDataService``) -> Swing -> Dow ->
Trendline (H1) and Swing -> Dow (H4) -> Entry -> closed-bar touch replay. M15 (DEC-M15-001,
M15-005): the same pipeline on the M15 series alone, exactly as the live M15 run
(``runtime.paper.analyze_live``): the direction Dow is the M15 Dow, no H1 / H4 filter, bar
lengths are the series' own (15 min)
(``replay_bar_touches``, conservative bar model, ENTRY-007) -> Risk (``RiskEngine``) ->
Signal (``SignalEngine``: first touch consumes the zone, SIGNAL-001/002) -> exit simulation
(``simulate_exit``) -> metrics.

A **simulated trade** is every new Signal decision that carries a ``TradeSignal`` (the Risk
plan was VALID); closed-bar touches are never deliverable live (SIGNAL-004 gates), which does
not matter for a simulation. Each such signal is an independent trade (BT-004), filled at the
plan's ``worst_entry`` with the plan's cost model (BT-001), exits per BT-002 / BT-003, open
trades at the end are excluded from the metrics (BT-005). Segments: the analysed H1 bars are
split chronologically 70 % in-sample / 30 % out-of-sample by bar index; a trade belongs to the
segment of its entry bar (BT-006). Report only - no threshold, no profitability claim
(BT-008, GEN-05). Nothing is sent to Telegram and no order exists (ARCH-001...008, ENG-57).
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

import pandas as pd

from gold_forecast.backtest.metrics import SegmentMetrics, TradeOutcome, compute_metrics
from gold_forecast.backtest.settings import BacktestSettings
from gold_forecast.backtest.simulator import (
    BarArrays,
    ExitReason,
    TradeSetup,
    TradeStatus,
    simulate_exit,
)
from gold_forecast.market_data.manifest import AnalysisManifest
from gold_forecast.market_data.models import (
    EXECUTION_TIMEFRAMES,
    CandleSeries,
    SymbolSpecification,
)
from gold_forecast.signals.engine import SignalEngine
from gold_forecast.signals.models import SignalOutcome
from gold_forecast.signals.settings import SignalSettings
from gold_forecast.strategy.dow.engine import DowRunResult, analyze_dow
from gold_forecast.strategy.dow.settings import DowSettings
from gold_forecast.strategy.entry.engine import EntryRunResult, analyze_entries
from gold_forecast.strategy.entry.settings import EntrySettings
from gold_forecast.strategy.entry.touch import TouchEvent, replay_bar_touches
from gold_forecast.strategy.risk.engine import RiskEngine
from gold_forecast.strategy.risk.models import RiskPlan
from gold_forecast.strategy.risk.settings import LeverageSettings, RiskSettings
from gold_forecast.strategy.swing.engine import GapPolicy, detect_swings
from gold_forecast.strategy.swing.models import InputMode
from gold_forecast.strategy.swing.settings import SwingSettings
from gold_forecast.strategy.trendline.engine import analyze_trendlines
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.strategy.trendline.settings import TrendlineSettings

SEGMENTS = ("ALL", "IN_SAMPLE", "OUT_OF_SAMPLE")
_H1 = pd.Timedelta(hours=1)  # default bar length (H1 run); M15 runs pass their own


def _iso(t: pd.Timestamp | None) -> str | None:
    return None if t is None else t.isoformat()


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 10)


@dataclass(frozen=True)
class SimulatedTrade:
    """One simulated trade (never an order - ARCH-007). Prices are broker candle prices."""

    signal_id: str
    zone_id: str
    plan_id: str
    side: Side
    sources: tuple[str, ...]
    segment: str
    touched_at: pd.Timestamp
    entry_bar_index: int | None
    entry_bar_time: pd.Timestamp | None
    entry_low: float
    entry_high: float
    fill_price: float
    sl_price: float
    tp_price: float
    rr_planned: float
    risk_net: float
    leverage: float
    status: TradeStatus
    exit_reason: ExitReason | None
    exit_bar_index: int | None
    exit_bar_time: pd.Timestamp | None
    exit_at: pd.Timestamp | None
    exit_price: float | None
    intrabar_ambiguous: bool
    pnl_price: float | None
    pnl_net_price: float | None
    r_multiple: float | None
    pnl_usdt: float | None

    def outcome(self) -> TradeOutcome:
        """Metrics view of a closed trade."""
        if self.status is not TradeStatus.CLOSED:
            raise ValueError("open trades never enter the metrics (BT-005)")
        assert self.r_multiple is not None and self.pnl_price is not None
        assert self.exit_reason is not None and self.exit_at is not None
        return TradeOutcome(
            r_multiple=self.r_multiple,
            pnl_price=self.pnl_price,
            exit_order=(self.exit_at.isoformat(), self.touched_at.isoformat(), self.signal_id),
            reason=self.exit_reason.value,
            intrabar_ambiguous=self.intrabar_ambiguous,
            rr_planned=self.rr_planned,
        )

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record."""
        return {
            "signal_id": self.signal_id,
            "zone_id": self.zone_id,
            "plan_id": self.plan_id,
            "side": self.side.value,
            "sources": list(self.sources),
            "segment": self.segment,
            "touched_at": _iso(self.touched_at),
            "entry_bar_index": self.entry_bar_index,
            "entry_bar_time": _iso(self.entry_bar_time),
            "entry_low": self.entry_low,
            "entry_high": self.entry_high,
            "fill_price": self.fill_price,
            "sl_price": self.sl_price,
            "tp_price": self.tp_price,
            "rr_planned": _round(self.rr_planned),
            "risk_net": _round(self.risk_net),
            "leverage": _round(self.leverage),
            "status": self.status.value,
            "exit_reason": None if self.exit_reason is None else self.exit_reason.value,
            "exit_bar_index": self.exit_bar_index,
            "exit_bar_time": _iso(self.exit_bar_time),
            "exit_at": _iso(self.exit_at),
            "exit_price": self.exit_price,
            "intrabar_ambiguous": self.intrabar_ambiguous,
            "pnl_price": _round(self.pnl_price),
            "pnl_net_price": _round(self.pnl_net_price),
            "r_multiple": _round(self.r_multiple),
            "pnl_usdt": _round(self.pnl_usdt),
        }


@dataclass(frozen=True)
class BacktestResult:
    """Deterministic backtest report (BT-001...BT-008). ``blocked`` -> no trade, no metric."""

    symbol: str
    blocked: bool
    problems: tuple[str, ...]
    analysis_start_utc: pd.Timestamp | None
    analysis_end_utc: pd.Timestamp | None
    bars_analysed: int
    in_sample_bars: int
    oos_start_utc: pd.Timestamp | None
    touches_processed: int
    decisions: dict[str, int]
    risk_reasons: dict[str, int]
    gate_reasons: dict[str, int]
    trades: tuple[SimulatedTrade, ...]
    metrics: dict[str, SegmentMetrics]
    max_concurrent_trades: int
    usdt_per_r: float
    settings_hash: str
    risk_params_hash: str
    signal_config_hash: str
    cost_model_complete: bool
    notes: tuple[str, ...]

    @property
    def open_trades(self) -> tuple[SimulatedTrade, ...]:
        """Trades still open when the data ends (excluded from the metrics, BT-005)."""
        return tuple(t for t in self.trades if t.status is TradeStatus.OPEN)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe report, including ``result_id`` = hash of the content."""
        body = {
            "symbol": self.symbol,
            "blocked": self.blocked,
            "problems": list(self.problems),
            "analysis_start_utc": _iso(self.analysis_start_utc),
            "analysis_end_utc": _iso(self.analysis_end_utc),
            "bars_analysed": self.bars_analysed,
            "in_sample_bars": self.in_sample_bars,
            "oos_start_utc": _iso(self.oos_start_utc),
            "touches_processed": self.touches_processed,
            "decisions": dict(sorted(self.decisions.items())),
            "risk_reasons": dict(sorted(self.risk_reasons.items())),
            "gate_reasons": dict(sorted(self.gate_reasons.items())),
            "trades": [t.to_dict() for t in self.trades],
            "open_trades": len(self.open_trades),
            "metrics": {k: self.metrics[k].to_dict() for k in SEGMENTS if k in self.metrics},
            "max_concurrent_trades": self.max_concurrent_trades,
            "usdt_per_r": self.usdt_per_r,
            "settings_hash": self.settings_hash,
            "risk_params_hash": self.risk_params_hash,
            "signal_config_hash": self.signal_config_hash,
            "cost_model_complete": self.cost_model_complete,
            "notes": list(self.notes),
        }
        payload = json.dumps(body, sort_keys=True, allow_nan=False).encode("utf-8")
        body["result_id"] = "bt_" + hashlib.sha256(payload).hexdigest()[:20]
        return body


class _PlanRecorder:
    """Pass-through to ``RiskEngine`` that keeps every plan by id (no recomputation)."""

    def __init__(self, risk: Any) -> None:  # noqa: ANN401 - RiskEngine / TlRiskEngine
        self._risk = risk
        self.plans: dict[str, RiskPlan] = {}

    @property
    def is_blocked(self) -> bool:
        return self._risk.is_blocked

    def assess(self, touch: TouchEvent, *, alerted: frozenset[str] = frozenset()) -> RiskPlan:
        plan = self._risk.assess(touch, alerted=alerted)
        self.plans[plan.plan_id] = plan
        return plan


def _bars(series: CandleSeries, start: pd.Timestamp, spec: SymbolSpecification) -> BarArrays:
    work = series.frame.loc[start:]
    return BarArrays(
        open_times=pd.DatetimeIndex(work.index),
        opens=work["open"].to_numpy(dtype="float64"),
        highs=work["high"].to_numpy(dtype="float64"),
        lows=work["low"].to_numpy(dtype="float64"),
        spreads=spec.bar_spreads(work),
    )


def _entry_position(
    bars: BarArrays, touch: TouchEvent, bar: pd.Timedelta = _H1
) -> tuple[int | None, int]:
    """(bar containing the touch or ``None``, first bar opening after the touch)."""
    start = touch.window_start
    later = int(bars.open_times.searchsorted(start, side="right"))
    k = later - 1
    if k >= 0 and bars.open_times[k] <= start < bars.open_times[k] + bar:
        return k, later
    return None, later


def _blocked(
    symbol: str,
    problems: tuple[str, ...],
    settings: BacktestSettings,
    risk_settings: RiskSettings,
    signal_settings: SignalSettings,
    leverage: LeverageSettings,
) -> BacktestResult:
    return BacktestResult(
        symbol=symbol,
        blocked=True,
        problems=problems,
        analysis_start_utc=None,
        analysis_end_utc=None,
        bars_analysed=0,
        in_sample_bars=0,
        oos_start_utc=None,
        touches_processed=0,
        decisions={},
        risk_reasons={},
        gate_reasons={},
        trades=(),
        metrics={},
        max_concurrent_trades=0,
        usdt_per_r=leverage.target_loss_usdt,
        settings_hash=settings.params_hash,
        risk_params_hash=risk_settings.params_hash,
        signal_config_hash=signal_settings.params_hash,
        cost_model_complete=risk_settings.cost_model_complete,
        notes=("blocked: inputs could not be verified (fail closed)",),
    )


def _max_concurrent(trades: list[SimulatedTrade]) -> int:
    """Largest number of simultaneously open simulated trades (BT-004).

    At one instant the exits of trades opened earlier are applied first, then the entries,
    then the exits of trades that open and close at that same instant (an SL on the entry
    bar, a TP gap at the next open): such a trade still counts while it is open (review R1,
    Prompt #20 - it used to cancel itself and hide an overlap).
    """
    times: dict[pd.Timestamp, list[int]] = {}
    for t in trades:
        slot = times.setdefault(t.touched_at, [0, 0, 0])
        slot[1] += 1
        if t.exit_at is not None:
            done = times.setdefault(t.exit_at, [0, 0, 0])
            done[2 if t.exit_at <= t.touched_at else 0] += 1
    best = current = 0
    for instant in sorted(times):
        earlier_exits, entries, same_instant_exits = times[instant]
        current += entries - earlier_exits
        best = max(best, current)
        current -= same_instant_exits
    return best


def _check_touch_order(touches: tuple[TouchEvent, ...] | list[TouchEvent]) -> None:
    """Touches must be processed in time order (ENG-31): a later touch processed first would
    consume a zone with knowledge of the future (review R2, Prompt #20)."""
    for prev, cur in zip(touches, touches[1:], strict=False):
        if cur.observed_at < prev.observed_at:
            raise ValueError(
                "touches must be in chronological order of observed_at "
                f"({cur.observed_at.isoformat()} after {prev.observed_at.isoformat()})"
            )


def run_backtest(
    *,
    entry_run: EntryRunResult,
    dow_run: DowRunResult,
    h1_series: CandleSeries,
    spec: SymbolSpecification,
    risk_settings: RiskSettings,
    signal_settings: SignalSettings,
    leverage_settings: LeverageSettings,
    settings: BacktestSettings,
    touches: tuple[TouchEvent, ...] | list[TouchEvent] | None = None,
) -> BacktestResult:
    """Sequential backtest of verified H1 runs. Implements BT-001...BT-008, ENG-33, ARCH-007.

    ``touches`` defaults to the closed-bar replay of ``entry_run`` (ENTRY-007); they are
    processed in the given (chronological) order by the live Signal Engine. Inputs that do not
    verify (Risk input problems) block the whole backtest (fail closed).
    """
    symbol = entry_run.symbol
    risk = RiskEngine(
        entry_run=entry_run,
        dow_run=dow_run,
        h1_series=h1_series,
        spec=spec,
        settings=risk_settings,
    )
    if risk.is_blocked or entry_run.analysis_start_utc is None:
        problems = risk.input_problems or ("entry_run_without_analysis_start",)
        return _blocked(
            symbol, problems, settings, risk_settings, signal_settings, leverage_settings
        )
    if touches is None:
        touches = replay_bar_touches(entry_run, h1_series, spec).events
    return run_touches(
        risk=risk,
        entry_run=entry_run,
        series=h1_series,
        spec=spec,
        touches=touches,
        risk_settings=risk_settings,
        signal_settings=signal_settings,
        leverage_settings=leverage_settings,
        settings=settings,
    )


def run_touches(
    *,
    risk: Any,
    entry_run: Any,
    series: CandleSeries,
    spec: SymbolSpecification,
    touches: tuple[TouchEvent, ...] | list[TouchEvent],
    risk_settings: RiskSettings,
    signal_settings: SignalSettings,
    leverage_settings: LeverageSettings,
    settings: BacktestSettings,
) -> BacktestResult:
    """Signal decisions + exit simulation of chronological touches on verified runs (the loop
    of ``run_backtest``; also used by the trendline strategy backtest, DEC-STRAT-002).

    ``risk``: a Risk engine (``assess`` / ``is_blocked``); ``entry_run``: the run the Signal
    Engine reads (``symbol``, ``timeframe``, ``state_at``, ``analysis_start_utc``)."""
    symbol = entry_run.symbol
    bars = _bars(series, entry_run.analysis_start_utc, spec)
    bar = series.timeframe.duration  # H1 or M15 (execution timeframe of the run)
    _check_touch_order(touches)
    recorder = _PlanRecorder(risk)
    engine = SignalEngine(
        risk_engine=recorder,  # type: ignore[arg-type]
        entry_run=entry_run,
        settings=signal_settings,
        leverage_settings=leverage_settings,
    )
    n = len(bars)
    is_end = math.floor(settings.in_sample_fraction * n)
    usdt_per_r = leverage_settings.target_loss_usdt
    decisions: dict[str, int] = {}
    risk_reasons: dict[str, int] = {}
    gate_reasons: dict[str, int] = {}
    trades: list[SimulatedTrade] = []
    for touch in touches:
        processing = engine.process(touch, processed_at=touch.observed_at)
        decision = processing.decision
        key = decision.outcome.value if processing.is_new else f"{decision.outcome.value}_REPEAT"
        if decision.outcome is SignalOutcome.SUPPRESSED_DUPLICATE:
            key = decision.outcome.value
        decisions[key] = decisions.get(key, 0) + 1
        if not processing.is_new:
            continue
        for r in decision.risk_reasons:
            risk_reasons[r] = risk_reasons.get(r, 0) + 1
        for g in decision.gate_reasons:
            gate_reasons[g] = gate_reasons.get(g, 0) + 1
        if decision.signal is None:
            continue
        trades.append(
            _simulate(
                decision.signal,
                recorder.plans[decision.plan_id],
                touch,
                bars,
                is_end,
                usdt_per_r,
                bar,
            )
        )
    closed = [t for t in trades if t.status is TradeStatus.CLOSED]
    metrics = {
        "ALL": compute_metrics([t.outcome() for t in closed], usdt_per_r=usdt_per_r),
        "IN_SAMPLE": compute_metrics(
            [t.outcome() for t in closed if t.segment == "IN_SAMPLE"], usdt_per_r=usdt_per_r
        ),
        "OUT_OF_SAMPLE": compute_metrics(
            [t.outcome() for t in closed if t.segment == "OUT_OF_SAMPLE"], usdt_per_r=usdt_per_r
        ),
    }
    notes = [
        "simulation only (ARCH-007): no order, no Telegram message",
        "bar model: intrabar order unknown, SL first, TP never on the entry bar (BT-002)",
        "report only: no acceptance threshold, no profitability claim (BT-008, GEN-05)",
    ]
    if not risk_settings.cost_model_complete:
        notes.append("fees null: every setup rejected cost_model_incomplete (RISK-014)")
    return BacktestResult(
        symbol=symbol,
        blocked=False,
        problems=(),
        analysis_start_utc=entry_run.analysis_start_utc,
        analysis_end_utc=bars.open_times[-1] + bar if n else None,
        bars_analysed=n,
        in_sample_bars=is_end,
        oos_start_utc=bars.open_times[is_end] if is_end < n else None,
        touches_processed=len(touches),
        decisions=decisions,
        risk_reasons=risk_reasons,
        gate_reasons=gate_reasons,
        trades=tuple(trades),
        metrics=metrics,
        max_concurrent_trades=_max_concurrent(trades),
        usdt_per_r=usdt_per_r,
        settings_hash=settings.params_hash,
        risk_params_hash=risk_settings.params_hash,
        signal_config_hash=signal_settings.params_hash,
        cost_model_complete=risk_settings.cost_model_complete,
        notes=tuple(notes),
    )


def _simulate(
    signal: Any,
    plan: RiskPlan,
    touch: TouchEvent,
    bars: BarArrays,
    is_end: int,
    usdt_per_r: float,
    bar: pd.Timedelta = _H1,
) -> SimulatedTrade:
    """Fill (BT-001) and exit (BT-002, BT-003) of one VALID signal."""
    if plan.risk_net is None or plan.sl_price is None or plan.tp_price is None:
        raise ValueError(f"plan {plan.plan_id} carries a signal without SL / TP / net risk")
    if plan.rr_net is None or not math.isfinite(plan.rr_net):  # review R3, Prompt #20
        raise ValueError(f"plan {plan.plan_id} carries a signal without a finite net R:R")
    setup = TradeSetup(
        side=plan.side,
        fill_price=plan.worst_entry,
        sl_price=plan.sl_price,
        tp_price=plan.tp_price,
        slippage=plan.slippage_per_side,
        entry_rate=plan.fee_entry_rate or 0.0,
        exit_rate=plan.fee_exit_rate or 0.0,
        tick_size=plan.tick_size,
        risk_net=plan.risk_net,
    )
    entry_bar, later = _entry_position(bars, touch, bar)
    result = simulate_exit(setup, bars, entry_bar=entry_bar, first_later_bar=later)
    segment_bar = entry_bar if entry_bar is not None else later
    exit_bar_time = exit_at = None
    pnl_price = pnl_net = r_mult = pnl_usdt = None
    if result.status is TradeStatus.CLOSED:
        assert result.bar_index is not None and result.exit_price is not None
        exit_bar_time = bars.open_times[result.bar_index]
        gap = result.reason in (ExitReason.SL_GAP, ExitReason.TP_GAP)
        exit_at = exit_bar_time if gap else exit_bar_time + bar  # known at the open / the close
        pnl_price = setup.gross_per_unit(result.exit_price)
        pnl_net = setup.net_per_unit(result.exit_price)
        r_mult = pnl_net / setup.risk_net
        pnl_usdt = r_mult * usdt_per_r
    return SimulatedTrade(
        signal_id=signal.signal_id,
        zone_id=signal.setup_identity,
        plan_id=plan.plan_id,
        side=plan.side,
        sources=tuple(plan.sources),
        segment="IN_SAMPLE" if segment_bar < is_end else "OUT_OF_SAMPLE",
        touched_at=touch.observed_at,
        entry_bar_index=entry_bar,
        entry_bar_time=None if entry_bar is None else bars.open_times[entry_bar],
        entry_low=plan.entry_low,
        entry_high=plan.entry_high,
        fill_price=setup.fill_price,
        sl_price=setup.sl_price,
        tp_price=setup.tp_price,
        rr_planned=float(plan.rr_net),
        risk_net=setup.risk_net,
        leverage=float(signal.leverage.leverage_theoretical),
        status=result.status,
        exit_reason=result.reason,
        exit_bar_index=result.bar_index,
        exit_bar_time=exit_bar_time,
        exit_at=exit_at,
        exit_price=result.exit_price,
        intrabar_ambiguous=result.intrabar_ambiguous,
        pnl_price=pnl_price,
        pnl_net_price=pnl_net,
        r_multiple=r_mult,
        pnl_usdt=pnl_usdt,
    )


def run_backtest_pipeline(
    h1_series: CandleSeries,
    h4_series: CandleSeries,
    *,
    spec: SymbolSpecification,
    h1_manifest: AnalysisManifest,
    h4_manifest: AnalysisManifest,
    h1_swing_settings: SwingSettings,
    h4_swing_settings: SwingSettings,
    gap_policy: GapPolicy,
    dow_settings: DowSettings,
    trendline_settings: TrendlineSettings,
    entry_settings: EntrySettings,
    risk_settings: RiskSettings,
    signal_settings: SignalSettings,
    leverage_settings: LeverageSettings,
    settings: BacktestSettings,
) -> BacktestResult:
    """Market Data series -> Swing -> Dow -> Trendline -> Entry -> Risk -> Signal -> simulation.

    ``h1_series`` / ``h4_series`` are validated closed-bar series of the broker (Market Data
    layer; H4 is never built from H1). Swing runs in ``InputMode.HISTORICAL`` (a backtest is a
    historical replay). Same engines and code paths as live (ENG-33).

    M15 (DEC-M15-001): pass the M15 series in both slots (and the M15 manifest / swing settings
    twice); ``entry_settings`` / ``signal_settings`` must be ``for_timeframe(M15)``. The M15
    Dow is then the direction Dow, as in the live M15 run.
    """
    exe = h1_series.timeframe
    if exe not in EXECUTION_TIMEFRAMES or h4_series.timeframe is not EXECUTION_TIMEFRAMES[exe]:
        raise ValueError(
            "run_backtest_pipeline needs an H1 and an H4 series (or the M15 series twice)"
        )
    if entry_settings.timeframe is not exe or signal_settings.timeframe is not exe:
        raise ValueError(f"entry / signal settings must be for the {exe.value} timeframe")
    if h4_series.timeframe is exe and h4_series is not h1_series:
        raise ValueError("an M15 backtest uses one series for both slots (DEC-M15-001)")
    mode = InputMode.HISTORICAL
    w1 = detect_swings(
        h1_series,
        manifest=h1_manifest,
        settings=h1_swing_settings,
        spec=spec,
        gap_policy=gap_policy,
        mode=mode,
    )
    d1 = analyze_dow(h1_series, w1, settings=dow_settings, swing_settings=h1_swing_settings)
    if h4_series is h1_series:
        d4 = d1  # M15: no higher-timeframe filter, the direction Dow is the M15 Dow itself
    else:
        w4 = detect_swings(
            h4_series,
            manifest=h4_manifest,
            settings=h4_swing_settings,
            spec=spec,
            gap_policy=gap_policy,
            mode=mode,
        )
        d4 = analyze_dow(h4_series, w4, settings=dow_settings, swing_settings=h4_swing_settings)
    tl = analyze_trendlines(h1_series, w1, d1, settings=trendline_settings)
    entries = analyze_entries(h1_series, w1, d1, tl, d4, spec, settings=entry_settings)
    return run_backtest(
        entry_run=entries,
        dow_run=d1,
        h1_series=h1_series,
        spec=spec,
        risk_settings=risk_settings,
        signal_settings=signal_settings,
        leverage_settings=leverage_settings,
        settings=settings,
    )
