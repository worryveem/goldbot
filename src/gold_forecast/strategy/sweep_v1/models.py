"""Data models & Telegram formatter for Sweep_Liquidity_v1 (DEC-STRAT-009, SLV1-008/009)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.risk.leverage import FuturesLeverage
from gold_forecast.strategy.trendline.filters import Side


def sweep_signal_id(symbol: str, confirm_close_time: pd.Timestamp, side: Side) -> str:
    """Deterministic setup identity for Sweep_Liquidity_v1. Implements SLV1-009 (SIGNAL-001)."""
    ts = require_utc(confirm_close_time, "confirm_close_time").isoformat()
    raw = f"{symbol.upper()}|H4|{ts}|{side.value}".encode()
    return "sig_" + hashlib.sha256(raw).hexdigest()[:24]


@dataclass(frozen=True)
class SweepV1Signal:
    """Immutable H4 Sweep_Liquidity_v1 trade signal (ENG-11, ARCH-001...008)."""

    signal_id: str
    symbol: str
    timeframe: Timeframe
    side: Side
    sweep_bar_time: pd.Timestamp
    confirm_bar_time: pd.Timestamp
    confirm_close_time: pd.Timestamp
    sweep_level: float
    extreme_wick: float
    entry_price: float
    sl_price: float
    tp_price: float
    rr_net: float
    atr14: float
    ema200: float
    tick_size: float
    leverage: FuturesLeverage
    rule_version: str
    params_hash: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "sweep_bar_time", require_utc(self.sweep_bar_time, "sweep_bar_time")
        )
        object.__setattr__(
            self, "confirm_bar_time", require_utc(self.confirm_bar_time, "confirm_bar_time")
        )
        object.__setattr__(
            self, "confirm_close_time", require_utc(self.confirm_close_time, "confirm_close_time")
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "side": self.side.value,
            "sweep_bar_time": self.sweep_bar_time.isoformat(),
            "confirm_bar_time": self.confirm_bar_time.isoformat(),
            "confirm_close_time": self.confirm_close_time.isoformat(),
            "sweep_level": self.sweep_level,
            "extreme_wick": self.extreme_wick,
            "entry_price": self.entry_price,
            "sl_price": self.sl_price,
            "tp_price": self.tp_price,
            "rr_net": self.rr_net,
            "atr14": self.atr14,
            "ema200": self.ema200,
            "tick_size": self.tick_size,
            "leverage": self.leverage.to_dict(),
            "rule_version": self.rule_version,
            "params_hash": self.params_hash,
        }


@dataclass(frozen=True)
class SweepV1Trade:
    """Closed backtest simulation outcome for one ``SweepV1Signal`` (ARCH-007, BT-001...005)."""

    signal: SweepV1Signal
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    exit_price: float
    outcome: str  # "TP" | "SL" | "SL_GAP" | "TP_GAP"
    r_net: float
    pct_net: float


@dataclass(frozen=True)
class SweepV1RunResult:
    """Causal evaluation output of ``analyze_sweep_v1`` on a closed H4 series."""

    symbol: str
    bars_analyzed: int
    last_bar_open: pd.Timestamp | None
    last_bar_close: pd.Timestamp | None
    signals: tuple[SweepV1Signal, ...]
    trades: tuple[SweepV1Trade, ...]
    active_signal: SweepV1Signal | None
    params_hash: str
