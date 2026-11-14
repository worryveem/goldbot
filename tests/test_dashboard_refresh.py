"""Manual data refresh with a mocked MT5 terminal (SYNTHETIC candles, temporary project)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from fakes import FakeMT5, make_dashboard_settings, make_random_walk_candles, make_rates
from gold_forecast.dashboard import data_service as ds
from gold_forecast.dashboard import refresh_service as rs
from gold_forecast.data.dataset import DatasetSettings, build_dataset, read_frame, save_dataset
from gold_forecast.data.mt5_client import MT5Client

CANDLES = make_random_walk_candles(start="2024-01-08 00:00", days=70, seed=3)
CUT = pd.Timestamp("2024-03-01 00:00", tz="UTC")  # research snapshot ends here
NOW = datetime(2024, 3, 15, 12, 30, tzinfo=UTC)  # Friday; 12:00 bar still forming


class TradingGuardMT5(FakeMT5):
    """FakeMT5 that fails the test if any order / position function is touched."""

    def __getattr__(self, name: str) -> Any:
        if name.startswith(("order", "position")):
            raise AssertionError(f"trading function {name} must never be called")
        raise AttributeError(name)


def server_rates(candles: pd.DataFrame):
    """Rates in server clock: America/New_York + 7h (UTC+2 / UTC+3 with US DST)."""
    local = candles.index.tz_convert("America/New_York").tz_localize(None)
    return make_rates(local + pd.Timedelta(hours=7))


def tick_time(now: datetime) -> int:
    offset = pd.Timestamp(now).tz_convert("America/New_York").utcoffset().total_seconds()
    return int(now.timestamp() + offset + 7 * 3600) - 5


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def project(tmp_path):
    """Temporary project: research dataset built from candles before CUT (trained schema)."""
    settings = make_dashboard_settings(tmp_path)
    settings.config["data"].update(
        start_date="2024-01-08",
        broker_timezone="America/New_York",
        broker_time_offset_hours=7,
    )
    ds_settings = DatasetSettings.from_configs(settings.config, settings.feature_config)
    built = build_dataset(CANDLES[CANDLES.index < CUT], ds_settings, lookahead=False)
    save_dataset(built, settings.path("processed_dir"), settings.path("reports_dir") / "features")
    processed = sorted(settings.path("processed_dir").rglob("*.*"))
    return settings, {p: _digest(p) for p in processed}


def client_factory(api: FakeMT5):
    return lambda: MT5Client(api=api)


def test_refresh_writes_live_data_and_keeps_research_untouched(project) -> None:
    settings, digests = project
    api = TradingGuardMT5(server_rates(CANDLES), tick_time=tick_time(NOW))
    messages: list[str] = []
    result = rs.refresh_data(
        settings, now=NOW, client_factory=client_factory(api), progress=messages.append
    )
    assert result.success, [(s.name, s.detail) for s in result.steps]
    assert result.raw_updated and result.live_written and messages
    assert api.shutdown_calls >= 1
    # Research datasets (features, splits, schema) are byte-for-byte unchanged.
    assert {p: _digest(p) for p in digests} == digests
    # Live data: only closed candles, schema = trained schema, record written last.
    record = ds.read_live_record(settings)
    assert record["status"] == "success"
    assert record["schema_fingerprint"] == ds.trained_schema_fingerprint(settings)
    live = ds.live_files(settings)
    candles = ds.load_candles(live.candles)
    assert candles.index[-1] == pd.Timestamp("2024-03-15 11:00", tz="UTC")
    inference = read_frame(live.inference_ready)
    assert inference.index[-1] == candles.index[-1]
    assert not any(c.startswith(("target_", "use_")) for c in inference.columns)
    res = ds.resolve_data_files(settings)
    assert res.files.source == ds.SOURCE_LIVE


def test_refresh_connection_failure_keeps_existing_data(project) -> None:
    settings, digests = project
    api = TradingGuardMT5(server_rates(CANDLES), init_ok=False, error=(-10003, "IPC failed"))
    result = rs.refresh_data(settings, now=NOW, client_factory=client_factory(api))
    assert not result.success and not result.live_written and not result.raw_updated
    assert result.steps[-1].status == rs.STEP_FAILED
    assert "existing data was kept" in result.message
    assert not ds.live_record_path(settings).exists()
    assert {p: _digest(p) for p in digests} == digests


def test_refresh_refuses_schema_change(project) -> None:
    settings, _ = project
    changed = make_dashboard_settings(
        settings.live_data_dir.parents[1],
        settings.dl,
        config=settings.config,
        feature_config=_with_other_rsi(settings.feature_config),
    )
    api = TradingGuardMT5(server_rates(CANDLES), tick_time=tick_time(NOW))
    result = rs.refresh_data(changed, now=NOW, client_factory=client_factory(api))
    assert not result.success and result.steps[-1].name == "Schema"
    assert "never retrains" in result.message
    assert not ds.read_live_record(changed)  # nothing committed


def _with_other_rsi(cfg: dict[str, Any]) -> dict[str, Any]:
    """Copy of features.yaml with a different RSI period (=> different schema)."""
    import copy

    out = copy.deepcopy(cfg)

    def walk(node: Any) -> bool:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("rsi_period", "rsi_periods", "rsi") and not isinstance(value, dict):
                    node[key] = [21] if isinstance(value, list) else 21
                    return True
                if walk(value):
                    return True
        return False

    assert walk(out), "features.yaml has no RSI period to change"
    return out


def test_read_only_mode_without_mt5(project, monkeypatch) -> None:
    settings, digests = project
    monkeypatch.setattr(rs, "mt5_environment", lambda: (False, "MT5 not installed: read-only."))
    result = rs.refresh_data(settings, now=NOW)
    assert not result.success and result.steps[0].name == "Environment"
    assert "read-only" in result.message
    assert {p: _digest(p) for p in digests} == digests


def test_mt5_environment_does_not_import_metatrader() -> None:
    import sys

    before = "MetaTrader5" in sys.modules
    ok, message = rs.mt5_environment()
    assert isinstance(ok, bool) and message
    assert ("MetaTrader5" in sys.modules) == before
