"""Entry Engine checkpoint: serialisable state for restart / incremental runs (ENG-31/32).

An ``EntrySnapshot`` holds what ``EntryEngine.update`` needs to continue after the last
processed H1 bar without replaying from the analysis anchor:

- identity (symbol, anchor, entry / Dow / Swing / Trendline parameter hashes, tick size,
  candle price basis) - a different identity blocks the resume;
- ``last_bar_index`` / ``last_bar_time`` and the hash chain of the processed bars (the
  Swing ``chain_hash``) - changed history blocks the resume, it is never silently replayed;
- every candidate (latest version), every event and every per-bar record.

Trendline objects are not serialised: on restore they are resolved by id from the
Trendline run of the same bars (``line.at(T)``); a missing / different line blocks the
resume. ``snapshot_problems`` checks internal consistency (ids, events vs statuses, bar
order). JSON only (``to_json`` / ``from_json``, NaN refused): the engine never writes
files - persistence belongs to the runtime (ENG-12, Context 08).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.entry.machine import BarRecord
from gold_forecast.strategy.entry.models import (
    CandidateStatus,
    EntryCandidate,
    EntryEvent,
    EntryEventKind,
    EntryStatus,
    candidate_id,
    entry_event_id,
)
from gold_forecast.strategy.trendline.engine import TrendlineRunResult
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.strategy.trendline.models import Trendline

SCHEMA = "entry_snapshot/v1"


class EntrySnapshotError(ValueError):
    """A snapshot cannot be read or restored (malformed / inconsistent content)."""


def _iso(t: pd.Timestamp | None) -> str | None:
    return None if t is None else require_utc(t).isoformat()


def _ts(v: str | None) -> pd.Timestamp | None:
    return None if v is None else pd.Timestamp(v)


def record_to_dict(rec: BarRecord) -> dict[str, Any]:
    """JSON-safe per-bar record (the filter line is stored by id + version)."""
    line = rec.filter_line
    return {
        "bar_index": rec.bar_index,
        "as_of": _iso(rec.as_of),
        "last_close": rec.last_close,
        "status": rec.status.value,
        "h1_trend": rec.h1_trend.value,
        "h4_trend": None if rec.h4_trend is None else rec.h4_trend.value,
        "h4_as_of": _iso(rec.h4_as_of),
        "side": None if rec.side is None else rec.side.value,
        "eligible": rec.eligible,
        "reasons": list(rec.reasons),
        "source_reasons": [[s, list(r)] for s, r in rec.source_reasons],
        "half_width": rec.half_width,
        "filter_line_id": None if line is None else line.trendline_id,
        "filter_line_version": None if line is None else line.version,
    }


def _resolve_line(
    trendlines: TrendlineRunResult, line_id: str | None, version: int | None, at: pd.Timestamp
) -> Trendline | None:
    if line_id is None:
        return None
    try:
        line = trendlines.line(line_id).at(at)
    except KeyError as exc:
        raise EntrySnapshotError(f"line {line_id} is not in the Trendline run") from exc
    if line is None or line.version != version:
        raise EntrySnapshotError(f"line {line_id} v{version} is not available at {at}")
    return line


def record_from_dict(data: dict[str, Any], trendlines: TrendlineRunResult) -> BarRecord:
    """Rebuild a per-bar record; the filter line is resolved from ``trendlines``."""
    as_of = pd.Timestamp(data["as_of"])
    return BarRecord(
        bar_index=int(data["bar_index"]),
        as_of=as_of,
        last_close=float(data["last_close"]),
        status=EntryStatus(data["status"]),
        h1_trend=TrendState(data["h1_trend"]),
        h4_trend=None if data["h4_trend"] is None else TrendState(data["h4_trend"]),
        h4_as_of=_ts(data["h4_as_of"]),
        side=None if data["side"] is None else Side(data["side"]),
        eligible=bool(data["eligible"]),
        reasons=tuple(str(r) for r in data["reasons"]),
        source_reasons=tuple((str(s), tuple(str(x) for x in r)) for s, r in data["source_reasons"]),
        half_width=None if data["half_width"] is None else float(data["half_width"]),
        filter_line=_resolve_line(
            trendlines, data["filter_line_id"], data["filter_line_version"], as_of
        ),
    )


@dataclass(frozen=True)
class EntrySnapshot:
    """Checkpoint of an entry run after bar ``last_bar_index`` (see module docstring)."""

    identity_fields: tuple[tuple[str, Any], ...]
    last_bar_index: int
    last_bar_time: pd.Timestamp
    chain: str
    candidates: tuple[dict[str, Any], ...]
    events: tuple[dict[str, Any], ...]
    records: tuple[dict[str, Any], ...]
    schema: str = SCHEMA

    def __post_init__(self) -> None:
        object.__setattr__(self, "last_bar_time", require_utc(self.last_bar_time))

    def identity(self) -> dict[str, Any]:
        """Fields that must match the run being resumed."""
        return dict(self.identity_fields)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form (exact round trip)."""
        return {
            "schema": self.schema,
            "identity": self.identity(),
            "last_bar_index": self.last_bar_index,
            "last_bar_time": _iso(self.last_bar_time),
            "chain": self.chain,
            "candidates": list(self.candidates),
            "events": list(self.events),
            "records": list(self.records),
        }

    def to_json(self) -> str:
        """JSON text (sorted keys, NaN / inf refused)."""
        try:
            return json.dumps(self.to_dict(), sort_keys=True, allow_nan=False)
        except ValueError as exc:
            raise EntrySnapshotError(f"snapshot holds a non-finite number: {exc}") from exc

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EntrySnapshot:
        """Parse ``to_dict`` output; malformed content -> ``EntrySnapshotError``."""
        try:
            if data["schema"] != SCHEMA:
                raise EntrySnapshotError(f"unknown snapshot schema {data['schema']!r}")
            return cls(
                identity_fields=tuple(sorted(dict(data["identity"]).items())),
                last_bar_index=int(data["last_bar_index"]),
                last_bar_time=pd.Timestamp(data["last_bar_time"]),
                chain=str(data["chain"]),
                candidates=tuple(dict(c) for c in data["candidates"]),
                events=tuple(dict(e) for e in data["events"]),
                records=tuple(dict(r) for r in data["records"]),
            )
        except EntrySnapshotError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise EntrySnapshotError(f"malformed entry snapshot: {exc}") from exc

    @classmethod
    def from_json(cls, text: str) -> EntrySnapshot:
        """Parse ``to_json`` output (NaN / inf refused)."""

        def _no_constants(name: str) -> Any:
            raise EntrySnapshotError(f"non-finite number {name} in snapshot JSON")

        try:
            data = json.loads(text, parse_constant=_no_constants)
        except json.JSONDecodeError as exc:
            raise EntrySnapshotError(f"invalid snapshot JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise EntrySnapshotError("snapshot JSON must be an object")
        return cls.from_dict(data)

    def restore(
        self, trendlines: TrendlineRunResult
    ) -> tuple[tuple[EntryCandidate, ...], tuple[EntryEvent, ...], tuple[BarRecord, ...]]:
        """Rebuild candidates, events and records; any problem -> ``EntrySnapshotError``."""
        try:
            candidates = tuple(
                EntryCandidate.from_dict(
                    c,
                    _resolve_line(
                        trendlines,
                        c["trendline_id"],
                        c["trendline_version"],
                        pd.Timestamp(c["created_at"]),
                    ),
                )
                for c in self.candidates
            )
            events = tuple(EntryEvent.from_dict(e) for e in self.events)
            records = tuple(record_from_dict(r, trendlines) for r in self.records)
        except EntrySnapshotError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise EntrySnapshotError(f"snapshot content cannot be restored: {exc}") from exc
        problems = snapshot_problems(self, candidates, events, records)
        if problems:
            raise EntrySnapshotError("; ".join(problems[:10]))
        return candidates, events, records


def _bar_length(ident: dict) -> pd.Timedelta:
    """Bar length of the snapshot's execution timeframe (H1, or M15 - DEC-M15-001)."""
    try:
        return Timeframe.parse(ident.get("timeframe", Timeframe.H1.value)).duration
    except ValueError:
        return Timeframe.H1.duration


def snapshot_problems(
    snap: EntrySnapshot,
    candidates: tuple[EntryCandidate, ...],
    events: tuple[EntryEvent, ...],
    records: tuple[BarRecord, ...],
) -> list[str]:
    """Internal consistency of a restored checkpoint (empty list = consistent)."""
    problems: list[str] = []
    ident = snap.identity()
    symbol = ident.get("symbol")
    if [r.bar_index for r in records] != list(range(snap.last_bar_index + 1)):
        problems.append("records do not cover bars 0..last_bar_index in order")
    elif records and records[-1].as_of != snap.last_bar_time + _bar_length(ident):
        problems.append("last record does not close at last_bar_time + one bar")
    by_id: dict[str, EntryCandidate] = {}
    for c in candidates:
        expected = candidate_id(symbol, c.timeframe, c.side, c.source, c.reference_key)
        if c.symbol != symbol or c.candidate_id != expected:
            problems.append(f"candidate {c.candidate_id} id / symbol mismatch")
        if c.config_hash != ident.get("params_hash"):
            problems.append(f"candidate {c.candidate_id} built with other parameters")
        if c.created_bar_index > snap.last_bar_index or (
            c.ended_bar_index is not None and c.ended_bar_index > snap.last_bar_index
        ):
            problems.append(f"candidate {c.candidate_id} refers to unprocessed bars")
        by_id[c.candidate_id] = c
    created: set[str] = set()
    ended: set[str] = set()
    for e in events:
        cand = by_id.get(e.candidate_id)
        if cand is None:
            problems.append(f"event {e.event_id} refers to an unknown candidate")
            continue
        if e.event_id != entry_event_id(symbol, e.kind, e.candidate_id, e.event_time):
            problems.append(f"event {e.event_id} id mismatch")
        if e.kind is EntryEventKind.CANDIDATE_CREATED:
            if e.event_time != cand.created_at:
                problems.append(f"creation event of {cand.candidate_id} at the wrong time")
            created.add(e.candidate_id)
        else:
            if cand.status is CandidateStatus.ACTIVE or e.event_time != cand.ended_at:
                problems.append(f"end event of {cand.candidate_id} contradicts its status")
            ended.add(e.candidate_id)
    if created != set(by_id):
        problems.append("every candidate needs exactly one creation event")
    if ended != {cid for cid, c in by_id.items() if c.status is not CandidateStatus.ACTIVE}:
        problems.append("ended candidates and end events do not match")
    return problems
