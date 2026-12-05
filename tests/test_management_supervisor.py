"""Multi-symbol supervisor: live registry changes without a restart (DEC-OPS-002)."""

from __future__ import annotations

import pandas as pd
import pytest

from gold_forecast.runtime.paper import CycleReport, CycleStatus
from gold_forecast.runtime.registry import RegistryStore, SymbolEntry
from gold_forecast.runtime.supervisor import SymbolSupervisor, SymbolWorker

pytestmark = pytest.mark.usefixtures("no_network")

T0 = pd.Timestamp("2026-12-05 04:00", tz="UTC")


class FakeRunner:
    def __init__(self, symbol: str, log: list[str], crash: bool = False) -> None:
        self.symbol = symbol
        self.log = log
        self.crash = crash

    def run_cycle(self) -> CycleReport:
        self.log.append(self.symbol)
        if self.crash:
            raise RuntimeError("engine bug")
        return CycleReport(pd.Timestamp.now(tz="UTC"), CycleStatus.OK)


class Harness:
    def __init__(self, tmp_path) -> None:
        self.clock_now = T0
        self.cycles: list[str] = []
        self.built: list[str] = []
        self.closed: list[str] = []
        self.ready = {"BTCUSDT", "SOLUSDT", "ETHUSDT"}
        self.fail_build: set[str] = set()
        self.crash: set[str] = set()
        self.store = RegistryStore(tmp_path, default_symbol="BTCUSDT")
        self.sup = SymbolSupervisor(
            registry=self.store,
            factory=self.factory,
            manifests_ready=lambda s: s in self.ready,
            retry_seconds=60,
            clock=lambda: self.clock_now,
        )

    def factory(self, symbol: str) -> SymbolWorker:
        if symbol in self.fail_build:
            raise ConnectionError(f"{symbol} unreachable")
        self.built.append(symbol)
        runner = FakeRunner(symbol, self.cycles, crash=symbol in self.crash)
        return SymbolWorker(runner=runner, close=lambda: self.closed.append(symbol))

    def tick(self) -> dict:
        self.cycles.clear()
        self.sup.sync()
        self.sup.run_iteration()
        return self.sup.runtime()

    def add(self, symbol: str, **kwargs) -> None:
        self.store.add(SymbolEntry(symbol, **kwargs), expected_revision=None, now=T0)

    def update(self, symbol: str, **changes) -> None:
        self.store.update(symbol, changes, expected_revision=None, now=T0)


@pytest.fixture
def h(tmp_path) -> Harness:
    return Harness(tmp_path)


def test_without_registry_file_only_the_configured_symbol_runs(h):
    rt = h.tick()
    assert h.cycles == ["BTCUSDT"] and rt["BTCUSDT"]["state"] == "RUNNING"
    assert h.sup.registry_revision == 0


def test_added_symbol_starts_without_restart_and_others_keep_their_worker(h):
    h.tick()
    h.add("SOLUSDT")
    rt = h.tick()
    assert h.cycles == ["BTCUSDT", "SOLUSDT"] and rt["SOLUSDT"]["cycles"] == 1
    assert h.built == ["BTCUSDT", "SOLUSDT"]  # BTCUSDT was not rebuilt
    h.tick()
    assert h.built == ["BTCUSDT", "SOLUSDT"]  # one worker per symbol, never duplicated


def test_pause_resume_and_remove_apply_live(h):
    h.add("SOLUSDT")
    h.tick()
    h.update("SOLUSDT", paused=True)
    rt = h.tick()
    assert h.cycles == ["BTCUSDT"] and rt["SOLUSDT"]["state"] == "PAUSED"
    h.update("SOLUSDT", paused=False)
    h.tick()
    assert h.cycles == ["BTCUSDT", "SOLUSDT"] and h.built.count("SOLUSDT") == 1
    h.store.remove("SOLUSDT", expected_revision=None, now=T0)
    rt = h.tick()
    assert h.cycles == ["BTCUSDT"] and "SOLUSDT" not in rt and h.closed == ["SOLUSDT"]


def test_symbol_without_manifests_waits_then_starts_once_provisioned(h):
    h.add("XRPUSDT")
    rt = h.tick()
    assert rt["XRPUSDT"]["state"] == "NEEDS_PROVISIONING" and "XRPUSDT" not in h.cycles
    h.ready.add("XRPUSDT")  # the dashboard provisioned it; no registry change needed
    rt = h.tick()
    assert rt["XRPUSDT"]["state"] == "RUNNING" and "XRPUSDT" in h.cycles


def test_start_failure_is_isolated_and_retried_after_the_delay(h):
    h.fail_build.add("SOLUSDT")
    h.add("SOLUSDT")
    rt = h.tick()
    assert h.cycles == ["BTCUSDT"] and rt["SOLUSDT"]["state"] == "ERROR"
    assert "unreachable" in rt["SOLUSDT"]["error"] and rt["SOLUSDT"]["next_retry_at"]
    h.fail_build.clear()
    h.clock_now = T0 + pd.Timedelta(seconds=30)
    assert h.tick()["SOLUSDT"]["state"] == "ERROR"  # still waiting
    h.clock_now = T0 + pd.Timedelta(seconds=61)
    assert h.tick()["SOLUSDT"]["state"] == "RUNNING"


def test_crashing_cycle_stops_only_that_symbol(h):
    h.crash.add("SOLUSDT")
    h.add("SOLUSDT")
    h.add("ETHUSDT")
    rt = h.tick()
    assert h.cycles == ["BTCUSDT", "SOLUSDT", "ETHUSDT"]
    assert rt["SOLUSDT"]["state"] == "ERROR" and "engine bug" in rt["SOLUSDT"]["error"]
    assert rt["ETHUSDT"]["state"] == "RUNNING" and h.closed == ["SOLUSDT"]
    h.tick()
    assert h.cycles == ["BTCUSDT", "ETHUSDT"]  # not retried before the delay


def test_invalid_registry_keeps_the_applied_one(h):
    h.add("SOLUSDT")
    h.tick()
    h.store.path.write_text("{broken", encoding="utf-8")
    h.tick()
    assert h.cycles == ["BTCUSDT", "SOLUSDT"] and h.sup.registry_error
    assert h.sup.registry_revision == 1


def test_close_releases_every_worker(h):
    h.add("SOLUSDT")
    h.tick()
    h.sup.close()
    assert sorted(h.closed) == ["BTCUSDT", "SOLUSDT"] and not h.sup.workers
