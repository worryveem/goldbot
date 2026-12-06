"""Bot start / stop from the dashboard (DEC-OPS-003): stop request, controller refusals, API.

No real bot is started: the controller gets a fake spawner (or a plain ``python -c sleep``
child for the process helpers); no network, no Telegram.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import pytest

from gold_forecast.config import PROJECT_ROOT
from gold_forecast.management.api import ManagementApi
from gold_forecast.management.control import (
    BotControlError,
    BotController,
    bot_targets,
    spawn_process,
    tail_lines,
    terminate_pid,
)
from gold_forecast.management.status import BotStatusReader, pid_alive
from gold_forecast.management.validation import SymbolCatalog, list_symbols
from gold_forecast.market_data.binance import (
    BinanceFuturesMarketDataSource,
    BinanceRateLimitError,
)
from gold_forecast.market_data.models import Timeframe
from gold_forecast.runtime.control import (
    CONTROL_PROTOCOL,
    clear_stop_request,
    request_stop,
    stop_request_path,
    stop_requested,
    timeframe_dir,
    wait_or_stop,
)
from gold_forecast.runtime.heartbeat import BotStatusWriter
from gold_forecast.runtime.management_settings import ManagementConfigError, ManagementSettings
from gold_forecast.runtime.registry import RegistryStore

pytestmark = pytest.mark.usefixtures("no_network")

T0 = pd.Timestamp("2026-12-05 08:00", tz="UTC")
HOST = {"Host": "127.0.0.1:8765"}
WRITE = {**HOST, "X-Goldbot-Request": "1", "Content-Type": "application/json"}


# -- stop request ------------------------------------------------------------------------------


def test_stop_request_round_trip(tmp_path):
    assert not stop_requested(tmp_path)
    assert clear_stop_request(tmp_path) is False
    request_stop(tmp_path, requested_at=T0)
    assert stop_requested(tmp_path)
    data = json.loads(stop_request_path(tmp_path).read_text(encoding="utf-8"))
    assert data == {"requested_at": T0.isoformat(), "by": "dashboard"}
    assert clear_stop_request(tmp_path) is True and not stop_requested(tmp_path)


def test_wait_or_stop_returns_on_request_or_timeout(tmp_path):
    clock = {"t": 0.0}

    def sleep(seconds: float) -> None:
        clock["t"] += seconds
        if clock["t"] >= 2.0:
            request_stop(tmp_path, requested_at=T0)

    assert wait_or_stop(30, tmp_path, sleep=sleep, clock=lambda: clock["t"]) is True
    assert clock["t"] == pytest.approx(2.0)
    clear_stop_request(tmp_path)
    clock["t"] = 0.0
    assert (
        wait_or_stop(
            1,
            tmp_path,
            sleep=lambda s: clock.__setitem__("t", clock["t"] + s),
            clock=lambda: clock["t"],
        )
        is False
    )


def test_timeframe_dirs_match_the_paper_run_layout(tmp_path):
    assert timeframe_dir(tmp_path, Timeframe.H1) == tmp_path
    assert timeframe_dir(tmp_path, Timeframe.M15) == tmp_path / "m15"
    targets = bot_targets(tmp_path / "signals", tmp_path / "runtime")
    assert list(targets) == ["H1", "M15", "M30"]  # M30: Trendline V1 (DEC-STRAT-008)
    assert targets["M15"].signals_dir == tmp_path / "signals" / "m15"
    assert targets["H1"].needed == (Timeframe.H1, Timeframe.H4)
    assert targets["M15"].needed == (Timeframe.M15,)


def test_heartbeat_advertises_timeframe_and_stop_protocol(tmp_path):
    writer = BotStatusWriter(
        tmp_path, mode="single", interval_seconds=30, sending_enabled=False, timeframe="M15"
    )
    payload = writer.payload({})
    assert payload["timeframe"] == "M15" and payload["control"] == CONTROL_PROTOCOL


# -- controller --------------------------------------------------------------------------------


class FakeProcess:
    def __init__(self, pid: int, code: int | None = None) -> None:
        self.pid = pid
        self.code = code

    def poll(self) -> int | None:
        return self.code


class Rig:
    """Two bots on tmp dirs; locks / pids are controlled by the test."""

    def __init__(self, tmp_path: Path, **settings_kw) -> None:  # noqa: ANN003
        self.tmp = tmp_path
        self.settings = ManagementSettings(start_check_seconds=0.5, **settings_kw)
        self.targets = bot_targets(tmp_path / "signals", tmp_path / "runtime")
        self.locks: dict[str, str] = {}
        self.alive_pids: set[int] = set()
        self.missing: dict[str, list[str]] = {}
        self.telegram = True
        self.spawned: list[tuple[list[str], Path]] = []
        self.terminated: list[int] = []
        self.next_exit: int | None = None
        self.now = T0
        self.readers = {
            name: BotStatusReader(
                signals_dir=t.signals_dir,
                runtime_dir=t.runtime_dir,
                settings=self.settings,
                log_tracker=None,
                clock=lambda: self.now,
                lock_probe=lambda path: self.locks.get(str(path), "free"),
                pid_check=lambda pid: pid in self.alive_pids,
            )
            for name, t in self.targets.items()
        }
        self.controller = BotController(
            targets=self.targets,
            readers=self.readers,
            settings=self.settings,
            project_root=tmp_path,
            manifests_missing=lambda t: self.missing.get(t.name, []),
            telegram_enabled=lambda: self.telegram,
            spawn=self.spawn,
            terminate=self.terminated.append,
            pid_check=lambda pid: pid in self.alive_pids,
            clock=lambda: self.now,
            sleep=lambda s: None,
        )

    def spawn(self, command, log_path: Path, cwd: Path) -> FakeProcess:  # noqa: ANN001
        self.spawned.append((list(command), log_path))
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("start\nconfig error: boom\n", encoding="utf-8")
        return FakeProcess(4242, self.next_exit)

    def run_bot(self, name: str, *, pid: int = 777, control: bool = True, at=None) -> None:  # noqa: ANN001
        """Simulate a live bot: lock held + fresh heartbeat."""
        target = self.targets[name]
        self.locks[str(target.signals_dir / "paper_run.lock")] = "held"
        self.alive_pids.add(pid)
        writer = BotStatusWriter(
            target.runtime_dir,
            mode="single",
            interval_seconds=30,
            sending_enabled=True,
            clock=lambda: at or self.now,
            pid=pid,
            timeframe=name,
        )
        payload = writer.payload({"BTCUSDT": {"symbol": "BTCUSDT", "state": "RUNNING"}})
        if not control:
            payload.pop("control")
            payload.pop("timeframe")
        target.runtime_dir.mkdir(parents=True, exist_ok=True)
        (target.runtime_dir / "bot_status.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def rig(tmp_path) -> Rig:
    return Rig(tmp_path)


def test_start_spawns_the_paper_run_of_the_timeframe(rig):
    request_stop(rig.targets["M15"].runtime_dir, requested_at=T0)  # stale request
    result = rig.controller.start("m15", send=True)
    command, log_path = rig.spawned[0]
    assert command[1].endswith("12_paper_run.py")
    assert command[2:] == ["--timeframe", "M15", "--send"]
    assert log_path == rig.tmp / "logs" / "paper_run_m15_20261205.log"
    assert result == {
        "bot": "M15",
        "started": True,
        "pid": 4242,
        "send": True,
        "log_file": "paper_run_m15_20261205.log",
    }
    assert not stop_requested(rig.targets["M15"].runtime_dir)


def test_start_without_send_has_no_send_flag(rig):
    rig.controller.start("H1", send=False)
    assert rig.spawned[0][0][2:] == ["--timeframe", "H1"]


def test_start_is_refused_while_the_bot_runs(rig):
    rig.run_bot("M15")
    with pytest.raises(BotControlError, match="đang chạy") as info:
        rig.controller.start("M15", send=False)
    assert info.value.status == 409 and not rig.spawned


def test_only_one_bot_at_a_time_by_default(rig):
    rig.run_bot("M15")
    with pytest.raises(BotControlError, match="tối đa 1 bot") as info:
        rig.controller.start("H1", send=False)
    assert info.value.status == 409 and not rig.spawned
    two = Rig(rig.tmp / "two", max_running_bots=2)
    two.run_bot("M15")
    two.controller.start("H1", send=False)
    assert two.spawned


def test_a_child_still_starting_counts_as_running(rig):
    rig.controller.start("M15", send=False)  # FakeProcess never exits, no heartbeat yet
    with pytest.raises(BotControlError):
        rig.controller.start("M15", send=False)
    with pytest.raises(BotControlError, match="tối đa"):
        rig.controller.start("H1", send=False)


def test_start_needs_manifests_and_enabled_telegram(rig):
    rig.missing["M15"] = ["M15"]
    with pytest.raises(BotControlError, match="thiếu manifest M15"):
        rig.controller.start("M15", send=False)
    rig.missing.clear()
    rig.telegram = False
    with pytest.raises(BotControlError, match="telegram.enabled"):
        rig.controller.start("M15", send=True)
    assert not rig.spawned
    rig.controller.start("M15", send=False)  # recording only is still allowed
    assert rig.spawned


def test_start_reports_a_bot_that_exits_at_once(rig):
    rig.next_exit = 1
    with pytest.raises(BotControlError, match="thoát ngay") as info:
        rig.controller.start("M15", send=False)
    assert info.value.status == 500
    assert info.value.extra["log_tail"][-1] == "config error: boom"


def test_fresh_heartbeat_of_an_invisible_process_blocks_start(rig):
    rig.run_bot("M15", pid=999)
    rig.alive_pids.clear()  # e.g. the host bot seen from the container
    rig.locks.clear()
    status = rig.readers["M15"].read()
    assert status["heartbeat_elsewhere"] and not status["process_alive"]
    with pytest.raises(BotControlError):
        rig.controller.start("M15", send=False)
    with pytest.raises(BotControlError, match="máy / container khác"):
        rig.controller.stop("M15")
    rig.now = T0 + pd.Timedelta(seconds=rig.settings.heartbeat_stale_seconds + 1)
    assert not rig.readers["M15"].read()["heartbeat_elsewhere"]
    rig.controller.start("M15", send=False)


def test_stop_writes_the_request_for_a_bot_that_supports_it(rig):
    rig.run_bot("M15")
    assert rig.controller.stop("M15") == {"bot": "M15", "stop_requested": True}
    assert stop_requested(rig.targets["M15"].runtime_dir)
    assert not rig.terminated
    view = rig.controller.view("M15", rig.readers["M15"].read(), rig.controller.statuses())
    assert view["stop_requested_at"] == T0.isoformat() and view["stop_supported"]


def test_an_old_bot_can_only_be_force_stopped(rig):
    rig.run_bot("M15", pid=19932, control=False)
    with pytest.raises(BotControlError, match="Buộc dừng") as info:
        rig.controller.stop("M15")
    assert info.value.extra == {"force_required": True}
    assert not stop_requested(rig.targets["M15"].runtime_dir)
    assert rig.controller.stop("M15", force=True) == {"bot": "M15", "terminated": [19932]}
    assert rig.terminated == [19932]


def test_stop_of_a_stopped_bot_is_refused(rig):
    with pytest.raises(BotControlError, match="không chạy") as info:
        rig.controller.stop("H1", force=True)
    assert info.value.status == 409 and not rig.terminated


def test_unknown_bot_and_bad_flags(rig):
    with pytest.raises(BotControlError) as info:
        rig.controller.start("H4", send=False)
    assert info.value.status == 404
    with pytest.raises(BotControlError) as info:
        rig.controller.start("M15", send="yes")
    assert info.value.status == 400


def test_view_explains_why_start_is_blocked(rig):
    rig.run_bot("M15")
    statuses = rig.controller.statuses()
    h1 = rig.controller.view("H1", statuses["H1"], statuses)
    m15 = rig.controller.view("M15", statuses["M15"], statuses)
    assert not h1["can_start"] and "M15" in h1["start_blocker"] and not h1["can_stop"]
    assert not m15["can_start"] and m15["can_stop"] and m15["telegram_enabled"] is True


def test_tail_lines_truncates_and_redacts(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:SECRET-TOKEN")
    log = tmp_path / "x.log"
    log.write_text("a\n" + "b" * 500 + "\nleak 123456:SECRET-TOKEN\n", encoding="utf-8")
    lines = tail_lines(log)
    assert lines[0] == "a" and lines[1].endswith(" …") and len(lines[1]) < 310
    assert lines[2] == "leak ***"
    assert tail_lines(tmp_path / "missing.log") == []


# -- API ---------------------------------------------------------------------------------------


def make_api(rig: Rig, catalog=None) -> ManagementApi:  # noqa: ANN001
    return ManagementApi(
        settings=rig.settings,
        registry=RegistryStore(rig.tmp / "runtime", default_symbol="BTCUSDT"),
        status_reader=rig.readers["H1"],
        validator=lambda s: None,
        provisioner=lambda s, a, b: {},
        manifest_info=lambda s: {"H1": {"exists": True}, "H4": {"exists": True}},
        primary_symbol="BTCUSDT",
        clock=lambda: rig.now,
        controller=rig.controller,
        catalog=catalog,
    )


def test_api_overview_shows_only_the_visible_bots(rig):
    rig.run_bot("M15")
    body = make_api(rig).handle("GET", "/api/overview", headers=HOST).body
    assert [b["bot"] for b in body["bots"]] == ["M15"]  # H1 / H4 hidden (management.ui.bots)
    assert body["bot"]["bot"] == "M15" and body["bot"]["state"] == "RUNNING"
    row = body["symbols"][0]
    assert row["effective_state"] == "RUNNING" and row["bot_timeframe"] == "M15"
    assert body["config"]["bot_control"] is True and body["config"]["max_running_bots"] == 1


def test_api_start_and_stop_routes(rig):
    api = make_api(rig)
    body = json.dumps({"send": False}).encode()
    assert api.handle("POST", "/api/bots/M15/start", headers=HOST, body=body).status == 403
    ok = api.handle("POST", "/api/bots/M15/start", headers=WRITE, body=body)
    assert ok.status == 200 and ok.body["pid"] == 4242
    again = api.handle("POST", "/api/bots/M15/start", headers=WRITE, body=body)
    assert again.status == 409 and "đang chạy" in again.body["error"]
    bad = api.handle("POST", "/api/bots/M15/stop", headers=WRITE, body=b'{"now": 1}')
    assert bad.status == 400
    hidden = api.handle("POST", "/api/bots/H1/start", headers=WRITE, body=body)
    assert hidden.status == 404 and "management.ui.bots" in hidden.body["error"]


def test_hidden_bot_still_blocks_a_second_start_and_can_be_shown_again(tmp_path):
    rig = Rig(tmp_path, visible_bots=("H1", "M15"))
    api = make_api(rig)
    body = api.handle("GET", "/api/overview", headers=HOST).body
    assert [b["bot"] for b in body["bots"]] == ["H1", "M15"]
    rig.run_bot("H1", pid=31)
    stop = api.handle("POST", "/api/bots/H1/stop", headers=WRITE, body=b"{}")
    assert stop.status == 200 and stop.body["stop_requested"]
    only_m15 = Rig(tmp_path / "b")
    only_m15.run_bot("H1", pid=32)  # a hidden bot running from the command line
    refused = make_api(only_m15).handle(
        "POST", "/api/bots/M15/start", headers=WRITE, body=b'{"send": false}'
    )
    assert refused.status == 409 and "H1" in refused.body["error"]


def test_symbol_catalog_is_cached_and_reports_failures(rig):
    calls = []

    def catalog() -> SymbolCatalog:
        calls.append(1)
        return SymbolCatalog(
            True, ({"symbol": "BTCUSDT", "base_asset": "BTC", "quote_asset": "USDT"},)
        )

    api = make_api(rig, catalog)
    first = api.handle("GET", "/api/symbols/catalog", headers=HOST)
    assert first.status == 200 and first.body["symbols"][0]["symbol"] == "BTCUSDT"
    assert first.body["cached"] is False
    assert api.handle("GET", "/api/symbols/catalog", headers=HOST).body["cached"] is True
    assert len(calls) == 1  # one exchangeInfo read per catalog_cache_seconds
    rig.now = T0 + pd.Timedelta(seconds=rig.settings.catalog_cache_seconds + 1)
    api.handle("GET", "/api/symbols/catalog", headers=HOST)
    assert len(calls) == 2
    down = make_api(rig, lambda: SymbolCatalog(False, reason="Binance refused", transient=True))
    failed = down.handle("GET", "/api/symbols/catalog", headers=HOST)
    assert failed.status == 502 and failed.body["error"] == "Binance refused"
    assert make_api(rig).handle("GET", "/api/symbols/catalog", headers=HOST).status == 404


def test_list_symbols_keeps_trading_usdt_perpetuals():
    info = {
        "symbols": [
            {
                "symbol": "ETHUSDT",
                "contractType": "PERPETUAL",
                "status": "TRADING",
                "baseAsset": "ETH",
                "quoteAsset": "USDT",
            },
            {
                "symbol": "BTCUSDT",
                "contractType": "PERPETUAL",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
            },
            {
                "symbol": "BTCUSDC",
                "contractType": "PERPETUAL",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDC",
            },
            {
                "symbol": "BTCUSDT_261225",
                "contractType": "CURRENT_QUARTER",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
            },
            {
                "symbol": "OLDUSDT",
                "contractType": "PERPETUAL",
                "status": "SETTLING",
                "baseAsset": "OLD",
                "quoteAsset": "USDT",
            },
        ]
    }

    class Source:
        contract_type = "PERPETUAL"

        def connect(self) -> None:
            pass

        def disconnect(self) -> None:
            pass

        def tradable_symbols(self):  # noqa: ANN202
            return [
                {
                    "symbol": e["symbol"],
                    "base_asset": e["baseAsset"],
                    "quote_asset": e["quoteAsset"],
                }
                for e in info["symbols"]
                if e["contractType"] == "PERPETUAL" and e["status"] == "TRADING"
            ]

    result = list_symbols(source_factory=Source)
    assert result.ok and [r["symbol"] for r in result.symbols] == ["BTCUSDT", "ETHUSDT"]

    class Down(Source):
        def connect(self) -> None:
            raise BinanceRateLimitError("HTTP 418")

    down = list_symbols(source_factory=Down)
    assert not down.ok and down.transient and "rate limit" in down.reason


def test_binance_source_tradable_symbols_filters_exchange_info():
    info = {
        "symbols": [
            {
                "symbol": "BTCUSDT",
                "contractType": "PERPETUAL",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
            },
            {
                "symbol": "BTCUSDT_261225",
                "contractType": "CURRENT_QUARTER",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
            },
            {
                "symbol": "OLDUSDT",
                "contractType": "PERPETUAL",
                "status": "SETTLING",
                "baseAsset": "OLD",
                "quoteAsset": "USDT",
            },
        ]
    }
    source = BinanceFuturesMarketDataSource(http_get=lambda url, timeout: None)
    source._get = lambda path, params=None: info  # noqa: SLF001 - no network
    assert source.tradable_symbols() == [
        {"symbol": "BTCUSDT", "base_asset": "BTC", "quote_asset": "USDT"}
    ]


# -- settings / dashboard script -----------------------------------------------------------------


def test_non_loopback_host_only_in_the_container():
    with pytest.raises(ManagementConfigError):
        ManagementSettings(host="0.0.0.0")
    assert ManagementSettings(host="0.0.0.0", container=True).host == "0.0.0.0"
    with pytest.raises(ManagementConfigError):
        ManagementSettings(max_running_bots=0)


def test_config_defaults_for_the_control_keys():
    settings = ManagementSettings.from_config(
        {
            "server": {"port": 8765, "max_body_bytes": 16384},
            "registry": {"max_symbols": 3, "note_max_length": 10},
            "bot": {
                "heartbeat_stale_seconds": 120,
                "error_after_failed_cycles": 3,
                "worker_retry_seconds": 300,
                "legacy_log_glob": "logs/x*.log",
            },
            "ui": {"refresh_seconds": 5},
        }
    )
    assert settings.max_running_bots == 1 and settings.stop_timeout_seconds == 60


def load_dashboard_script():  # noqa: ANN201
    path = PROJECT_ROOT / "scripts" / "14_management_dashboard.py"
    spec = importlib.util.spec_from_file_location("dashboard_script_ctl", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_autostart_values():
    script = load_dashboard_script()
    assert script.parse_autostart("") is None and script.parse_autostart(None) is None
    assert script.parse_autostart("m15") == ("M15", False)
    assert script.parse_autostart("M15:send") == ("M15", True)
    assert script.parse_autostart("H1:SEND") == ("H1", True)
    for bad in ("H4", "M15:yes", "M15:send:x"):
        with pytest.raises(ValueError):
            script.parse_autostart(bad)


# -- real child process (no bot: a sleeping python) ----------------------------------------------


def test_spawn_and_terminate_a_real_child(tmp_path):
    log = tmp_path / "logs" / "child.log"
    proc = spawn_process(
        [sys.executable, "-c", "import time; print('child up', flush=True); time.sleep(60)"],
        log,
        tmp_path,
    )
    try:
        deadline = time.monotonic() + 15
        while "child up" not in (log.read_text(encoding="utf-8") if log.exists() else ""):
            assert time.monotonic() < deadline, "child did not start"
            time.sleep(0.1)
        assert pid_alive(proc.pid) is True
        terminate_pid(proc.pid, grace_seconds=5)
        proc.wait(timeout=10)
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    assert os.path.getsize(log) > 0
    assert isinstance(proc, subprocess.Popen)
