"""scripts/12_paper_run.py with the heartbeat and the registry supervisor, end to end on a fake
Binance (public endpoints only, no network, Telegram never built)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging

import pandas as pd
import pytest

import test_market_data_binance as tmb
from gold_forecast.config import PROJECT_ROOT, load_config, load_market_data_config
from gold_forecast.market_data.binance import BinanceFuturesMarketDataSource
from gold_forecast.market_data.models import Timeframe
from gold_forecast.market_data.service import MarketDataService
from gold_forecast.market_data.settings import MarketDataSettings
from gold_forecast.runtime.control import CONTROL_PROTOCOL, request_stop, stop_requested
from gold_forecast.runtime.management_settings import ManagementSettings
from gold_forecast.runtime.paper import RunnerLock, RunnerLockError
from gold_forecast.runtime.provisioning import (
    manifest_summary,
    manifests_ready,
    provision_symbol,
    symbol_signals_dir,
)
from gold_forecast.runtime.registry import RegistryStore, SymbolEntry

pytestmark = pytest.mark.usefixtures("no_network")

N = 300


class LiveFake(tmb.FakeBinance):
    """Fake USDⓈ-M endpoints whose clock is the real UTC clock (the service's own clock)."""

    @property
    def now(self) -> pd.Timestamp:
        return pd.Timestamp.now(tz="UTC")

    @now.setter
    def now(self, value: pd.Timestamp) -> None:
        pass


def load_script():  # noqa: ANN201
    path = PROJECT_ROOT / "scripts" / "12_paper_run.py"
    spec = importlib.util.spec_from_file_location("paper_run_script_mgmt", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def env(tmp_path, monkeypatch):
    now = pd.Timestamp.now(tz="UTC")
    h1 = pd.date_range(end=now.floor("h") + pd.Timedelta(hours=2), periods=N + 2, freq="1h")
    h4 = pd.date_range(end=now.floor("4h") + pd.Timedelta(hours=8), periods=N + 2, freq="4h")
    frames = {
        Timeframe.H1: tmb._frame(h1, tmb._rows(N + 2, 450.0, 9.0, 60000.0, 6.0)),
        Timeframe.H4: tmb._frame(h4, tmb._rows(N + 2, 750.0, 30.0, 59700.0, 4.0)),
    }
    fake = LiveFake(frames, now)
    fake.info["symbols"].append({**fake.info["symbols"][0], "symbol": "SOLUSDT", "pair": "SOLUSDT"})
    base = load_config()
    base["paths"] = {
        **base["paths"],
        "signals_dir": str(tmp_path / "signals"),
        "paper_dir": str(tmp_path / "paper"),
        "runtime_dir": str(tmp_path / "runtime"),
    }
    market = load_market_data_config()
    for symbol in ("BTCUSDT", "SOLUSDT"):
        settings = MarketDataSettings.from_config(base, market, symbol=symbol)
        service = MarketDataService(BinanceFuturesMarketDataSource(http_get=fake), settings)
        service.connect()
        result = provision_symbol(
            service,
            base,
            settings,
            h1_anchor=h1[0],
            h4_anchor=h4[0],
            now=pd.Timestamp.now(tz="UTC"),
        )
        assert result == {"H1": "created", "H4": "created"}
        again = provision_symbol(
            service,
            base,
            settings,
            h1_anchor=h1[1],
            h4_anchor=h4[1],
            now=pd.Timestamp.now(tz="UTC"),
        )
        assert again == {"H1": "exists", "H4": "exists"}  # never overwritten (DOW-20)
    script = load_script()
    monkeypatch.setattr(
        script, "build_market_data_source", lambda s: BinanceFuturesMarketDataSource(http_get=fake)
    )
    return {"base": base, "market": market, "script": script, "fake": fake, "tmp": tmp_path}


ARGS = argparse.Namespace(once=True, max_cycles=None, interval=30, send=False)
LOG = logging.getLogger("test_paper_run_mgmt")


def heartbeat(env) -> dict:
    return json.loads((env["tmp"] / "runtime" / "bot_status.json").read_text(encoding="utf-8"))


def test_provisioned_manifests_are_reported(env):
    assert manifests_ready(env["base"], "SOLUSDT")
    summary = manifest_summary(env["base"], "SOLUSDT")
    assert summary["H1"]["exists"] and summary["H4"]["analysis_start_utc"]
    assert symbol_signals_dir(env["base"], "SOLUSDT", "BTCUSDT").name == "SOLUSDT"
    assert symbol_signals_dir(env["base"], "BTCUSDT", "BTCUSDT") == env["tmp"] / "signals"


def test_supervised_run_follows_the_registry_and_writes_the_heartbeat(env):
    base, script = env["base"], env["script"]
    RegistryStore(env["tmp"] / "runtime", default_symbol="BTCUSDT").add(
        SymbolEntry("SOLUSDT"), expected_revision=0, now=pd.Timestamp.now(tz="UTC")
    )
    settings = MarketDataSettings.from_config(base, env["market"])
    code = script.run_supervised(base, settings, ManagementSettings(apply_registry=True), ARGS, LOG)
    assert code == 0
    hb = heartbeat(env)
    assert hb["mode"] == "supervisor" and hb["stopped"] and hb["stop_reason"] == "completed"
    assert hb["registry_revision"] == 1 and hb["sending_enabled"] is False
    for symbol in ("BTCUSDT", "SOLUSDT"):
        rt = hb["symbols"][symbol]
        assert rt["state"] == "RUNNING" and rt["cycles"] == 1, rt
        assert rt["last_market_data_at"] is not None, rt  # data read through the fake
    assert not any("order" in url or "account" in url for url in env["fake"].calls)


def test_single_mode_keeps_one_symbol_and_writes_the_heartbeat(env):
    base, script = env["base"], env["script"]
    settings = MarketDataSettings.from_config(base, env["market"])
    service = MarketDataService(BinanceFuturesMarketDataSource(http_get=env["fake"]), settings)
    service.connect()
    assert script.run(service, base, settings, ManagementSettings(), ARGS, LOG) == 0
    hb = heartbeat(env)
    assert hb["mode"] == "single" and list(hb["symbols"]) == ["BTCUSDT"]
    assert hb["symbols"]["BTCUSDT"]["cycles"] == 1 and hb["stop_reason"] == "completed"


def test_a_second_bot_process_is_refused(env):
    base, script = env["base"], env["script"]
    settings = MarketDataSettings.from_config(base, env["market"])
    with RunnerLock(env["tmp"] / "signals"), pytest.raises(RunnerLockError):
        script.run_supervised(base, settings, ManagementSettings(apply_registry=True), ARGS, LOG)
    assert not (env["tmp"] / "runtime" / "bot_status.json").exists()


def _stop_after_first_wait(monkeypatch, script) -> None:  # noqa: ANN001
    """The dashboard asks for a stop while the bot waits for its next cycle."""

    def fake_wait(seconds, directory):  # noqa: ANN001, ANN202
        request_stop(directory, requested_at=pd.Timestamp.now(tz="UTC"))
        return True

    monkeypatch.setattr(script, "wait_or_stop", fake_wait)


def test_single_mode_stops_on_a_dashboard_request(env, monkeypatch):
    base, script = env["base"], env["script"]
    runtime = env["tmp"] / "runtime"
    request_stop(runtime, requested_at=pd.Timestamp.now(tz="UTC"))  # stale: cleared at start
    _stop_after_first_wait(monkeypatch, script)
    settings = MarketDataSettings.from_config(base, env["market"])
    service = MarketDataService(BinanceFuturesMarketDataSource(http_get=env["fake"]), settings)
    service.connect()
    args = argparse.Namespace(once=False, max_cycles=None, interval=30, send=False)
    assert script.run(service, base, settings, ManagementSettings(), args, LOG) == 0
    hb = heartbeat(env)
    assert hb["symbols"]["BTCUSDT"]["cycles"] == 1  # the stale request did not stop it
    assert hb["stopped"] and hb["stop_reason"] == "stopped by dashboard"
    assert hb["control"] == CONTROL_PROTOCOL and hb["timeframe"] == "H1"
    assert not stop_requested(runtime)


def test_supervised_run_stops_on_a_dashboard_request(env, monkeypatch):
    base, script = env["base"], env["script"]
    _stop_after_first_wait(monkeypatch, script)
    settings = MarketDataSettings.from_config(base, env["market"])
    args = argparse.Namespace(once=False, max_cycles=None, interval=30, send=False)
    code = script.run_supervised(base, settings, ManagementSettings(apply_registry=True), args, LOG)
    assert code == 0
    hb = heartbeat(env)
    assert hb["mode"] == "supervisor" and hb["stop_reason"] == "stopped by dashboard"
    assert not stop_requested(env["tmp"] / "runtime")
