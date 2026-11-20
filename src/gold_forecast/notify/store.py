"""File persistence of the Telegram delivery state (TG-05, TG-11; same model as SIGNAL-005).

Edge I/O only (ENG-12). Files in the store directory (default ``paths.signals_dir`` of
``configs/base.yaml``, generated data - gitignored), separate from the Signal ledger, which is
never modified here (SIGNAL-003):

- ``telegram_deliveries.json``: snapshot of the ``DeliveryState`` (source of truth for
  de-duplication across restarts). Written atomically (temporary file, fsync, ``os.replace``).
- ``telegram_deliveries.jsonl``: append-only audit log, one ``DeliveryRecord`` per transition.

``record`` writes the snapshot first, then the audit line. A corrupted or foreign snapshot
raises ``DeliveryStoreError`` (fail closed - never silently restarted empty, which could resend
everything). One writer process per directory (no file lock). No database (ENG-05). Contains
no token and no chat id (destinations are pseudonyms - ENG-40, ENG-41).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

from gold_forecast.notify.models import DeliveryRecord, DeliveryState

STATE_FILE = "telegram_deliveries.json"
LOG_FILE = "telegram_deliveries.jsonl"


class DeliveryStoreError(RuntimeError):
    """The stored delivery state cannot be trusted or written."""


def _refuse_constant(name: str) -> float:
    raise ValueError(f"non-finite JSON constant {name} in the delivery store")


def _loads(text: str) -> object:
    return json.loads(text, parse_constant=_refuse_constant)


class DeliveryStore:
    """JSON snapshot + JSONL audit log of Telegram deliveries. Implements TG-05 persistence."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)

    @property
    def state_path(self) -> Path:
        """Snapshot file."""
        return self.directory / STATE_FILE

    @property
    def log_path(self) -> Path:
        """Append-only audit log."""
        return self.directory / LOG_FILE

    def load(self) -> DeliveryState:
        """The stored state, or an empty one when nothing was stored yet (unreadable -> error)."""
        if not self.state_path.exists():
            return DeliveryState()
        try:
            data = _loads(self.state_path.read_text(encoding="utf-8"))
            return DeliveryState.from_dict(data)  # type: ignore[arg-type]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise DeliveryStoreError(
                f"delivery state {self.state_path} is unreadable: {type(exc).__name__}: {exc}"
            ) from exc

    def save(self, state: DeliveryState) -> None:
        """Write the snapshot atomically (temporary file + ``os.replace``)."""
        self.directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(state.to_dict(), sort_keys=True, allow_nan=False, indent=1)
        fd, tmp = tempfile.mkstemp(
            prefix=".telegram_deliveries.", suffix=".tmp", dir=self.directory
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.state_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def append(self, record: DeliveryRecord) -> None:
        """Append one record transition to the audit log."""
        self.directory.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record.to_dict(), sort_keys=True, allow_nan=False)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def record(self, state: DeliveryState, record: DeliveryRecord) -> None:
        """Persist ``state`` (which contains ``record``), then log ``record``."""
        if state.get(record.delivery_id) != record:
            raise ValueError("the state to save must contain the record")
        self.save(state)
        self.append(record)

    def read_log(self) -> Iterator[DeliveryRecord]:
        """Record transitions in write order (raises on a corrupted line)."""
        if not self.log_path.exists():
            return
        with self.log_path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    yield DeliveryRecord.from_dict(_loads(line))  # type: ignore[arg-type]
                except (ValueError, KeyError, TypeError) as exc:
                    raise DeliveryStoreError(f"{self.log_path}:{number}: {exc}") from exc
