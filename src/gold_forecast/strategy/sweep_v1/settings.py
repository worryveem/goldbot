"""Locked configuration of Sweep_Liquidity_v1 (DEC-STRAT-009, SLV1-001...SLV1-010)."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gold_forecast.config import load_yaml
from gold_forecast.market_data.models import Timeframe

RULE_VERSION = "SLV1-1.0"


class SweepV1ConfigError(ValueError):
    """Raised when ``sweep_liquidity_v1`` settings violate DEC-STRAT-009 (fail closed)."""


@dataclass(frozen=True)
class SweepV1Settings:
    """Validated, immutable settings of ``Sweep_Liquidity_v1`` (SLV1-001...SLV1-010)."""

    timeframe: Timeframe = Timeframe.H4
    lookback_bars: int = 60
    warmup_bars: int = 205
    cluster_window_bars: int = 3
    atr_period: int = 14
    ema_period: int = 200
    short_below_ema_only: bool = True
    min_volume_ratio: float = 0.0
    sl_buffer_atr_mult: float = 0.15
    sl_buffer_tick_mult: float = 2.0
    min_sl_atr: float = 0.5
    max_sl_pct: float = 0.05
    target_net_rr: float = 4.0
    max_open_per_symbol: int = 1
    max_signal_age_seconds: int = 900
    poll_interval_seconds: int = 60
    history_limit_bars: int = 300
    symbols: tuple[str, ...] = (
        "BTCUSDT",
        "ETHUSDT",
        "SOLUSDT",
        "XRPUSDT",
        "BNBUSDT",
        "ADAUSDT",
        "AVAXUSDT",
        "DOGEUSDT",
        "LINKUSDT",
        "LTCUSDT",
    )
    rule_version: str = RULE_VERSION

    def __post_init__(self) -> None:
        if self.timeframe is not Timeframe.H4:
            raise SweepV1ConfigError(f"SLV1-001 locks timeframe to H4, got {self.timeframe.value}")
        if self.lookback_bars != 60:
            raise SweepV1ConfigError(
                f"SLV1-002 locks lookback_bars to 60, got {self.lookback_bars}"
            )
        if self.warmup_bars < max(self.lookback_bars + 2, self.ema_period + 5):
            raise SweepV1ConfigError("SLV1-002 requires warmup_bars >= max(lookback+2, ema+5)")
        if self.cluster_window_bars != 3:
            raise SweepV1ConfigError(
                f"SLV1-003 locks cluster_window_bars to 3, got {self.cluster_window_bars}"
            )
        if self.atr_period != 14:
            raise SweepV1ConfigError(f"SLV1-005 locks atr_period to 14, got {self.atr_period}")
        if self.ema_period != 200:
            raise SweepV1ConfigError(f"SLV1-004 locks ema_period to 200, got {self.ema_period}")
        if not self.short_below_ema_only:
            raise SweepV1ConfigError("SLV1-004 locks short_below_ema_only to true")
        if not (math.isfinite(self.min_volume_ratio) and self.min_volume_ratio >= 0.0):
            raise SweepV1ConfigError("min_volume_ratio must be finite and >= 0")
        if not (math.isfinite(self.sl_buffer_atr_mult) and self.sl_buffer_atr_mult > 0.0):
            raise SweepV1ConfigError("sl_buffer_atr_mult must be > 0")
        if not (math.isfinite(self.sl_buffer_tick_mult) and self.sl_buffer_tick_mult >= 0.0):
            raise SweepV1ConfigError("sl_buffer_tick_mult must be >= 0")
        if not (math.isfinite(self.min_sl_atr) and self.min_sl_atr > 0.0):
            raise SweepV1ConfigError("min_sl_atr must be > 0")
        if not (math.isfinite(self.max_sl_pct) and 0.0 < self.max_sl_pct <= 0.25):
            raise SweepV1ConfigError("SLV1-005 max_sl_pct must be in (0, 0.25]")
        if not (math.isfinite(self.target_net_rr) and self.target_net_rr >= 1.0):
            raise SweepV1ConfigError("SLV1-006 target_net_rr must be >= 1.0")
        if self.max_open_per_symbol != 1:
            raise SweepV1ConfigError("SLV1-007 locks max_open_per_symbol to 1")
        if self.max_signal_age_seconds <= 0:
            raise SweepV1ConfigError("SLV1-009 max_signal_age_seconds must be > 0")
        if self.poll_interval_seconds <= 0:
            raise SweepV1ConfigError("poll_interval_seconds must be > 0")
        if self.history_limit_bars < self.warmup_bars + 20:
            raise SweepV1ConfigError("history_limit_bars must exceed warmup_bars + 20")
        if not self.symbols:
            raise SweepV1ConfigError("SLV1-010 requires at least one symbol")
        cleaned = tuple(
            dict.fromkeys(str(s).strip().upper() for s in self.symbols if str(s).strip())
        )
        if len(cleaned) != len(self.symbols) or any(not s.isalnum() for s in cleaned):
            raise SweepV1ConfigError(f"invalid symbol list: {self.symbols!r}")
        object.__setattr__(self, "symbols", cleaned)

    @property
    def params_hash(self) -> str:
        payload = {
            "rule_version": self.rule_version,
            "timeframe": self.timeframe.value,
            "lookback_bars": self.lookback_bars,
            "warmup_bars": self.warmup_bars,
            "cluster_window_bars": self.cluster_window_bars,
            "atr_period": self.atr_period,
            "ema_period": self.ema_period,
            "short_below_ema_only": self.short_below_ema_only,
            "min_volume_ratio": self.min_volume_ratio,
            "sl_buffer_atr_mult": self.sl_buffer_atr_mult,
            "sl_buffer_tick_mult": self.sl_buffer_tick_mult,
            "min_sl_atr": self.min_sl_atr,
            "max_sl_pct": self.max_sl_pct,
            "target_net_rr": self.target_net_rr,
            "max_open_per_symbol": self.max_open_per_symbol,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]


def load_sweep_v1_settings(
    config: Mapping[str, Any] | None = None,
    *,
    path: str | Path = "configs/strategy.yaml",
) -> SweepV1Settings:
    """Load and validate ``sweep_liquidity_v1`` from ``configs/strategy.yaml``."""
    raw_root = dict(config) if config is not None else load_yaml(path)
    sec = raw_root.get("sweep_liquidity_v1")
    if not isinstance(sec, Mapping):
        raise SweepV1ConfigError("missing 'sweep_liquidity_v1' section in strategy config")
    syms = sec.get("symbols")
    if not isinstance(syms, list) or not syms:
        raise SweepV1ConfigError("sweep_liquidity_v1.symbols must be a non-empty list")
    return SweepV1Settings(
        timeframe=Timeframe.parse(sec.get("timeframe", "H4")),
        lookback_bars=int(sec.get("lookback_bars", 60)),
        warmup_bars=int(sec.get("warmup_bars", 205)),
        cluster_window_bars=int(sec.get("cluster_window_bars", 3)),
        atr_period=int(sec.get("atr_period", 14)),
        ema_period=int(sec.get("ema_period", 200)),
        short_below_ema_only=bool(sec.get("short_below_ema_only", True)),
        min_volume_ratio=float(sec.get("min_volume_ratio", 0.0)),
        sl_buffer_atr_mult=float(sec.get("sl_buffer_atr_mult", 0.15)),
        sl_buffer_tick_mult=float(sec.get("sl_buffer_tick_mult", 2.0)),
        min_sl_atr=float(sec.get("min_sl_atr", 0.5)),
        max_sl_pct=float(sec.get("max_sl_pct", 0.05)),
        target_net_rr=float(sec.get("target_net_rr", 4.0)),
        max_open_per_symbol=int(sec.get("max_open_per_symbol", 1)),
        max_signal_age_seconds=int(sec.get("max_signal_age_seconds", 900)),
        poll_interval_seconds=int(sec.get("poll_interval_seconds", 60)),
        history_limit_bars=int(sec.get("history_limit_bars", 300)),
        symbols=tuple(str(s).strip().upper() for s in syms),
    )
