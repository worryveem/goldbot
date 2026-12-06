"""Bot heartbeat: ``<paths.runtime_dir>/bot_status.json``, written by the paper run.

The management dashboard reads it to show the real process state (pid, start time, last
heartbeat, per-symbol cycle status, last successful market data read). Writing is best
effort: a failed write is logged and never interrupts the signal cycle. The file holds no
price, no decision content and no secret (only whether Telegram sending is enabled).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.runtime.control import CONTROL_PROTOCOL
from gold_forecast.runtime.files import atomic_write_json
from gold_forecast.runtime.paper import CycleReport, CycleStatus

STATUS_SCHEMA = "goldbot.bot_status/1"
STATUS_FILE = "bot_status.json"

# cycle statuses that mean the cycle could not read data / store decisions
FAILED_STATUSES = frozenset({CycleStatus.DATA_UNAVAILABLE, CycleStatus.STORE_ERROR})

_log = logging.getLogger(__name__)


def _iso(ts: pd.Timestamp | None) -> str | None:
    return None if ts is None else ts.isoformat()


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def redact(text: str, secrets: tuple[str, ...] | None = None) -> str:
    """Remove secret values (by default the Telegram token / chat ids of the environment)."""
    if secrets is None:
        secrets = tuple(
            v
            for v in (os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_IDS"))
            if v
        )
    for secret in secrets:
        for part in {secret, *secret.split(",")}:
            part = part.strip()
            if len(part) >= 4:
                text = text.replace(part, "***")
    return text


def describe_error(exc: BaseException) -> str:
    """Short, redacted ``Type: message`` for the operator (never a traceback)."""
    message = str(exc).splitlines()[0][:200] if str(exc) else ""
    return redact(f"{type(exc).__name__}: {message}" if message else type(exc).__name__)


@dataclass
class SymbolRuntime:
    """Runtime view of one symbol, updated from its ``CycleReport``s."""

    symbol: str
    state: str = "STARTING"
    last_cycle_at: pd.Timestamp | None = None
    last_cycle_status: str | None = None
    last_cycle_reasons: tuple[str, ...] = ()
    last_market_data_at: pd.Timestamp | None = None
    last_h1_close: pd.Timestamp | None = None
    consecutive_failures: int = 0
    cycles: int = 0
    new_decisions: int = 0
    error: str | None = None
    next_retry_at: pd.Timestamp | None = None

    def observe(self, report: CycleReport) -> None:
        """Record one finished cycle."""
        self.cycles += 1
        self.last_cycle_at = report.started_at
        self.last_cycle_status = report.status.value
        self.last_cycle_reasons = tuple(report.reasons)
        if report.status is not CycleStatus.DATA_UNAVAILABLE:
            self.last_market_data_at = report.started_at
        if report.last_h1_close is not None:
            self.last_h1_close = report.last_h1_close
        if report.status in FAILED_STATUSES:
            self.consecutive_failures += 1
        else:
            self.consecutive_failures = 0
        self.new_decisions += sum(1 for d in report.decisions if d.is_new)
        self.error = None
        self.next_retry_at = None

    def to_dict(self) -> dict[str, Any]:
        """JSON view."""
        return {
            "symbol": self.symbol,
            "state": self.state,
            "last_cycle_at": _iso(self.last_cycle_at),
            "last_cycle_status": self.last_cycle_status,
            "last_cycle_reasons": list(self.last_cycle_reasons),
            "last_market_data_at": _iso(self.last_market_data_at),
            "last_h1_close": _iso(self.last_h1_close),
            "consecutive_failures": self.consecutive_failures,
            "cycles": self.cycles,
            "new_decisions": self.new_decisions,
            "error": self.error,
            "next_retry_at": _iso(self.next_retry_at),
        }


class BotStatusWriter:
    """Writes the heartbeat file of one bot process (best effort, never raises)."""

    def __init__(
        self,
        directory: str | Path,
        *,
        mode: str,
        interval_seconds: float | None,
        sending_enabled: bool,
        clock: Callable[[], pd.Timestamp] | None = None,
        pid: int | None = None,
        timeframe: str | None = None,
    ) -> None:
        if mode not in {"single", "supervisor", "multi"}:  # multi: M30 run (DEC-STRAT-008)
            raise ValueError("mode must be 'single', 'supervisor' or 'multi'")
        self.path = Path(directory) / STATUS_FILE
        self.mode = mode
        self.interval_seconds = interval_seconds
        self.sending_enabled = bool(sending_enabled)
        self._clock = clock or _now
        self.pid = os.getpid() if pid is None else pid
        self.started_at = self._clock()
        self.timeframe = timeframe

    def payload(
        self,
        symbols: Mapping[str, Mapping[str, Any]],
        *,
        registry_revision: int | None = None,
        registry_error: str | None = None,
        stopped: bool = False,
        stop_reason: str | None = None,
    ) -> dict[str, Any]:
        """The JSON document written for the current state."""
        now = self._clock()
        return {
            "schema": STATUS_SCHEMA,
            "pid": self.pid,
            "mode": self.mode,
            "started_at": _iso(self.started_at),
            "heartbeat_at": _iso(now),
            "interval_seconds": self.interval_seconds,
            "sending_enabled": self.sending_enabled,
            "registry_revision": registry_revision,
            "registry_error": registry_error,
            "stopped": stopped,
            "stopped_at": _iso(now) if stopped else None,
            "stop_reason": stop_reason,
            "symbols": {k: dict(v) for k, v in symbols.items()},
            # DEC-OPS-003: execution timeframe and the stop request honoured by this bot
            "timeframe": self.timeframe,
            "control": CONTROL_PROTOCOL,
        }

    def write(
        self,
        symbols: Mapping[str, Mapping[str, Any]],
        **kwargs: Any,  # noqa: ANN401
    ) -> bool:
        """Write the heartbeat; ``False`` (logged) when the file could not be written."""
        try:
            atomic_write_json(self.path, self.payload(symbols, **kwargs))
        except (OSError, ValueError, TypeError) as exc:
            _log.warning("Heartbeat not written (%s)", type(exc).__name__)
            return False
        return True
