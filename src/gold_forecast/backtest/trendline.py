"""Backtest of the Trendline Strategy V2 (DEC-STRAT-002) - simulation only (ARCH-007).

Closed-bar model (``replay_tl_bar_touches``): the strategy state is read at the close of bar
``k - 1``; bar ``k`` touches an armed approach when its range reaches the band at the line
price that is hardest to reach inside the bar; the touch is known at the bar close and its
intrabar instant is **unknown** (ENTRY-007). This is not a check of the realtime entry (a live
quote touch can happen earlier, later or between two polls). Every touch then goes through
the unchanged Risk Engine (``TlRiskEngine``), the live Signal Engine and the BT-001...BT-008
exit simulation (``run_touches``) - the same conventions as the V1.1 backtest.
"""

from __future__ import annotations

from gold_forecast.backtest.engine import BacktestResult, _blocked, run_touches
from gold_forecast.backtest.settings import BacktestSettings
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.signals.settings import SignalSettings
from gold_forecast.strategy.risk.settings import LeverageSettings, RiskSettings
from gold_forecast.strategy.tl.engine import TlReplay, replay_tl_bar_touches
from gold_forecast.strategy.tl.risk import TlRiskEngine
from gold_forecast.strategy.tl.settings import TlStrategySettings


def run_tl_backtest(
    series: CandleSeries,
    *,
    spec: SymbolSpecification,
    analysis_start_utc,  # noqa: ANN001 - pd.Timestamp
    strategy_settings: TlStrategySettings,
    risk_settings: RiskSettings,
    signal_settings: SignalSettings,
    leverage_settings: LeverageSettings,
    settings: BacktestSettings,
) -> tuple[BacktestResult, TlReplay]:
    """Bar-model replay -> Risk -> Signal -> exit simulation. Returns the report and the
    replay (strategy run + touches) for statistics."""
    if signal_settings.timeframe is not series.timeframe:
        raise ValueError(f"signal settings must be for the {series.timeframe.value} timeframe")
    replay = replay_tl_bar_touches(
        series,
        spec,
        settings=strategy_settings,
        analysis_start_utc=analysis_start_utc,
    )
    risk = TlRiskEngine(run=replay.run, series=series, spec=spec, settings=risk_settings)
    if risk.is_blocked:
        blocked = _blocked(
            series.symbol,
            risk.input_problems,
            settings,
            risk_settings,
            signal_settings,
            leverage_settings,
        )
        return blocked, replay
    result = run_touches(
        risk=risk,
        entry_run=replay.run,
        series=series,
        spec=spec,
        touches=replay.events,
        risk_settings=risk_settings,
        signal_settings=signal_settings,
        leverage_settings=leverage_settings,
        settings=settings,
    )
    return result, replay
