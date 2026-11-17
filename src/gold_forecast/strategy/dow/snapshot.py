"""Dow Engine checkpoint: resumable state without repainting (DOW-20, SWING-015, SWING-020).

A ``DowSnapshot`` holds the run identity (symbol, timeframe, anchor, Dow and Swing
parameter hashes, tick size), the progress (last processed bar + the same **hash chain**
over processed bars as the Swing snapshot), the FSM state, the ids of the Structural pivots
already consumed, the labeled swings, every protected record (latest version) and the
event log. Resuming verifies that the bars and the consumed pivots are unchanged; if not,
the engine refuses (``BLOCKED``) instead of re-deriving a different past (ENG-32).

JSON round trips are exact (ISO-8601 UTC timestamps, shortest round-trip floats).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.data.storage import atomic_write
from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.fsm import FsmState
from gold_forecast.strategy.dow.models import (
    LabeledSwing,
    ProtectedRole,
    ProtectedStatus,
    ProtectedSwing,
    StructureEvent,
    StructureEventKind,
    StructureLabel,
    TrendState,
)
from gold_forecast.strategy.swing.models import PivotKind

SNAPSHOT_SCHEMA_VERSION = 1


class DowSnapshotError(ValueError):
    """A Dow snapshot cannot be used (wrong identity, unknown schema, inconsistent content)."""


@dataclass(frozen=True)
class DowSnapshot:
    """Resumable Dow state after ``last_bar_time`` (bar index ``last_bar_index``)."""

    symbol: str
    timeframe: Timeframe
    analysis_start_utc: pd.Timestamp
    algorithm_id: str
    params_hash: str
    swing_params_hash: str
    tick_size: float
    last_bar_time: pd.Timestamp
    last_bar_index: int
    chain: str
    state: FsmState
    consumed_swing_ids: tuple[str, ...]
    labeled: tuple[LabeledSwing, ...]
    protected: tuple[ProtectedSwing, ...]
    events: tuple[StructureEvent, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "timeframe", Timeframe.parse(self.timeframe))
        object.__setattr__(
            self, "analysis_start_utc", require_utc(self.analysis_start_utc, "analysis_start")
        )
        object.__setattr__(self, "last_bar_time", require_utc(self.last_bar_time, "last_bar"))
        if self.last_bar_index < 0:
            raise DowSnapshotError("last_bar_index must be >= 0")
        if self.consumed_swing_ids != tuple(s.swing_id for s in self.labeled):
            raise DowSnapshotError("consumed_swing_ids must match the labeled swings")

    def identity(self) -> dict[str, Any]:
        """Fields that must match the run being resumed."""
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "analysis_start_utc": _ts(self.analysis_start_utc),
            "algorithm_id": self.algorithm_id,
            "params_hash": self.params_hash,
            "swing_params_hash": self.swing_params_hash,
            "tick_size": self.tick_size,
        }

    # -- serialisation ----------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form (exact round trip)."""
        st = self.state
        return {
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            **self.identity(),
            "last_bar_time": _ts(self.last_bar_time),
            "last_bar_index": self.last_bar_index,
            "chain": self.chain,
            "state": {
                "trend": st.trend.value,
                "state_since": _opt_ts(st.state_since),
                "transition_from": st.transition_from.value if st.transition_from else None,
                "break_bar_index": st.break_bar_index,
                "trigger_event_id": st.trigger_event_id,
                "active_protection_id": st.active_protection_id,
            },
            "consumed_swing_ids": list(self.consumed_swing_ids),
            "labeled": [_labeled_to_dict(s) for s in self.labeled],
            "protected": [_protected_to_dict(p) for p in self.protected],
            "events": [_event_to_dict(e) for e in self.events],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DowSnapshot:
        """Inverse of ``to_dict``; an unknown schema version is refused."""
        if data.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
            raise DowSnapshotError(
                f"Unsupported Dow snapshot schema_version {data.get('schema_version')!r}"
            )
        try:
            return cls._from_dict(data)
        except DowSnapshotError:
            raise
        except (KeyError, TypeError, ValueError) as exc:  # malformed content (review R3)
            raise DowSnapshotError(f"Malformed Dow snapshot: {exc!r}") from exc

    @classmethod
    def _from_dict(cls, data: dict[str, Any]) -> DowSnapshot:
        st = data["state"]
        try:
            state = FsmState(
                trend=TrendState(st["trend"]),
                state_since=_opt_parse(st["state_since"]),
                transition_from=TrendState(st["transition_from"])
                if st["transition_from"]
                else None,
                break_bar_index=st["break_bar_index"],
                trigger_event_id=st["trigger_event_id"],
                active_protection_id=st["active_protection_id"],
            )
        except ValueError as exc:
            raise DowSnapshotError(f"Inconsistent Dow state in snapshot: {exc}") from exc
        return cls(
            symbol=data["symbol"],
            timeframe=Timeframe.parse(data["timeframe"]),
            analysis_start_utc=_parse_ts(data["analysis_start_utc"]),
            algorithm_id=data["algorithm_id"],
            params_hash=data["params_hash"],
            swing_params_hash=data["swing_params_hash"],
            tick_size=float(data["tick_size"]),
            last_bar_time=_parse_ts(data["last_bar_time"]),
            last_bar_index=int(data["last_bar_index"]),
            chain=data["chain"],
            state=state,
            consumed_swing_ids=tuple(data["consumed_swing_ids"]),
            labeled=tuple(_labeled_from_dict(d) for d in data["labeled"]),
            protected=tuple(_protected_from_dict(d) for d in data["protected"]),
            events=tuple(_event_from_dict(d) for d in data["events"]),
        )


def save_dow_snapshot(snapshot: DowSnapshot, path: Path) -> None:
    """Write ``snapshot`` atomically. Never replaces another run's or a newer checkpoint."""
    path = Path(path)
    existing = load_dow_snapshot(path)
    if existing is not None:
        if existing.identity() != snapshot.identity():
            raise DowSnapshotError(
                f"{path} holds a Dow snapshot of a different run; refusing to overwrite it"
            )
        if existing.last_bar_index > snapshot.last_bar_index:
            raise DowSnapshotError(
                f"{path} is further ahead (bar {existing.last_bar_index}) than the new "
                f"snapshot (bar {snapshot.last_bar_index}); refusing to go back"
            )
    text = json.dumps(snapshot.to_dict(), indent=1, ensure_ascii=False) + "\n"
    atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))


def load_dow_snapshot(path: Path) -> DowSnapshot | None:
    """Read a Dow snapshot; None when the file does not exist."""
    path = Path(path)
    if not path.is_file():
        return None
    return DowSnapshot.from_dict(json.loads(path.read_text(encoding="utf-8")))


# -- helpers ---------------------------------------------------------------------------


def _ts(value: pd.Timestamp) -> str:
    return require_utc(value).isoformat()


def _opt_ts(value: pd.Timestamp | None) -> str | None:
    return None if value is None else _ts(value)


def _parse_ts(value: str) -> pd.Timestamp:
    return require_utc(pd.Timestamp(value), "timestamp")


def _opt_parse(value: str | None) -> pd.Timestamp | None:
    return None if value is None else _parse_ts(value)


def _labeled_to_dict(s: LabeledSwing) -> dict[str, Any]:
    return {
        "swing_id": s.swing_id,
        "kind": s.kind.value,
        "label": s.label.value,
        "price": s.price,
        "pivot_time": _ts(s.pivot_time),
        "pivot_bar_index": s.pivot_bar_index,
        "labeled_at": _ts(s.labeled_at),
        "confirmation_bar_index": s.confirmation_bar_index,
        "sequence": s.sequence,
        "compared_to": s.compared_to,
        "difference": s.difference,
        "epsilon": s.epsilon,
        "in_warmup": s.in_warmup,
    }


def _labeled_from_dict(d: dict[str, Any]) -> LabeledSwing:
    return LabeledSwing(
        swing_id=d["swing_id"],
        kind=PivotKind(d["kind"]),
        label=StructureLabel(d["label"]),
        price=float(d["price"]),
        pivot_time=_parse_ts(d["pivot_time"]),
        pivot_bar_index=int(d["pivot_bar_index"]),
        labeled_at=_parse_ts(d["labeled_at"]),
        confirmation_bar_index=int(d["confirmation_bar_index"]),
        sequence=int(d["sequence"]),
        compared_to=d["compared_to"],
        difference=None if d["difference"] is None else float(d["difference"]),
        epsilon=None if d["epsilon"] is None else float(d["epsilon"]),
        in_warmup=bool(d["in_warmup"]),
    )


def _protected_to_dict(p: ProtectedSwing) -> dict[str, Any]:
    return {
        "protected_id": p.protected_id,
        "role": p.role.value,
        "swing_id": p.swing_id,
        "price": p.price,
        "pivot_time": _ts(p.pivot_time),
        "swing_confirmed_at": _ts(p.swing_confirmed_at),
        "led_to_swing_id": p.led_to_swing_id,
        "designated_at": _ts(p.designated_at),
        "designation_bar_index": p.designation_bar_index,
        "status": p.status.value,
        "violated_at": _opt_ts(p.violated_at),
        "violation_bar_time": _opt_ts(p.violation_bar_time),
        "violation_bar_index": p.violation_bar_index,
        "violation_close": p.violation_close,
        "superseded_at": _opt_ts(p.superseded_at),
        "superseded_by": p.superseded_by,
    }


def _protected_from_dict(d: dict[str, Any]) -> ProtectedSwing:
    return ProtectedSwing(
        protected_id=d["protected_id"],
        role=ProtectedRole(d["role"]),
        swing_id=d["swing_id"],
        price=float(d["price"]),
        pivot_time=_parse_ts(d["pivot_time"]),
        swing_confirmed_at=_parse_ts(d["swing_confirmed_at"]),
        led_to_swing_id=d["led_to_swing_id"],
        designated_at=_parse_ts(d["designated_at"]),
        designation_bar_index=int(d["designation_bar_index"]),
        status=ProtectedStatus(d["status"]),
        violated_at=_opt_parse(d["violated_at"]),
        violation_bar_time=_opt_parse(d["violation_bar_time"]),
        violation_bar_index=d["violation_bar_index"],
        violation_close=None if d["violation_close"] is None else float(d["violation_close"]),
        superseded_at=_opt_parse(d["superseded_at"]),
        superseded_by=d["superseded_by"],
    )


def _event_to_dict(e: StructureEvent) -> dict[str, Any]:
    return {
        "event_id": e.event_id,
        "kind": e.kind.value,
        "event_time": _ts(e.event_time),
        "trigger_bar_time": _ts(e.trigger_bar_time),
        "bar_index": e.bar_index,
        "ordinal": e.ordinal,
        "state_before": e.state_before.value,
        "state_after": e.state_after.value,
        "reason_codes": list(e.reason_codes),
        "reference_id": e.reference_id,
        "reference_price": e.reference_price,
        "trigger_close": e.trigger_close,
        "evidence_swing_ids": list(e.evidence_swing_ids),
        "trigger_event_id": e.trigger_event_id,
    }


def _event_from_dict(d: dict[str, Any]) -> StructureEvent:
    return StructureEvent(
        event_id=d["event_id"],
        kind=StructureEventKind(d["kind"]),
        event_time=_parse_ts(d["event_time"]),
        trigger_bar_time=_parse_ts(d["trigger_bar_time"]),
        bar_index=int(d["bar_index"]),
        ordinal=int(d["ordinal"]),
        state_before=TrendState(d["state_before"]),
        state_after=TrendState(d["state_after"]),
        reason_codes=tuple(d["reason_codes"]),
        reference_id=d["reference_id"],
        reference_price=None if d["reference_price"] is None else float(d["reference_price"]),
        trigger_close=None if d["trigger_close"] is None else float(d["trigger_close"]),
        evidence_swing_ids=tuple(d["evidence_swing_ids"]),
        trigger_event_id=d["trigger_event_id"],
    )
