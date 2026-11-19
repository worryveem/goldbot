"""Trendline Engine checkpoint: resumable state without repainting (TREND-004, TREND-006, ENG-32).

A ``TrendlineSnapshot`` holds the run identity (symbol, timeframe, anchor, trendline / Dow /
Swing parameter hashes, tick size), the progress (last processed bar + the same **hash
chain** over processed bars as the Swing and Dow snapshots), the content of the labeled
swings and the ids of the Dow state changes already consumed, every line record (latest
version), every candidate record and the event log. Resuming verifies that the bars, the
consumed swings and the consumed Dow state changes are unchanged; if not, the engine refuses
(``BLOCKED``) instead of re-deriving a different past.

JSON round trips are exact (ISO-8601 UTC timestamps, shortest round-trip floats).
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.data.storage import atomic_write
from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.trendline.models import (
    AnchorTriple,
    CandidateOutcome,
    Trendline,
    TrendlineCandidate,
    TrendlineDirection,
    TrendlineEvent,
    TrendlineEventKind,
    TrendlineStatus,
    trendline_id,
)

SNAPSHOT_SCHEMA_VERSION = 1


class TrendlineSnapshotError(ValueError):
    """A trendline snapshot cannot be used (unknown schema, malformed content)."""


@dataclass(frozen=True)
class TrendlineSnapshot:
    """Resumable trendline state after ``last_bar_time`` (bar index ``last_bar_index``)."""

    symbol: str
    timeframe: Timeframe
    analysis_start_utc: pd.Timestamp
    algorithm_id: str
    params_hash: str
    dow_params_hash: str
    swing_params_hash: str
    tick_size: float
    last_bar_time: pd.Timestamp
    last_bar_index: int
    chain: str
    consumed_swing_keys: tuple[tuple, ...]
    consumed_dow_change_ids: tuple[str, ...]
    lines: tuple[Trendline, ...]
    candidates: tuple[TrendlineCandidate, ...]
    events: tuple[TrendlineEvent, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "timeframe", Timeframe.parse(self.timeframe))
        object.__setattr__(
            self, "analysis_start_utc", require_utc(self.analysis_start_utc, "analysis_start")
        )
        object.__setattr__(self, "last_bar_time", require_utc(self.last_bar_time, "last_bar"))
        object.__setattr__(
            self, "consumed_swing_keys", tuple(tuple(k) for k in self.consumed_swing_keys)
        )
        if self.last_bar_index < 0:
            raise TrendlineSnapshotError("last_bar_index must be >= 0")

    def identity(self) -> dict[str, Any]:
        """Fields that must match the run being resumed."""
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "analysis_start_utc": _ts(self.analysis_start_utc),
            "algorithm_id": self.algorithm_id,
            "params_hash": self.params_hash,
            "dow_params_hash": self.dow_params_hash,
            "swing_params_hash": self.swing_params_hash,
            "tick_size": self.tick_size,
        }

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form (exact round trip)."""
        return {
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            **self.identity(),
            "last_bar_time": _ts(self.last_bar_time),
            "last_bar_index": self.last_bar_index,
            "chain": self.chain,
            "consumed_swing_keys": [list(k) for k in self.consumed_swing_keys],
            "consumed_dow_change_ids": list(self.consumed_dow_change_ids),
            "lines": [_line_to_dict(x) for x in self.lines],
            "candidates": [_candidate_to_dict(c) for c in self.candidates],
            "events": [_event_to_dict(e) for e in self.events],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrendlineSnapshot:
        """Inverse of ``to_dict``; unknown schema or malformed content is refused."""
        if data.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
            raise TrendlineSnapshotError(
                f"Unsupported trendline snapshot schema_version {data.get('schema_version')!r}"
            )
        try:
            return cls(
                symbol=data["symbol"],
                timeframe=Timeframe.parse(data["timeframe"]),
                analysis_start_utc=_parse_ts(data["analysis_start_utc"]),
                algorithm_id=data["algorithm_id"],
                params_hash=data["params_hash"],
                dow_params_hash=data["dow_params_hash"],
                swing_params_hash=data["swing_params_hash"],
                tick_size=float(data["tick_size"]),
                last_bar_time=_parse_ts(data["last_bar_time"]),
                last_bar_index=int(data["last_bar_index"]),
                chain=data["chain"],
                consumed_swing_keys=tuple(tuple(k) for k in data["consumed_swing_keys"]),
                consumed_dow_change_ids=tuple(data["consumed_dow_change_ids"]),
                lines=tuple(_line_from_dict(d) for d in data["lines"]),
                candidates=tuple(_candidate_from_dict(d) for d in data["candidates"]),
                events=tuple(_event_from_dict(d) for d in data["events"]),
            )
        except TrendlineSnapshotError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise TrendlineSnapshotError(f"Malformed trendline snapshot: {exc!r}") from exc


def snapshot_problems(snap: TrendlineSnapshot) -> list[str]:
    """Internal consistency of a checkpoint (fail closed on a corrupted file)."""
    out: list[str] = []
    active = Counter(x.direction for x in snap.lines if x.status is TrendlineStatus.ACTIVE)
    if any(count > 1 for count in active.values()):
        out.append("more than one active line per direction (TREND-004)")
    pending = Counter(c.direction for c in snap.candidates if c.outcome is CandidateOutcome.PENDING)
    if any(count > 1 for count in pending.values()):
        out.append("more than one pending candidate per direction")
    ids = [x.trendline_id for x in snap.lines]
    if len(set(ids)) != len(ids):
        out.append("duplicate line ids")
    cand_ids = {c.candidate_id for c in snap.candidates}
    born = {c.candidate_id for c in snap.candidates if c.outcome is CandidateOutcome.BORN}
    if set(ids) != born or not set(ids) <= cand_ids:
        out.append("lines and BORN candidates disagree")
    for direction in TrendlineDirection:
        versions = [x.version for x in snap.lines if x.direction is direction]
        if versions != list(range(1, len(versions) + 1)):
            out.append(f"{direction} versions are not 1..n in birth order")
    last = snap.last_bar_index
    if any(e.bar_index > last for e in snap.events) or any(
        x.available_bar_index > last for x in snap.lines
    ):
        out.append("events or lines beyond the last processed bar")
    keys = [(e.bar_index, e.ordinal) for e in snap.events]
    if keys != sorted(keys) or len(set(keys)) != len(keys):
        out.append("events are not in availability order")
    if any(c.anchors.anchors_confirmed_bar_index > last for c in snap.candidates):
        out.append("candidates beyond the last processed bar")
    out.extend(_anchor_problems(snap))
    return out


def _anchor_problems(snap: TrendlineSnapshot) -> list[str]:
    """Every candidate / line must be rebuildable from the consumed swings (review R2).

    The anchors stored in a checkpoint are compared with the labeled swings it consumed:
    three consecutive pivots, same prices, pivot bars, anchor_2 label and confirmation bar,
    the deterministic id, and a line identical to the candidate it was born from. A
    checkpoint edited by hand or partly written would otherwise resume with different lines
    than a continuous run (repaint after restart).
    """
    out: list[str] = []
    # consumed key = (swing_id, kind, label, price, pivot_bar_index, confirmation_bar_index)
    order = [k[0] for k in snap.consumed_swing_keys]
    keys = {k[0]: k for k in snap.consumed_swing_keys}
    candidates = {c.candidate_id: c for c in snap.candidates}
    for c in snap.candidates:
        a = c.anchors
        where = f"candidate {c.candidate_id}"
        ids = [a.anchor_1_id, a.pivot_mid_id, a.anchor_2_id]
        if not all(i in keys for i in ids):
            out.append(f"{where} refers to unconsumed swings")
            continue
        start = order.index(a.anchor_1_id)
        if order[start : start + 3] != ids:
            out.append(f"{where}: anchors are not three consecutive Structural pivots")
        expected = [
            (a.anchor_1_price, a.anchor_1_bar_index),
            (a.pivot_mid_price, a.pivot_mid_bar_index),
            (a.anchor_2_price, a.anchor_2_bar_index),
        ]
        if [(keys[i][3], keys[i][4]) for i in ids] != expected:
            out.append(f"{where}: anchor prices / bars differ from the consumed swings")
        k2 = keys[a.anchor_2_id]
        kind = "LOW" if a.direction is TrendlineDirection.BULL else "HIGH"
        if (k2[1], k2[2], k2[5]) != (kind, a.anchor_2_label, a.anchors_confirmed_bar_index):
            out.append(f"{where}: anchor_2 kind / label / confirmation differ (TREND-008)")
        if c.opened_bar_index != a.anchors_confirmed_bar_index:
            out.append(f"{where}: opened on another bar than the anchor_2 confirmation")
        if c.candidate_id != trendline_id(c.symbol, c.timeframe, a.direction, *ids):
            out.append(f"{where}: id is not the deterministic id of its anchors")
    for line in snap.lines:
        cand = candidates.get(line.trendline_id)
        if cand is None or cand.anchors != line.anchors:
            out.append(f"line {line.trendline_id}: anchors differ from its candidate")
    return out


def save_trendline_snapshot(snapshot: TrendlineSnapshot, path: Path) -> None:
    """Write ``snapshot`` atomically. Never replaces another run's or a newer checkpoint."""
    path = Path(path)
    existing = load_trendline_snapshot(path)
    if existing is not None:
        if existing.identity() != snapshot.identity():
            raise TrendlineSnapshotError(
                f"{path} holds a trendline snapshot of a different run; refusing to overwrite it"
            )
        if existing.last_bar_index > snapshot.last_bar_index:
            raise TrendlineSnapshotError(
                f"{path} is further ahead (bar {existing.last_bar_index}) than the new "
                f"snapshot (bar {snapshot.last_bar_index}); refusing to go back"
            )
    text = json.dumps(snapshot.to_dict(), indent=1, ensure_ascii=False) + "\n"
    atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))


def load_trendline_snapshot(path: Path) -> TrendlineSnapshot | None:
    """Read a trendline snapshot; None when the file does not exist."""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TrendlineSnapshotError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise TrendlineSnapshotError(f"{path} does not hold a snapshot object")
    return TrendlineSnapshot.from_dict(data)


# -- helpers ---------------------------------------------------------------------------


def _ts(value: pd.Timestamp) -> str:
    return require_utc(value).isoformat()


def _opt_ts(value: pd.Timestamp | None) -> str | None:
    return None if value is None else _ts(value)


def _parse_ts(value: str) -> pd.Timestamp:
    return require_utc(pd.Timestamp(value), "timestamp")


def _opt_parse(value: str | None) -> pd.Timestamp | None:
    return None if value is None else _parse_ts(value)


def _opt_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _anchors_to_dict(a: AnchorTriple) -> dict[str, Any]:
    return {
        "direction": a.direction.value,
        "anchor_1_id": a.anchor_1_id,
        "anchor_1_price": a.anchor_1_price,
        "anchor_1_bar_index": a.anchor_1_bar_index,
        "anchor_1_pivot_time": _ts(a.anchor_1_pivot_time),
        "pivot_mid_id": a.pivot_mid_id,
        "pivot_mid_price": a.pivot_mid_price,
        "pivot_mid_bar_index": a.pivot_mid_bar_index,
        "anchor_2_id": a.anchor_2_id,
        "anchor_2_price": a.anchor_2_price,
        "anchor_2_bar_index": a.anchor_2_bar_index,
        "anchor_2_pivot_time": _ts(a.anchor_2_pivot_time),
        "anchor_2_label": a.anchor_2_label,
        "anchors_confirmed_at": _ts(a.anchors_confirmed_at),
        "anchors_confirmed_bar_index": a.anchors_confirmed_bar_index,
    }


def _anchors_from_dict(d: dict[str, Any]) -> AnchorTriple:
    return AnchorTriple(
        direction=TrendlineDirection(d["direction"]),
        anchor_1_id=d["anchor_1_id"],
        anchor_1_price=float(d["anchor_1_price"]),
        anchor_1_bar_index=int(d["anchor_1_bar_index"]),
        anchor_1_pivot_time=_parse_ts(d["anchor_1_pivot_time"]),
        pivot_mid_id=d["pivot_mid_id"],
        pivot_mid_price=float(d["pivot_mid_price"]),
        pivot_mid_bar_index=int(d["pivot_mid_bar_index"]),
        anchor_2_id=d["anchor_2_id"],
        anchor_2_price=float(d["anchor_2_price"]),
        anchor_2_bar_index=int(d["anchor_2_bar_index"]),
        anchor_2_pivot_time=_parse_ts(d["anchor_2_pivot_time"]),
        anchor_2_label=d["anchor_2_label"],
        anchors_confirmed_at=_parse_ts(d["anchors_confirmed_at"]),
        anchors_confirmed_bar_index=int(d["anchors_confirmed_bar_index"]),
    )


def _line_to_dict(x: Trendline) -> dict[str, Any]:
    return {
        "trendline_id": x.trendline_id,
        "version": x.version,
        "symbol": x.symbol,
        "timeframe": x.timeframe.value,
        "anchors": _anchors_to_dict(x.anchors),
        "break_bar_index": x.break_bar_index,
        "break_bar_time": _ts(x.break_bar_time),
        "break_close": x.break_close,
        "break_prerequisite_time": _ts(x.break_prerequisite_time),
        "available_at": _ts(x.available_at),
        "available_bar_index": x.available_bar_index,
        "dow_state_at_birth": x.dow_state_at_birth.value,
        "born_active": x.born_active,
        "status": x.status.value,
        "status_changed_at": _opt_ts(x.status_changed_at),
        "status_bar_index": x.status_bar_index,
        "status_reason": x.status_reason,
        "superseded_by": x.superseded_by,
        "break_line_value": x.break_line_value,
        "break_trigger_close": x.break_trigger_close,
        "rule_version": x.rule_version,
        "config_hash": x.config_hash,
    }


def _line_from_dict(d: dict[str, Any]) -> Trendline:
    return Trendline(
        trendline_id=d["trendline_id"],
        version=int(d["version"]),
        symbol=d["symbol"],
        timeframe=Timeframe.parse(d["timeframe"]),
        anchors=_anchors_from_dict(d["anchors"]),
        break_bar_index=int(d["break_bar_index"]),
        break_bar_time=_parse_ts(d["break_bar_time"]),
        break_close=float(d["break_close"]),
        break_prerequisite_time=_parse_ts(d["break_prerequisite_time"]),
        available_at=_parse_ts(d["available_at"]),
        available_bar_index=int(d["available_bar_index"]),
        dow_state_at_birth=TrendState(d["dow_state_at_birth"]),
        born_active=bool(d["born_active"]),
        status=TrendlineStatus(d["status"]),
        status_changed_at=_opt_parse(d["status_changed_at"]),
        status_bar_index=d["status_bar_index"],
        status_reason=d["status_reason"],
        superseded_by=d["superseded_by"],
        break_line_value=_opt_float(d["break_line_value"]),
        break_trigger_close=_opt_float(d["break_trigger_close"]),
        rule_version=d["rule_version"],
        config_hash=d["config_hash"],
    )


def _candidate_to_dict(c: TrendlineCandidate) -> dict[str, Any]:
    return {
        "candidate_id": c.candidate_id,
        "symbol": c.symbol,
        "timeframe": c.timeframe.value,
        "anchors": _anchors_to_dict(c.anchors),
        "opened_at": _ts(c.opened_at),
        "opened_bar_index": c.opened_bar_index,
        "outcome": c.outcome.value,
        "closed_at": _opt_ts(c.closed_at),
        "closed_bar_index": c.closed_bar_index,
    }


def _candidate_from_dict(d: dict[str, Any]) -> TrendlineCandidate:
    return TrendlineCandidate(
        candidate_id=d["candidate_id"],
        symbol=d["symbol"],
        timeframe=Timeframe.parse(d["timeframe"]),
        anchors=_anchors_from_dict(d["anchors"]),
        opened_at=_parse_ts(d["opened_at"]),
        opened_bar_index=int(d["opened_bar_index"]),
        outcome=CandidateOutcome(d["outcome"]),
        closed_at=_opt_parse(d["closed_at"]),
        closed_bar_index=d["closed_bar_index"],
    )


def _event_to_dict(e: TrendlineEvent) -> dict[str, Any]:
    return {
        "event_id": e.event_id,
        "kind": e.kind.value,
        "direction": e.direction.value,
        "event_time": _ts(e.event_time),
        "bar_index": e.bar_index,
        "ordinal": e.ordinal,
        "reference_id": e.reference_id,
        "reason_codes": list(e.reason_codes),
        "line_value": e.line_value,
        "price_used": e.price_used,
        "dow_state": e.dow_state.value if e.dow_state else None,
    }


def _event_from_dict(d: dict[str, Any]) -> TrendlineEvent:
    return TrendlineEvent(
        event_id=d["event_id"],
        kind=TrendlineEventKind(d["kind"]),
        direction=TrendlineDirection(d["direction"]),
        event_time=_parse_ts(d["event_time"]),
        bar_index=int(d["bar_index"]),
        ordinal=int(d["ordinal"]),
        reference_id=d["reference_id"],
        reason_codes=tuple(d["reason_codes"]),
        line_value=_opt_float(d["line_value"]),
        price_used=_opt_float(d["price_used"]),
        dow_state=TrendState(d["dow_state"]) if d["dow_state"] else None,
    )
