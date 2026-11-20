"""File persistence of the Signal Engine state (SIGNAL-005, owner decision DEC-SIGNAL-001, Q-004).

Edge I/O only (ENG-12): the decision logic never touches files. Layout of a store directory
(default ``paths.signals_dir`` of ``configs/base.yaml``, generated data - gitignored):

- ``signal_ledger.json``: snapshot of the ``SignalLedger`` (source of truth for
  de-duplication across restarts, TG-05). Written atomically: temporary file in the same
  directory, flushed, then ``os.replace``.
- ``signal_decisions.jsonl``: append-only audit log, one ``SignalDecision.to_dict`` per line.

``record`` writes the snapshot **first**, then appends to the log: a crash in between loses
at most one audit line, never a de-duplication entry (a replay of the same touch returns the
stored decision instead of a second one). A corrupted or foreign snapshot raises
``SignalStoreError`` (fail closed - never silently restarted empty). No database, no server
(ENG-05). Contains no secret (ENG-40, ENG-41).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

from gold_forecast.signals.engine import SignalProcessing
from gold_forecast.signals.models import SignalDecision, SignalLedger

LEDGER_FILE = "signal_ledger.json"
LOG_FILE = "signal_decisions.jsonl"


class SignalStoreError(RuntimeError):
    """The stored state cannot be trusted (corrupted, foreign or inconsistent)."""


def _refuse_constant(name: str) -> float:
    """``json`` hook: NaN / Infinity are never valid stored values (review R4, Prompt #16)."""
    raise ValueError(f"non-finite JSON constant {name} in the signal store")


def _loads(text: str) -> object:
    return json.loads(text, parse_constant=_refuse_constant)


class SignalStore:
    """JSON snapshot + JSONL audit log of one symbol's signal decisions. Implements SIGNAL-005."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)

    @property
    def ledger_path(self) -> Path:
        """Snapshot file."""
        return self.directory / LEDGER_FILE

    @property
    def log_path(self) -> Path:
        """Append-only audit log."""
        return self.directory / LOG_FILE

    def load(self, symbol: str, ledger_hash: str) -> SignalLedger:
        """The stored ledger, or an empty one when nothing was stored yet.

        ``ledger_hash`` = ``SignalSettings.ledger_hash`` (rule identity without the quote age
        limit).

        A snapshot of another symbol or parameter set, or unreadable content, raises
        ``SignalStoreError`` (fail closed).
        """
        if not self.ledger_path.exists():
            return SignalLedger(symbol, ledger_hash)
        try:
            data = _loads(self.ledger_path.read_text(encoding="utf-8"))
            ledger = SignalLedger.from_dict(data)  # type: ignore[arg-type]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise SignalStoreError(
                f"signal ledger {self.ledger_path} is unreadable: {exc}"
            ) from exc
        if ledger.symbol != symbol or ledger.params_hash != ledger_hash:
            raise SignalStoreError(
                f"signal ledger {self.ledger_path} belongs to {ledger.symbol} / "
                f"{ledger.params_hash}, not {symbol} / {ledger_hash}"
            )
        return ledger

    def save(self, ledger: SignalLedger) -> None:
        """Write the snapshot atomically (temporary file + ``os.replace``)."""
        self.directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(ledger.to_dict(), sort_keys=True, allow_nan=False, indent=1)
        fd, tmp = tempfile.mkstemp(prefix=".signal_ledger.", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.ledger_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def append(self, decision: SignalDecision) -> None:
        """Append one decision to the audit log."""
        self.directory.mkdir(parents=True, exist_ok=True)
        line = json.dumps(decision.to_dict(), sort_keys=True, allow_nan=False)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def record(self, processing: SignalProcessing) -> None:
        """Persist a new decision (snapshot first, then the audit line); no-op otherwise.

        Pass it as ``SignalEngine.process(..., persist=store.record)`` so that a failed write
        leaves nothing decided (review R3, Prompt #16). If the snapshot was written but the
        audit line was not, the snapshot (source of truth) is ahead of the log by one line.
        """
        if not processing.is_new:
            return
        self.save(processing.ledger)
        self.append(processing.decision)

    def read_log(self) -> Iterator[SignalDecision]:
        """Decisions of the audit log in write order (raises on a corrupted line)."""
        if not self.log_path.exists():
            return
        with self.log_path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    yield SignalDecision.from_dict(_loads(line))  # type: ignore[arg-type]
                except (ValueError, KeyError, TypeError) as exc:
                    raise SignalStoreError(f"{self.log_path}:{number}: {exc}") from exc
