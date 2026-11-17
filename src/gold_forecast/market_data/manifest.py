"""Analysis manifest: the fixed anchor of the analysis for one (symbol, timeframe).

DATA_CONTRACTS §1.3, DOW-20, SWING-015, SWING-022: ``analysis_start_utc`` is chosen
**once** at provisioning, persisted with the broker / clock / data snapshot metadata and
never silently re-chosen from a sliding window at restart. This module only models,
saves and loads the manifest; choosing the anchor and replaying from it belong to the
strategy runtime (Context 03+). Saving refuses to overwrite an existing manifest unless
explicitly asked. ``atr_parity_status != PASSED`` means live alerts stay disabled
(SWING-017).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.quality import REQUIRED_COLUMNS
from gold_forecast.data.storage import atomic_write
from gold_forecast.market_data.models import Timeframe, require_utc

MANIFEST_SCHEMA_VERSION = 1
DEFAULT_WARMUP_BARS = 250  # SWING-015 (configurable), SWING-022: first real bars after anchor
_ISO = "%Y-%m-%dT%H:%M:%SZ"


class AtrParityStatus(StrEnum):
    """Result of the MT5 ``iATR`` parity test (SWING-017)."""

    UNVERIFIED = "UNVERIFIED"
    PASSED = "PASSED"
    FAILED = "FAILED"


class ManifestExistsError(FileExistsError):
    """A manifest already exists: the anchor must not be replaced silently (DOW-20)."""


def data_snapshot_id(frame: pd.DataFrame) -> str:
    """SHA-256 of the candle open times and values (identifies the replayed data)."""
    idx = pd.DatetimeIndex(frame.index).as_unit("ns")
    digest = hashlib.sha256()
    digest.update(np.asarray(idx.asi8, dtype="<i8").tobytes())
    digest.update(np.ascontiguousarray(frame[list(REQUIRED_COLUMNS)].to_numpy("float64")).tobytes())
    return digest.hexdigest()


@dataclass(frozen=True)
class AnalysisManifest:
    """Persistent initialisation record (DOW-20, SWING-015, SWING-022)."""

    symbol: str
    timeframe: Timeframe
    broker_server: str | None
    broker_timezone: str
    broker_time_offset_hours: int
    analysis_start_utc: pd.Timestamp
    warmup_bars: int
    data_snapshot_id: str
    created_at: pd.Timestamp
    algorithm_versions: dict[str, str] = field(default_factory=dict)
    atr_parity_status: AtrParityStatus = AtrParityStatus.UNVERIFIED
    checkpoints: tuple[tuple[pd.Timestamp, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "timeframe", Timeframe.parse(self.timeframe))
        object.__setattr__(
            self, "analysis_start_utc", require_utc(self.analysis_start_utc, "analysis_start_utc")
        )
        object.__setattr__(self, "created_at", require_utc(self.created_at, "created_at"))
        object.__setattr__(self, "atr_parity_status", AtrParityStatus(self.atr_parity_status))
        if isinstance(self.warmup_bars, bool) or not isinstance(self.warmup_bars, int):
            raise ValueError("warmup_bars must be an integer")
        if self.warmup_bars < 0:
            raise ValueError("warmup_bars must be >= 0")
        if not self.data_snapshot_id:
            raise ValueError("data_snapshot_id is required (DOW-20)")

    @property
    def live_alerts_allowed(self) -> bool:
        """Live alerts need a passed ATR parity test (SWING-017)."""
        return self.atr_parity_status is AtrParityStatus.PASSED

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form."""
        return {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "broker_server": self.broker_server,
            "broker_timezone": self.broker_timezone,
            "broker_time_offset_hours": self.broker_time_offset_hours,
            "analysis_start_utc": self.analysis_start_utc.strftime(_ISO),
            "warmup_bars": self.warmup_bars,
            "data_snapshot_id": self.data_snapshot_id,
            "created_at": self.created_at.strftime(_ISO),
            "algorithm_versions": dict(sorted(self.algorithm_versions.items())),
            "atr_parity_status": self.atr_parity_status.value,
            "checkpoints": [[ts.strftime(_ISO), ref] for ts, ref in self.checkpoints],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AnalysisManifest:
        """Inverse of ``to_dict``; unknown schema versions are refused."""
        if data.get("schema_version") != MANIFEST_SCHEMA_VERSION:
            raise ValueError(f"Unsupported manifest schema_version {data.get('schema_version')!r}")
        return cls(
            symbol=data["symbol"],
            timeframe=Timeframe.parse(data["timeframe"]),
            broker_server=data.get("broker_server"),
            broker_timezone=data["broker_timezone"],
            broker_time_offset_hours=int(data["broker_time_offset_hours"]),
            analysis_start_utc=pd.Timestamp(data["analysis_start_utc"]),
            warmup_bars=int(data["warmup_bars"]),
            data_snapshot_id=data["data_snapshot_id"],
            created_at=pd.Timestamp(data["created_at"]),
            algorithm_versions=dict(data.get("algorithm_versions", {})),
            atr_parity_status=AtrParityStatus(data.get("atr_parity_status", "UNVERIFIED")),
            checkpoints=tuple(
                (pd.Timestamp(ts), str(ref)) for ts, ref in data.get("checkpoints", [])
            ),
        )


def save_manifest(manifest: AnalysisManifest, path: Path, *, overwrite: bool = False) -> None:
    """Write the manifest atomically; refuse to replace an existing one by default."""
    path = Path(path)
    if path.exists() and not overwrite:
        raise ManifestExistsError(
            f"{path} already exists; the analysis anchor is fixed (DOW-20). Pass "
            "overwrite=True only for a deliberate, documented re-provisioning."
        )
    text = json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False) + "\n"
    atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))


def load_manifest(path: Path) -> AnalysisManifest | None:
    """Read a manifest; None when the file does not exist (caller: UNDETERMINED, no signals)."""
    path = Path(path)
    if not path.is_file():
        return None
    return AnalysisManifest.from_dict(json.loads(path.read_text(encoding="utf-8")))


def new_manifest(
    *,
    symbol: str,
    timeframe: Timeframe | str,
    broker_server: str | None,
    broker_timezone: str,
    broker_time_offset_hours: int,
    analysis_start_utc: datetime,
    frame: pd.DataFrame,
    created_at: datetime,
    warmup_bars: int = DEFAULT_WARMUP_BARS,
    algorithm_versions: dict[str, str] | None = None,
) -> AnalysisManifest:
    """Build a manifest whose snapshot id is computed from ``frame`` (ATR parity UNVERIFIED).

    ``warmup_bars`` defaults to 250 real bars (SWING-015); it is stored so that a restart
    replays with the same warm-up policy (DOW-20).
    """
    return AnalysisManifest(
        symbol=symbol,
        timeframe=Timeframe.parse(timeframe),
        broker_server=broker_server,
        broker_timezone=broker_timezone,
        broker_time_offset_hours=broker_time_offset_hours,
        analysis_start_utc=pd.Timestamp(analysis_start_utc),
        warmup_bars=warmup_bars,
        data_snapshot_id=data_snapshot_id(frame),
        created_at=pd.Timestamp(created_at),
        algorithm_versions=dict(algorithm_versions or {}),
    )
