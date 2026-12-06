"""Durable trendline state of the live run (TL2-018, DEC-STRAT-002 §7).

The strategy state is a pure function of the closed bars from the manifest anchor plus the
touches of the Signal ledger, so a restart recomputes it. ``TrendlineStore`` additionally
writes ``trendlines.json`` (atomic) after each analysis - the dashboard reads it - and the
next analysis is checked against it: every stored line must come back with the same anchors,
equation and birth, and its stored history must be a prefix of the new one (an INVALIDATED /
SUPERSEDED line never becomes active again). Any difference is a repaint and blocks the run
(fail closed) instead of being silently accepted.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from gold_forecast.runtime.files import atomic_write_json, read_json_file
from gold_forecast.strategy.tl.engine import TlRunResult

FILE_NAME = "trendlines.json"
_GEOMETRY = ("direction", "a", "b", "c", "d_bar_index", "d_time", "created_at", "equation")


class TrendlineStoreError(ValueError):
    """``trendlines.json`` exists but cannot be read as a trendline snapshot."""


def repaint_problems(run: TlRunResult, previous: dict[str, Any] | None) -> tuple[str, ...]:
    """Differences between ``run`` and a stored snapshot of the same anchor (empty = none)."""
    if not previous:
        return ()
    if previous.get("schema") != "tl_strategy/v1":
        return ("trendline_store_schema",)
    if (
        previous.get("symbol") != run.symbol
        or previous.get("timeframe") != run.timeframe.value
        or previous.get("config_hash") != run.config_hash
    ):
        return ()  # another identity: not comparable (new rules / anchor -> new snapshot)
    start = None if run.analysis_start_utc is None else run.analysis_start_utc.isoformat()
    if previous.get("analysis_start_utc") != start:
        return ()
    current = {ln.line_id: ln.to_dict() for ln in run.trendlines}
    problems: list[str] = []
    for old in previous.get("lines", []):
        lid = old.get("line_id")
        new = current.get(lid)
        if new is None:
            problems.append(f"trendline_repaint:missing:{lid}")
            continue
        if any(old.get(k) != new.get(k) for k in _GEOMETRY):
            problems.append(f"trendline_repaint:geometry:{lid}")
            continue
        old_h, new_h = old.get("history", []), new["history"]
        if new_h[: len(old_h)] != old_h:
            problems.append(f"trendline_repaint:history:{lid}")
    return tuple(problems)


class TrendlineStore:
    """``<runtime dir>/trendlines.json`` of one live run."""

    def __init__(self, directory: str | Path) -> None:
        self.path = Path(directory) / FILE_NAME

    def load(self) -> dict[str, Any] | None:
        data = read_json_file(self.path)
        if data is not None and not isinstance(data, dict):
            raise TrendlineStoreError(f"{self.path} is not a JSON object")
        return data

    def save(self, run: TlRunResult) -> None:
        atomic_write_json(self.path, run.to_view(max_lines=10_000))
