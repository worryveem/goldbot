"""Backtest & Validation (Context 10): sequential simulation with the live engines.

Simulation only (ARCH-007, ENG-57): no order, no broker connection, no Telegram message.
Fill / exit / segment / metric conventions are the LOCKED owner decision DEC-BT-001
(BT-001...BT-008, Q-080); see ``docs/backtest_engine.md``.
"""

from gold_forecast.backtest.engine import (
    SEGMENTS,
    BacktestResult,
    SimulatedTrade,
    run_backtest,
    run_backtest_pipeline,
)
from gold_forecast.backtest.metrics import SegmentMetrics, TradeOutcome, compute_metrics
from gold_forecast.backtest.settings import (
    BacktestConfigError,
    BacktestSettings,
    load_backtest_settings,
)
from gold_forecast.backtest.simulator import (
    BarArrays,
    ExitReason,
    ExitResult,
    TradeSetup,
    TradeStatus,
    simulate_exit,
)

__all__ = [
    "SEGMENTS",
    "BacktestConfigError",
    "BacktestResult",
    "BacktestSettings",
    "BarArrays",
    "ExitReason",
    "ExitResult",
    "SegmentMetrics",
    "SimulatedTrade",
    "TradeOutcome",
    "TradeSetup",
    "TradeStatus",
    "compute_metrics",
    "load_backtest_settings",
    "run_backtest",
    "run_backtest_pipeline",
    "simulate_exit",
]
