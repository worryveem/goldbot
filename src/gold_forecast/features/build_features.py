"""Feature engineering orchestration for XAUUSD H1.

``build_features(candles, settings)`` runs every enabled feature group on canonical
cleaned candles and returns one ``FeatureBlock`` (columns + per-feature metadata).

Leakage rule: the feature row of candle T (open time T) uses only candles whose open
time is <= T, i.e. information available at prediction_origin = T + 1h. Every group
is causal by construction (positive shifts, right-aligned windows, forward recursions)
and ``tests/test_features.py`` verifies it by recomputing features after appending
future candles.

Groups and modules:
    raw           close, tick_volume, spread of the current candle (this module)
    price_action  features/price_action.py
    trend, momentum, volatility   features/indicators.py
    lag           features/lag_features.py
    rolling       features/rolling_features.py
    time          features/time_features.py
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from gold_forecast.features.base import BlockBuilder, FeatureBlock
from gold_forecast.features.indicators import (
    momentum_features,
    trend_features,
    volatility_features,
)
from gold_forecast.features.lag_features import lag_features
from gold_forecast.features.price_action import price_action_features
from gold_forecast.features.rolling_features import rolling_features
from gold_forecast.features.time_features import time_features

ONE_HOUR = pd.Timedelta(hours=1)
REQUIRED_INPUT_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close", "tick_volume", "spread")


@dataclass(frozen=True)
class FeatureSettings:
    """Feature parameters (``feature_engineering`` in ``configs/features.yaml``)."""

    schema_version: int = 1
    price_action: bool = True
    sma_periods: tuple[int, ...] = (20, 50)
    ema_periods: tuple[int, ...] = (20, 50, 200)
    rsi_period: int = 14
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    atr_period: int = 14
    roc_periods: tuple[int, ...] = (1, 4, 12, 24)
    lags: tuple[int, ...] = (1, 2, 3, 4, 6, 12, 24)
    rolling_windows: tuple[int, ...] = (6, 12, 24, 48)
    time_features: bool = True
    extra: dict[str, Any] = field(default_factory=dict, compare=False)

    @classmethod
    def from_config(cls, features_cfg: dict[str, Any]) -> FeatureSettings:
        """Build from the loaded ``configs/features.yaml`` mapping."""
        fe = features_cfg.get("feature_engineering", features_cfg) or {}
        ind = fe.get("indicators", {}) or {}
        d = cls()
        return cls(
            schema_version=int(fe.get("schema_version", d.schema_version)),
            price_action=bool(fe.get("price_action", d.price_action)),
            sma_periods=tuple(int(p) for p in ind.get("sma_periods", d.sma_periods)),
            ema_periods=tuple(int(p) for p in ind.get("ema_periods", d.ema_periods)),
            rsi_period=int(ind.get("rsi_period", d.rsi_period)),
            macd_fast=int(ind.get("macd_fast", d.macd_fast)),
            macd_slow=int(ind.get("macd_slow", d.macd_slow)),
            macd_signal=int(ind.get("macd_signal", d.macd_signal)),
            atr_period=int(ind.get("atr_period", d.atr_period)),
            roc_periods=tuple(int(p) for p in ind.get("roc_periods", d.roc_periods)),
            lags=tuple(int(n) for n in fe.get("lags", d.lags)),
            rolling_windows=tuple(int(w) for w in fe.get("rolling_windows", d.rolling_windows)),
            time_features=bool(fe.get("time_features", d.time_features)),
        )

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable parameters (stored in the schema)."""
        return {
            "schema_version": self.schema_version,
            "price_action": self.price_action,
            "sma_periods": list(self.sma_periods),
            "ema_periods": list(self.ema_periods),
            "rsi_period": self.rsi_period,
            "macd": [self.macd_fast, self.macd_slow, self.macd_signal],
            "atr_period": self.atr_period,
            "roc_periods": list(self.roc_periods),
            "lags": list(self.lags),
            "rolling_windows": list(self.rolling_windows),
            "time_features": self.time_features,
        }


def raw_features(df: pd.DataFrame) -> FeatureBlock:
    """Current-candle values used as features (``real_volume`` is excluded: always 0)."""
    b = BlockBuilder(df.index, "raw")
    b.add("close", df["close"], "price_level", "close of the current candle (USD)")
    b.add("tick_volume", df["tick_volume"], "activity", "tick volume of the current candle")
    b.add("spread", df["spread"], "activity", "minimum spread of the candle (points)")
    return b.build()


def validate_candles(df: pd.DataFrame) -> None:
    """Raise ``ValueError`` unless ``df`` is canonical: sorted, unique, UTC, required columns."""
    missing = [c for c in REQUIRED_INPUT_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Candles are missing columns {missing}")
    if not isinstance(df.index, pd.DatetimeIndex) or df.index.tz is None:
        raise ValueError("Candles must be indexed by a timezone-aware (UTC) DatetimeIndex")
    if str(df.index.tz) != "UTC":
        raise ValueError(f"Candle index must be UTC, got {df.index.tz}")
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        raise ValueError("Candle index must be sorted and unique (run scripts/02_eda.py first)")
    if df[list(REQUIRED_INPUT_COLUMNS)].isna().any().any():
        raise ValueError("Candles contain NaN; use the cleaned dataset from data/interim/")


def build_features(
    df: pd.DataFrame, settings: FeatureSettings | None = None, bar: pd.Timedelta = ONE_HOUR
) -> FeatureBlock:
    """Return every enabled feature for canonical candles. ``df`` is not modified."""
    settings = settings or FeatureSettings()
    validate_candles(df)
    blocks = [raw_features(df)]
    if settings.price_action:
        blocks.append(price_action_features(df))
    blocks.append(trend_features(df, settings.sma_periods, settings.ema_periods))
    blocks.append(
        momentum_features(
            df,
            settings.rsi_period,
            settings.macd_fast,
            settings.macd_slow,
            settings.macd_signal,
            settings.roc_periods,
        )
    )
    blocks.append(volatility_features(df, settings.atr_period, bar))
    blocks.append(lag_features(df, settings.lags, bar))
    blocks.append(rolling_features(df, settings.rolling_windows, bar))
    if settings.time_features:
        blocks.append(time_features(df, bar))
    return FeatureBlock.concat(blocks)
