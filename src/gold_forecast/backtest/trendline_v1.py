"""Backtest of Trendline V1 (DEC-STRAT-008) with the production code - simulation only.

Closed-bar model of the M30 structure (``replay_tlv1_bar_touches`` = ``replay_tl_bar_touches``:
state at the close of bar ``k - 1``, bar ``k`` touches at the line price hardest to reach
inside it, intrabar instant unknown, ENTRY-007), then ``TlV1RiskEngine`` (H1 Dow, volatility,
2.5 ATR stop, net 4R target), the live Signal Engine and the BT-001...BT-008 exit simulation
(``run_touches``). No order, no Telegram, no ledger on disk (ARCH-007).
"""

from __future__ import annotations

from gold_forecast.backtest.engine import BacktestResult, _blocked, run_touches
from gold_forecast.backtest.settings import BacktestSettings
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.signals.settings import SignalSettings
from gold_forecast.strategy.entry.touch import TouchEvent
from gold_forecast.strategy.risk.settings import LeverageSettings, RiskSettings
from gold_forecast.strategy.tlv1.engine import TlV1RunResult, replay_tlv1_bar_touches
from gold_forecast.strategy.tlv1.risk import TlV1RiskEngine
from gold_forecast.strategy.tlv1.settings import TlV1Settings


def run_tlv1_backtest(
    series: CandleSeries,
    *,
    spec: SymbolSpecification,
    analysis_start_utc,  # noqa: ANN001 - pd.Timestamp
    strategy_settings: TlV1Settings,
    risk_settings: RiskSettings,
    signal_settings: SignalSettings,
    leverage_settings: LeverageSettings,
    settings: BacktestSettings,
    trade_from_utc=None,  # noqa: ANN001 - pd.Timestamp | None
) -> tuple[BacktestResult, TlV1RunResult, tuple[TouchEvent, ...]]:
    """Bar-model replay -> Risk -> Signal -> exit simulation. Returns the report, the run and
    the touches (for statistics).

    ``trade_from_utc``: touches of bars opening before it still consume their approach in the replay
    (warm-up of the structure and of the 30-day ATR median) but are not traded."""
    if signal_settings.timeframe is not series.timeframe:
        raise ValueError(f"signal settings must be for the {series.timeframe.value} timeframe")
    run, touches = replay_tlv1_bar_touches(
        series, spec, settings=strategy_settings, analysis_start_utc=analysis_start_utc
    )
    if trade_from_utc is not None:
        touches = tuple(t for t in touches if t.window_start >= trade_from_utc)
    risk = TlV1RiskEngine(run=run, series=series, spec=spec, settings=risk_settings)
    if risk.is_blocked:
        blocked = _blocked(
            series.symbol,
            risk.input_problems,
            settings,
            risk_settings,
            signal_settings,
            leverage_settings,
        )
        return blocked, run, touches
    result = run_touches(
        risk=risk,
        entry_run=run,
        series=series,
        spec=spec,
        touches=touches,
        risk_settings=risk_settings,
        signal_settings=signal_settings,
        leverage_settings=leverage_settings,
        settings=settings,
    )
    return result, run, touches
