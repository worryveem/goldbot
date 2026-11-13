"""Shared types for feature engineering: per-feature metadata and feature blocks.

Every feature module returns a ``FeatureBlock``: a DataFrame indexed like the candles
plus one ``FeatureInfo`` per column. The metadata drives the dataset schema, the NaN
policy and the reports, so nothing downstream has to guess what a column means.

NaN policy (see ``docs/feature_engineering.md``):
    - ``warmup_bars``: leading rows where the feature cannot exist yet (EMA 200 needs
      200 bars). Rows still in warm-up for any required feature are not used.
    - ``nullable=False`` (required): after warm-up the value must exist; a row with a NaN
      in a required feature is not "feature complete" and is excluded from training and
      inference datasets (and counted in the reports).
    - ``nullable=True``: NaN is a legitimate, documented value after warm-up, kept as NaN
      (never filled): ``nan_reason="time_gap"`` (a 1h return across a gap does not exist)
      or ``nan_reason="undefined_division"`` (ratio of a flat candle, high == low).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

GROUPS: tuple[str, ...] = (
    "raw",
    "price_action",
    "trend",
    "momentum",
    "volatility",
    "lag",
    "rolling",
    "time",
)
# price_level: USD-denominated, follows the price level (non-stationary).
# relative:    dimensionless ratio / return / oscillator.
# activity:    tick volume / spread (broker-specific counts, no price units).
# calendar:    clock and gap information.
SCALES: tuple[str, ...] = ("price_level", "relative", "activity", "calendar")
NAN_REASONS: tuple[str, ...] = ("time_gap", "undefined_division")

GROUP_DESCRIPTIONS: dict[str, str] = {
    "raw": "Values of the current closed candle used directly as features",
    "price_action": "Shape of the current candle: body, range, wicks and their ratios",
    "trend": "Moving averages (SMA, EMA) and the distance of price to them",
    "momentum": "RSI (Wilder), MACD and rate of change over N bars",
    "volatility": "Gap-aware True Range, ATR (Wilder) and ATR relative to price",
    "lag": "Values of the candle N bars earlier, 1h returns and the real elapsed hours",
    "rolling": "Right-aligned statistics over the last N bars (past and current only)",
    "time": "UTC calendar at prediction_origin (candle close) and gap flags",
}


@dataclass(frozen=True)
class FeatureInfo:
    """Metadata of one feature column."""

    name: str
    group: str
    scale: str
    description: str
    warmup_bars: int = 0
    nullable: bool = False
    nan_reason: str | None = None
    gap_aware: bool = False

    def __post_init__(self) -> None:
        if self.group not in GROUPS:
            raise ValueError(f"{self.name}: unknown group {self.group!r}")
        if self.scale not in SCALES:
            raise ValueError(f"{self.name}: unknown scale {self.scale!r}")
        if self.nan_reason is not None and self.nan_reason not in NAN_REASONS:
            raise ValueError(f"{self.name}: unknown nan_reason {self.nan_reason!r}")
        if self.nullable and self.nan_reason is None:
            raise ValueError(f"{self.name}: nullable features must document nan_reason")

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form."""
        return asdict(self)


@dataclass
class FeatureBlock:
    """Feature columns (float64, indexed like the candles) and their metadata."""

    frame: pd.DataFrame
    infos: list[FeatureInfo] = field(default_factory=list)

    def __post_init__(self) -> None:
        names = [i.name for i in self.infos]
        if list(self.frame.columns) != names:
            raise ValueError(f"Block columns {list(self.frame.columns)} != metadata {names}")
        if len(set(names)) != len(names):
            raise ValueError("Duplicated feature names in block")

    @property
    def names(self) -> list[str]:
        """Feature names in column order."""
        return [i.name for i in self.infos]

    @classmethod
    def concat(cls, blocks: list[FeatureBlock]) -> FeatureBlock:
        """Combine blocks column-wise; names must be unique across blocks."""
        if not blocks:
            raise ValueError("No feature blocks to combine")
        frame = pd.concat([b.frame for b in blocks], axis=1)
        return cls(frame, [i for b in blocks for i in b.infos])


class BlockBuilder:
    """Collect columns and metadata, then emit a ``FeatureBlock`` (all float64)."""

    def __init__(self, index: pd.Index, group: str) -> None:
        self.index = index
        self.group = group
        self._columns: dict[str, pd.Series] = {}
        self._infos: list[FeatureInfo] = []

    def add(self, name: str, values: Any, scale: str, description: str, **meta: Any) -> None:
        """Add one feature column."""
        series = pd.Series(values, index=self.index, dtype="float64")
        self._columns[name] = series
        self._infos.append(FeatureInfo(name, self.group, scale, description, **meta))

    def build(self) -> FeatureBlock:
        """Return the collected block."""
        return FeatureBlock(pd.DataFrame(self._columns, index=self.index), list(self._infos))
