"""Multi-symbol supervisor of the paper run: applies the symbol registry live (DEC-OPS-002).

Used by ``scripts/12_paper_run.py`` only when ``management.bot.apply_registry`` is true.
One bot process (``RunnerLock``) holds one ``PaperRunner`` per active symbol; every loop
iteration:

1. ``sync()`` re-reads the registry (cheap JSON read) and applies the difference without a
   restart: a new active symbol gets a worker as soon as its manifests exist (DOW-20; never
   provisioned here), a paused symbol keeps its worker but runs no cycle, a removed symbol's
   worker is closed (its manifests and signal store stay on disk, so re-adding it resumes the
   same ledger and never repeats a signal - SIGNAL-005). An invalid registry file is refused
   and the last applied registry stays in force.
2. ``run_iteration()`` runs one ``PaperRunner.run_cycle`` per running symbol, in registry
   order. A failure of one symbol (worker start or an unexpected exception in its cycle)
   marks only that symbol ERROR; it is retried after ``retry_seconds``; the others go on.

At most one worker exists per symbol (dictionary keyed by symbol). The supervisor never
places orders, never changes strategy settings and never sends anything itself: Telegram is
the workers' own notifier, built under the same ``--send`` + ``telegram.enabled`` rule.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import pandas as pd

from gold_forecast.runtime.heartbeat import SymbolRuntime, describe_error
from gold_forecast.runtime.paper import CycleReport
from gold_forecast.runtime.registry import RegistryError, RegistryStore, SymbolRegistry

_log = logging.getLogger(__name__)


class CycleRunner(Protocol):
    """What the supervisor needs from a ``PaperRunner``."""

    symbol: str

    def run_cycle(self) -> CycleReport: ...


@dataclass
class SymbolWorker:
    """A started symbol: its runner and the function releasing its resources."""

    runner: CycleRunner
    close: Callable[[], None]


WorkerFactory = Callable[[str], SymbolWorker]
ManifestsReady = Callable[[str], bool]


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


class SymbolSupervisor:
    """Applies the registry to the running workers (one process, one worker per symbol)."""

    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    NEEDS_PROVISIONING = "NEEDS_PROVISIONING"
    ERROR = "ERROR"

    def __init__(
        self,
        *,
        registry: RegistryStore,
        factory: WorkerFactory,
        manifests_ready: ManifestsReady,
        retry_seconds: float = 300.0,
        clock: Callable[[], pd.Timestamp] | None = None,
    ) -> None:
        self._registry_store = registry
        self._factory = factory
        self._manifests_ready = manifests_ready
        self._retry = pd.Timedelta(seconds=float(retry_seconds))
        self._clock = clock or _now
        self._workers: dict[str, SymbolWorker] = {}
        self._runtime: dict[str, SymbolRuntime] = {}
        self.registry: SymbolRegistry | None = None
        self.registry_error: str | None = None

    # -- registry -----------------------------------------------------------------------------

    @property
    def registry_revision(self) -> int | None:
        """Revision of the registry in force (``None`` before the first valid read)."""
        return None if self.registry is None else self.registry.revision

    @property
    def workers(self) -> dict[str, SymbolWorker]:
        """Started workers by symbol (read-only use)."""
        return dict(self._workers)

    def _load(self) -> None:
        try:
            registry = self._registry_store.read()
        except (RegistryError, OSError) as exc:
            if self.registry_error is None:
                _log.error("Symbol registry refused, keeping the applied one: %s", exc)
            self.registry_error = describe_error(exc)
            return
        self.registry_error = None
        if self.registry is None or registry.content_hash() != self.registry.content_hash():
            _log.info(
                "Symbol registry revision %d applied: active %s",
                registry.revision,
                ",".join(registry.active_symbols) or "-",
            )
        self.registry = registry

    def sync(self) -> None:
        """Re-read the registry and bring the workers in line with it."""
        self._load()
        if self.registry is None:
            return
        wanted = set(self.registry.symbols)
        for symbol in [s for s in self._runtime if s not in wanted]:
            self._stop(symbol, reason="removed from registry")
            del self._runtime[symbol]
        for entry in self.registry.entries:
            runtime = self._runtime.setdefault(entry.symbol, SymbolRuntime(entry.symbol))
            if entry.paused:
                runtime.state = self.PAUSED
                continue
            if entry.symbol in self._workers:
                runtime.state = self.RUNNING
                continue
            self._start(entry.symbol, runtime)

    def _start(self, symbol: str, runtime: SymbolRuntime) -> None:
        now = self._clock()
        if runtime.next_retry_at is not None and now < runtime.next_retry_at:
            runtime.state = self.ERROR
            return
        try:
            ready = self._manifests_ready(symbol)
        except OSError as exc:
            self._fail(runtime, exc, now)
            return
        if not ready:
            runtime.state = self.NEEDS_PROVISIONING
            runtime.error = None
            return
        try:
            worker = self._factory(symbol)
        except Exception as exc:  # noqa: BLE001 - isolate one symbol's start failure
            self._fail(runtime, exc, now)
            return
        self._workers[symbol] = worker
        runtime.state = self.RUNNING
        runtime.error = None
        runtime.next_retry_at = None
        _log.info("Symbol %s started", symbol)

    def _fail(self, runtime: SymbolRuntime, exc: BaseException, now: pd.Timestamp) -> None:
        runtime.state = self.ERROR
        runtime.error = describe_error(exc)
        runtime.next_retry_at = now + self._retry
        _log.error(
            "Symbol %s failed: %s (retry at %s)",
            runtime.symbol,
            runtime.error,
            runtime.next_retry_at.isoformat(),
        )

    def _stop(self, symbol: str, *, reason: str) -> None:
        worker = self._workers.pop(symbol, None)
        if worker is None:
            return
        try:
            worker.close()
        except Exception as exc:  # noqa: BLE001 - closing must not stop the other symbols
            _log.warning("Symbol %s close failed: %s", symbol, describe_error(exc))
        _log.info("Symbol %s stopped (%s)", symbol, reason)

    # -- cycles -------------------------------------------------------------------------------

    def run_iteration(self) -> dict[str, CycleReport]:
        """One cycle of every running symbol (registry order); failures stay per symbol."""
        reports: dict[str, CycleReport] = {}
        if self.registry is None:
            return reports
        for symbol in self.registry.active_symbols:
            worker = self._workers.get(symbol)
            runtime = self._runtime.get(symbol)
            if worker is None or runtime is None:
                continue
            try:
                report = worker.runner.run_cycle()
            except Exception as exc:  # noqa: BLE001 - one symbol must not stop the others
                _log.exception("Symbol %s cycle crashed", symbol)
                self._stop(symbol, reason="cycle crashed")
                self._fail(runtime, exc, self._clock())
                continue
            runtime.observe(report)
            runtime.state = self.RUNNING
            reports[symbol] = report
        return reports

    def runtime(self) -> dict[str, dict[str, Any]]:
        """Heartbeat view of every registered symbol."""
        return {s: r.to_dict() for s, r in self._runtime.items()}

    def close(self) -> None:
        """Close every worker (bot shutdown)."""
        for symbol in list(self._workers):
            self._stop(symbol, reason="bot stopped")
