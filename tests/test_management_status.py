"""Real bot status for the dashboard: lock, heartbeat, PID, legacy log (DEC-OPS-002)."""

from __future__ import annotations

import json
import os

import pandas as pd
import pytest

from gold_forecast.management.status import (
    ERROR,
    RUNNING,
    STOPPED,
    BotStatusReader,
    LegacyLogTracker,
    pid_alive,
)
from gold_forecast.runtime.heartbeat import BotStatusWriter, SymbolRuntime, describe_error, redact
from gold_forecast.runtime.management_settings import ManagementSettings
from gold_forecast.runtime.paper import CycleReport, CycleStatus, DecisionSummary, RunnerLock

pytestmark = pytest.mark.usefixtures("no_network")

T0 = pd.Timestamp("2026-12-05 04:24:01", tz="UTC")
SETTINGS = ManagementSettings(heartbeat_stale_seconds=120, error_after_failed_cycles=3)

_CYCLE_OK = json.dumps(
    {
        "decisions": [],
        "last_h1_close": "2026-12-05T04:00:00+00:00",
        "reasons": [],
        "started_at": "2026-12-05T04:24:01+00:00",
        "status": "OK",
        "touches": 0,
    }
)
_CYCLE_FAIL = json.dumps(
    {
        "decisions": [],
        "last_h1_close": None,
        "reasons": ["BinanceConnectionError"],
        "started_at": "2026-12-05T04:24:31+00:00",
        "status": "DATA_UNAVAILABLE",
        "touches": 0,
    }
)
# same line format as the real paper-run log (utils/logger.py)
LOG = (
    "2026-12-05T04:24:01Z | INFO     | paper_run | Paper run BTCUSDT; Telegram ON\n"
    "2026-12-05T04:24:02Z | INFO     | gold_forecast.market_data.validation | Candle ok\n"
    f"2026-12-05T04:24:05Z | INFO     | paper_run | Cycle {_CYCLE_OK}\n"
    f"2026-12-05T04:24:35Z | INFO     | paper_run | Cycle {_CYCLE_FAIL}\n"
)


class Clock:
    def __init__(self, now: pd.Timestamp) -> None:
        self.now = now

    def __call__(self) -> pd.Timestamp:
        return self.now


def reader(tmp_path, clock, *, lock=None, pid=None, log=True) -> BotStatusReader:
    return BotStatusReader(
        signals_dir=tmp_path / "signals",
        runtime_dir=tmp_path / "runtime",
        settings=SETTINGS,
        log_tracker=LegacyLogTracker("logs/paper_run_*.log", root=tmp_path) if log else None,
        clock=clock,
        **({"lock_probe": lambda _p: lock} if lock else {}),
        **({"pid_check": lambda _p: pid} if pid is not None else {}),
    )


def write_log(tmp_path, text: str, name: str = "paper_run_send_20261205b.log") -> None:
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    with open(logs / name, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


def report(status: CycleStatus, at: pd.Timestamp, *, new: int = 0) -> CycleReport:
    decisions = tuple(
        DecisionSummary(f"d{i}", f"z{i}", "READY", True, True, (), ()) for i in range(new)
    )
    return CycleReport(at, status, last_h1_close=at.floor("h"), decisions=decisions)


# -- legacy process (started before the heartbeat existed) ---------------------------------------


def test_legacy_running_process_read_from_its_log_and_lock(tmp_path):
    write_log(tmp_path, LOG)
    clock = Clock(T0 + pd.Timedelta(seconds=60))
    with RunnerLock(tmp_path / "signals"):  # a live process holds the lock
        status = reader(tmp_path, clock).read()
    assert status["state"] == RUNNING and status["mode"] == "legacy" and status["lock"] == "held"
    assert status["started_at"] == T0.isoformat() and status["uptime_seconds"] == 60
    assert status["sending_enabled"] is True and status["hot_reload_active"] is False
    # the DATA_UNAVAILABLE cycle is not a market data success
    assert status["last_market_data_at"] == pd.Timestamp("2026-12-05T04:24:05Z").isoformat()
    btc = status["symbols"]["BTCUSDT"]
    assert btc["cycles"] == 2 and btc["consecutive_failures"] == 1


def test_legacy_log_is_read_incrementally_including_partial_lines(tmp_path):
    write_log(tmp_path, LOG)
    tracker = LegacyLogTracker("logs/paper_run_*.log", root=tmp_path)
    assert tracker.poll().cycles == 2
    write_log(tmp_path, '2026-12-05T04:25:05Z | INFO     | paper_run | Cycle {"status": "OK"')
    assert tracker.poll().cycles == 2  # half-written line is not parsed yet
    write_log(tmp_path, ', "reasons": []}\n')
    state = tracker.poll()
    assert state.cycles == 3 and state.consecutive_failures == 0


def test_legacy_hung_process_is_error(tmp_path):
    write_log(tmp_path, LOG)
    clock = Clock(T0 + pd.Timedelta(minutes=10))
    status = reader(tmp_path, clock, lock="held").read()
    assert status["state"] == ERROR and "no cycle" in " ".join(status["messages"])


def test_legacy_repeated_data_failures_are_error(tmp_path):
    line = (
        '2026-12-05T04:2{}:00Z | INFO     | paper_run | Cycle {{"status": "DATA_UNAVAILABLE", '
        '"reasons": ["BinanceConnectionError"]}}\n'
    )
    write_log(tmp_path, LOG + "".join(line.format(i) for i in (5, 6, 7)))
    status = reader(tmp_path, Clock(T0 + pd.Timedelta(minutes=4)), lock="held").read()
    assert status["state"] == ERROR
    assert status["symbols"]["BTCUSDT"]["consecutive_failures"] == 4


def test_stopped_by_operator_and_crash_are_told_apart(tmp_path):
    write_log(tmp_path, LOG + "2026-12-05T04:30:00Z | INFO     | paper_run | Stopped by operator\n")
    status = reader(tmp_path, Clock(T0 + pd.Timedelta(hours=1)), lock="free").read()
    assert status["state"] == STOPPED
    write_log(
        tmp_path,
        "2026-12-05T04:31:00Z | INFO     | paper_run | Paper run BTCUSDT; "
        "Telegram OFF\n2026-12-05T04:31:05Z | ERROR    | paper_run | signal store broken\n",
    )
    status = reader(tmp_path, Clock(T0 + pd.Timedelta(hours=1)), lock="free").read()
    assert status["state"] == ERROR and "signal store broken" in " ".join(status["messages"])


def test_no_process_no_files_is_stopped(tmp_path):
    status = reader(tmp_path, Clock(T0)).read()
    assert status["state"] == STOPPED and status["lock"] == "free"


# -- heartbeat (new bot code) --------------------------------------------------------------------


def heartbeat(tmp_path, clock, mode="single", **kwargs) -> BotStatusWriter:
    return BotStatusWriter(
        tmp_path / "runtime",
        mode=mode,
        interval_seconds=30,
        sending_enabled=False,
        clock=clock,
        pid=os.getpid(),
        **kwargs,
    )


def test_live_heartbeat_gives_running_with_uptime_and_market_data(tmp_path):
    clock = Clock(T0)
    hb = heartbeat(tmp_path, clock, mode="supervisor")
    rt = SymbolRuntime("BTCUSDT", state="RUNNING")
    clock.now = T0 + pd.Timedelta(seconds=30)
    rt.observe(report(CycleStatus.OK, clock.now, new=1))
    hb.write({"BTCUSDT": rt.to_dict()}, registry_revision=4)
    clock.now = T0 + pd.Timedelta(seconds=45)
    status = reader(tmp_path, clock, log=False, lock="free").read()  # probe not consulted
    assert status["state"] == RUNNING and status["mode"] == "supervisor"
    assert status["pid"] == os.getpid() and status["uptime_seconds"] == 45
    assert status["hot_reload_active"] and status["registry_revision"] == 4
    assert status["last_market_data_at"] == (T0 + pd.Timedelta(seconds=30)).isoformat()
    assert status["symbols"]["BTCUSDT"]["new_decisions"] == 1


def test_stale_heartbeat_of_a_live_lock_holder_is_error(tmp_path):
    clock = Clock(T0)
    heartbeat(tmp_path, clock).write({})
    clock.now = T0 + pd.Timedelta(minutes=5)
    status = reader(tmp_path, clock, log=False, lock="held").read()
    assert status["state"] == ERROR


def test_heartbeat_of_a_dead_process_is_not_trusted(tmp_path):
    clock = Clock(T0)
    heartbeat(tmp_path, clock).write({})
    status = reader(tmp_path, clock, log=False, lock="free", pid=False).read()
    assert status["state"] == STOPPED
    assert "without a clean stop" in " ".join(status["messages"])


def test_clean_stop_and_error_stop_records(tmp_path):
    clock = Clock(T0)
    hb = heartbeat(tmp_path, clock)
    hb.write({}, stopped=True, stop_reason="stopped by operator")
    assert reader(tmp_path, clock, log=False, lock="free").read()["state"] == STOPPED
    hb.write({}, stopped=True, stop_reason="error: SignalStoreError: tampered")
    status = reader(tmp_path, clock, log=False, lock="free").read()
    assert status["state"] == ERROR and status["stop_reason"].startswith("error")


def test_all_running_symbols_failing_is_error(tmp_path):
    clock = Clock(T0)
    rt = SymbolRuntime("BTCUSDT", state="RUNNING")
    for i in range(3):
        rt.observe(report(CycleStatus.DATA_UNAVAILABLE, T0 + pd.Timedelta(seconds=i)))
    heartbeat(tmp_path, clock).write({"BTCUSDT": rt.to_dict()})
    status = reader(tmp_path, clock, log=False, lock="held").read()
    assert status["state"] == ERROR and status["last_market_data_at"] is None


def test_foreign_heartbeat_file_is_reported_not_trusted(tmp_path):
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime" / "bot_status.json").write_text('{"schema": "x"}', encoding="utf-8")
    status = reader(tmp_path, Clock(T0), log=False, lock="free").read()
    assert status["state"] == STOPPED and "unknown format" in " ".join(status["messages"])


def test_heartbeat_holds_no_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:SECRETTOKEN")
    monkeypatch.setenv("TELEGRAM_CHAT_IDS", "98765432,-100555")
    rt = SymbolRuntime("BTCUSDT")
    rt.error = describe_error(RuntimeError("bad token 123456:SECRETTOKEN for 98765432"))
    hb = heartbeat(tmp_path, Clock(T0))
    hb.write({"BTCUSDT": rt.to_dict()})
    text = hb.path.read_text(encoding="utf-8")
    assert "SECRETTOKEN" not in text and "98765432" not in text
    assert redact("x -100555 y") == "x *** y"


def test_heartbeat_write_failure_never_raises(tmp_path):
    blocker = tmp_path / "runtime"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    assert heartbeat(tmp_path, Clock(T0)).write({}) is False


def test_pid_alive_of_this_process_and_of_a_free_pid():
    assert pid_alive(os.getpid()) is True
    assert pid_alive(0) is None and pid_alive(True) is None
    assert pid_alive(4_000_000_000 // 1000 * 1000) in (False, None)
