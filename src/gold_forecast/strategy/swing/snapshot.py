"""Swing Engine checkpoint: serialisable state to resume without repainting (SWING-015, SWING-020).

A ``SwingSnapshot`` holds the identity of the run (symbol, timeframe, anchor, warm-up,
algorithm, parameters, manifest snapshot id, symbol spec), the progress (last processed
bar and a **hash chain** over every processed bar) and, per level, the machine state, all
confirmed pivots in order and the event log. Resuming verifies that the candles from the
anchor to the last processed bar still hash to the same chain: if history changed (for
example a terminal that had not finished syncing, Q-097), the engine refuses to continue
instead of silently re-deriving different pivots (SWING-008, fail closed).

JSON round trips are exact: timestamps are written as ISO-8601 UTC and floats with
Python's shortest round-trip representation, so a resumed run computes bit-identical
thresholds.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.quality import REQUIRED_COLUMNS
from gold_forecast.data.storage import atomic_write
from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.swing.models import (
    EventKind,
    Extreme,
    LevelResult,
    LevelState,
    Phase,
    PivotKind,
    SwingEvent,
    SwingLevel,
    SwingPivot,
)

SNAPSHOT_SCHEMA_VERSION = 1
CHAIN_SEED = hashlib.sha256(b"gold_forecast.swing.chain/v1").hexdigest()


class SnapshotError(ValueError):
    """A snapshot cannot be used (wrong identity, unknown schema, inconsistent content)."""


def chain_hash(frame: pd.DataFrame, seed: str = CHAIN_SEED) -> str:
    """Hash chain over candle rows: ``h_i = sha256(h_{i-1} || open_time || values)``.

    Each step depends on the previous digest, so the result identifies the exact
    sequence of bars (open times and ``REQUIRED_COLUMNS`` as float64).
    """
    times = np.asarray(pd.DatetimeIndex(frame.index).as_unit("ns").asi8, dtype="<i8")
    values = np.ascontiguousarray(frame[list(REQUIRED_COLUMNS)].to_numpy("float64"))
    digest = bytes.fromhex(seed)
    for ts, row in zip(times, values, strict=True):
        digest = hashlib.sha256(digest + ts.tobytes() + row.tobytes()).digest()
    return digest.hex()


@dataclass(frozen=True)
class SwingSnapshot:
    """Resumable Swing Engine state after ``last_bar_time`` (index ``last_bar_index``)."""

    symbol: str
    timeframe: Timeframe
    analysis_start_utc: pd.Timestamp
    warmup_bars: int
    algorithm_id: str
    params_hash: str
    manifest_snapshot_id: str
    spec_hash: str
    tick_size: float
    last_bar_time: pd.Timestamp
    last_bar_index: int
    chain: str
    levels: tuple[LevelResult, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "timeframe", Timeframe.parse(self.timeframe))
        object.__setattr__(
            self, "analysis_start_utc", require_utc(self.analysis_start_utc, "analysis_start")
        )
        object.__setattr__(self, "last_bar_time", require_utc(self.last_bar_time, "last_bar"))
        if self.last_bar_index < 0:
            raise SnapshotError("last_bar_index must be >= 0")
        if [lvl.level for lvl in self.levels] != list(SwingLevel):
            raise SnapshotError("A snapshot must hold MINOR then STRUCTURAL level states")

    @property
    def bars_processed(self) -> int:
        """Number of bars processed since the anchor."""
        return self.last_bar_index + 1

    def identity(self) -> dict[str, Any]:
        """Fields that must match the run being resumed."""
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "analysis_start_utc": _ts(self.analysis_start_utc),
            "warmup_bars": self.warmup_bars,
            "algorithm_id": self.algorithm_id,
            "params_hash": self.params_hash,
            "manifest_snapshot_id": self.manifest_snapshot_id,
            "spec_hash": self.spec_hash,
        }

    def level(self, level: SwingLevel) -> LevelResult:
        """State of ``level``."""
        return self.levels[list(SwingLevel).index(level)]

    # -- serialisation ----------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form (exact round trip)."""
        return {
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            **self.identity(),
            "tick_size": self.tick_size,
            "last_bar_time": _ts(self.last_bar_time),
            "last_bar_index": self.last_bar_index,
            "chain": self.chain,
            "levels": [_level_to_dict(lvl) for lvl in self.levels],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SwingSnapshot:
        """Inverse of ``to_dict``; an unknown schema version is refused."""
        if data.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
            raise SnapshotError(
                f"Unsupported snapshot schema_version {data.get('schema_version')!r}"
            )
        timeframe = Timeframe.parse(data["timeframe"])
        return cls(
            symbol=data["symbol"],
            timeframe=timeframe,
            analysis_start_utc=_parse_ts(data["analysis_start_utc"]),
            warmup_bars=int(data["warmup_bars"]),
            algorithm_id=data["algorithm_id"],
            params_hash=data["params_hash"],
            manifest_snapshot_id=data["manifest_snapshot_id"],
            spec_hash=data["spec_hash"],
            tick_size=float(data["tick_size"]),
            last_bar_time=_parse_ts(data["last_bar_time"]),
            last_bar_index=int(data["last_bar_index"]),
            chain=data["chain"],
            levels=tuple(
                _level_from_dict(item, data["symbol"], timeframe) for item in data["levels"]
            ),
        )


def save_snapshot(snapshot: SwingSnapshot, path: Path) -> None:
    """Write ``snapshot`` atomically. Replacing a checkpoint is allowed only by a later one
    of the same run (same identity); a different or older snapshot is refused."""
    path = Path(path)
    existing = load_snapshot(path)
    if existing is not None:
        if existing.identity() != snapshot.identity():
            raise SnapshotError(
                f"{path} holds a snapshot of a different run (anchor/algorithm/manifest); "
                "refusing to overwrite it"
            )
        if existing.last_bar_index > snapshot.last_bar_index:
            raise SnapshotError(
                f"{path} is further ahead (bar {existing.last_bar_index}) than the new "
                f"snapshot (bar {snapshot.last_bar_index}); refusing to go back"
            )
    text = json.dumps(snapshot.to_dict(), indent=1, ensure_ascii=False) + "\n"
    atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))


def load_snapshot(path: Path) -> SwingSnapshot | None:
    """Read a snapshot; None when the file does not exist."""
    path = Path(path)
    if not path.is_file():
        return None
    return SwingSnapshot.from_dict(json.loads(path.read_text(encoding="utf-8")))


# -- helpers ---------------------------------------------------------------------------


def _ts(value: pd.Timestamp) -> str:
    return require_utc(value).isoformat()


def _parse_ts(value: str) -> pd.Timestamp:
    return require_utc(pd.Timestamp(value), "timestamp")


def _extreme_to_dict(ext: Extreme | None) -> dict[str, Any] | None:
    if ext is None:
        return None
    return {"price": ext.price, "time": _ts(ext.time), "atr": ext.atr, "bar_index": ext.bar_index}


def _extreme_from_dict(data: dict[str, Any] | None) -> Extreme | None:
    if data is None:
        return None
    return Extreme(
        price=float(data["price"]),
        time=_parse_ts(data["time"]),
        atr=float(data["atr"]),
        bar_index=int(data["bar_index"]),
    )


def _pivot_to_dict(p: SwingPivot) -> dict[str, Any]:
    return {
        "swing_id": p.swing_id,
        "kind": p.kind.value,
        "price": p.price,
        "pivot_time": _ts(p.pivot_time),
        "pivot_bar_index": p.pivot_bar_index,
        "confirmed_time": _ts(p.confirmed_time),
        "confirmation_bar_time": _ts(p.confirmation_bar_time),
        "confirmation_bar_index": p.confirmation_bar_index,
        "confirmation_close": p.confirmation_close,
        "threshold": p.threshold,
        "atr_at_pivot": p.atr_at_pivot,
        "k": p.k,
        "sequence": p.sequence,
        "bootstrap": p.bootstrap,
        "in_warmup": p.in_warmup,
        "crosses_long_unclassified_gap": p.crosses_long_unclassified_gap,
        "algorithm_id": p.algorithm_id,
        "params_hash": p.params_hash,
        "atr_source": p.atr_source,
        "atr_parity_status": p.atr_parity_status,
    }


def _pivot_from_dict(
    d: dict[str, Any], symbol: str, timeframe: Timeframe, level: SwingLevel
) -> SwingPivot:
    return SwingPivot(
        swing_id=d["swing_id"],
        symbol=symbol,
        timeframe=timeframe,
        level=level,
        kind=PivotKind(d["kind"]),
        price=float(d["price"]),
        pivot_time=_parse_ts(d["pivot_time"]),
        pivot_bar_index=int(d["pivot_bar_index"]),
        confirmed_time=_parse_ts(d["confirmed_time"]),
        confirmation_bar_time=_parse_ts(d["confirmation_bar_time"]),
        confirmation_bar_index=int(d["confirmation_bar_index"]),
        confirmation_close=float(d["confirmation_close"]),
        threshold=float(d["threshold"]),
        atr_at_pivot=float(d["atr_at_pivot"]),
        k=float(d["k"]),
        sequence=int(d["sequence"]),
        bootstrap=bool(d["bootstrap"]),
        in_warmup=bool(d["in_warmup"]),
        crosses_long_unclassified_gap=bool(d["crosses_long_unclassified_gap"]),
        algorithm_id=d["algorithm_id"],
        params_hash=d["params_hash"],
        atr_source=d["atr_source"],
        atr_parity_status=d["atr_parity_status"],
    )


def _level_to_dict(lvl: LevelResult) -> dict[str, Any]:
    st = lvl.state
    return {
        "level": lvl.level.value,
        "k": lvl.k,
        "state": {
            "phase": st.phase.value,
            "run_high": _extreme_to_dict(st.run_high),
            "run_low": _extreme_to_dict(st.run_low),
            "candidate": _extreme_to_dict(st.candidate),
            "last_kind": st.last_kind.value if st.last_kind else None,
            "paused": st.paused,
        },
        "pivots": [_pivot_to_dict(p) for p in lvl.pivots],
        "events": [
            {
                "kind": e.kind.value,
                "bar_time": _ts(e.bar_time),
                "bar_index": e.bar_index,
                "reason": e.reason,
            }
            for e in lvl.events
        ],
    }


def _level_from_dict(d: dict[str, Any], symbol: str, timeframe: Timeframe) -> LevelResult:
    level = SwingLevel(d["level"])
    st = d["state"]
    state = LevelState(
        phase=Phase(st["phase"]),
        run_high=_extreme_from_dict(st["run_high"]),
        run_low=_extreme_from_dict(st["run_low"]),
        candidate=_extreme_from_dict(st["candidate"]),
        last_kind=PivotKind(st["last_kind"]) if st["last_kind"] else None,
        paused=bool(st["paused"]),
    )
    return LevelResult(
        symbol=symbol,
        timeframe=timeframe,
        level=level,
        k=float(d["k"]),
        pivots=tuple(_pivot_from_dict(p, symbol, timeframe, level) for p in d["pivots"]),
        events=tuple(
            SwingEvent(
                level=level,
                kind=EventKind(e["kind"]),
                bar_time=_parse_ts(e["bar_time"]),
                bar_index=int(e["bar_index"]),
                reason=e["reason"],
            )
            for e in d["events"]
        ),
        state=state,
    )
