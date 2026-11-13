"""End-to-end tests of step 01 with a mocked MT5 terminal and a temporary raw directory."""

from __future__ import annotations

import copy
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from fakes import FakeMT5, make_rates
from gold_forecast.config import load_config
from gold_forecast.data.collect import CollectionSettings, collect, run_check
from gold_forecast.data.mt5_client import (
    BrokerClock,
    BrokerTimezoneError,
    MT5Client,
    rates_to_frame,
)
from gold_forecast.data.quality import QualityError
from gold_forecast.data.storage import (
    MetadataMismatchError,
    RawPaths,
    load_candles,
    read_metadata,
)

CLOCK = BrokerClock("America/New_York", 7)  # January: server = UTC+2
# Mon 8 Jan 00:00 -> Fri 12 Jan 21:00 UTC, without the daily-break bar (22:00 UTC = 17:00 NY).
UTC_HOURS = pd.date_range("2024-01-08 00:00", "2024-01-12 21:00", freq="1h", tz="UTC")
UTC_HOURS = UTC_HOURS[UTC_HOURS.hour != 22]
SERVER_RATES = make_rates(UTC_HOURS.tz_localize(None) + pd.Timedelta(hours=2))

NOW_1 = datetime(2024, 1, 10, 12, 30, tzinfo=UTC)  # 12:00 bar still forming
NOW_2 = datetime(2024, 1, 12, 18, 30, tzinfo=UTC)


def make_config(raw_dir: Path, **data: Any) -> dict[str, Any]:
    config = copy.deepcopy(load_config())
    config["paths"]["raw_dir"] = str(raw_dir)
    config["data"].update(
        {
            "start_date": "2024-01-08",
            "broker_timezone": "America/New_York",
            "broker_time_offset_hours": 7,
            **data,
        }
    )
    return config


def make_client(
    now: datetime, rates: Any = SERVER_RATES, server_offset_h: int = 2, **kw: Any
) -> tuple[MT5Client, FakeMT5]:
    api = FakeMT5(rates, tick_time=int(now.timestamp()) + server_offset_h * 3600 - 5, **kw)
    client = MT5Client(api=api)
    client.connect()
    return client, api


def run(raw_dir: Path, now: datetime, *, full_refresh: bool = False, **client_kw: Any):  # noqa: ANN201
    settings = CollectionSettings.from_config(make_config(raw_dir), now)
    client, api = make_client(now, **client_kw)
    return collect(client, settings, now, full_refresh=full_refresh), api, settings


def expected_until(now: datetime) -> pd.DataFrame:
    df = rates_to_frame(SERVER_RATES, CLOCK)
    return df[df.index + pd.Timedelta(hours=1) <= now]


def test_first_run_downloads_closed_candles_and_writes_all_files(tmp_path: Path) -> None:
    result, _, settings = run(tmp_path, NOW_1)

    assert result.mode == "full"
    assert result.data_end == pd.Timestamp("2024-01-10 11:00", tz="UTC")  # not the 12:00 bar
    assert result.report.passed
    assert result.report.gap_counts == {"daily_break": 2}
    assert result.saved_paths == [
        settings.paths.parquet,
        settings.paths.csv,
        settings.paths.metadata,
    ]
    pd.testing.assert_frame_equal(load_candles(settings.paths), expected_until(NOW_1))

    meta = read_metadata(settings.paths.metadata)
    assert meta["symbol"] == "XAUUSD" and meta["timeframe"] == "H1"
    assert meta["broker_server"] == "TestBroker-Demo"
    assert meta["data_end_utc"] == "2024-01-10T11:00:00Z"
    assert meta["n_rows"] == result.n_rows
    assert meta["schema_version"] == 1
    assert "login" not in meta and "password" not in meta


def test_rerun_without_new_candles_leaves_files_unchanged(tmp_path: Path) -> None:
    _, _, settings = run(tmp_path, NOW_1)
    before = {p: p.read_bytes() for p in settings.paths.existing_files()}

    result, api, _ = run(tmp_path, NOW_1)

    assert result.mode == "up_to_date"
    assert result.saved_paths == []
    assert {p: p.read_bytes() for p in before} == before
    first_request = api.range_calls[0][0]  # overlap: starts 24 h before the last stored bar
    assert CLOCK.server_to_utc(pd.DatetimeIndex([first_request.replace(tzinfo=None)]))[0] == (
        pd.Timestamp("2024-01-09 11:00", tz="UTC")
    )


def test_incremental_update_appends_without_duplicates(tmp_path: Path) -> None:
    first, _, settings = run(tmp_path, NOW_1)
    second, _, _ = run(tmp_path, NOW_2)

    stored = load_candles(settings.paths)
    assert second.mode == "incremental"
    assert stored.index.is_unique
    assert second.merge is not None and second.merge.n_changed == 0
    assert second.merge.n_added == len(stored) - first.n_rows > 0
    pd.testing.assert_frame_equal(stored, expected_until(NOW_2))


def test_different_broker_server_is_not_merged(tmp_path: Path) -> None:
    _, _, settings = run(tmp_path, NOW_1)
    before = settings.paths.parquet.read_bytes()
    with pytest.raises(MetadataMismatchError, match="broker_server"):
        run(tmp_path, NOW_2, server="OtherBroker-Live")
    assert settings.paths.parquet.read_bytes() == before


def test_existing_data_without_metadata_is_not_merged(tmp_path: Path) -> None:
    _, _, settings = run(tmp_path, NOW_1)
    settings.paths.metadata.unlink()
    with pytest.raises(MetadataMismatchError, match="no metadata"):
        run(tmp_path, NOW_2)


def test_full_refresh_backs_up_previous_files(tmp_path: Path) -> None:
    run(tmp_path, NOW_1)
    result, _, settings = run(tmp_path, NOW_2, full_refresh=True)
    assert result.mode == "full"
    assert result.backup_dir is not None
    backed_up = load_candles(RawPaths.for_dataset(result.backup_dir, "XAUUSD", "H1"))
    pd.testing.assert_frame_equal(backed_up, expected_until(NOW_1))
    pd.testing.assert_frame_equal(load_candles(settings.paths), expected_until(NOW_2))


def test_invalid_data_is_never_written(tmp_path: Path) -> None:
    bad = SERVER_RATES.copy()
    bad["high"][3] = bad["low"][3] - 1.0
    with pytest.raises(QualityError, match="violate"):
        run(tmp_path, NOW_1, rates=bad)
    assert list(tmp_path.iterdir()) == []


def test_unverified_broker_timezone_stops_before_download(tmp_path: Path) -> None:
    settings = CollectionSettings.from_config(make_config(tmp_path, broker_timezone=None), NOW_1)
    client, api = make_client(NOW_1)
    with pytest.raises(BrokerTimezoneError, match="broker_timezone"):
        collect(client, settings, NOW_1)
    assert api.range_calls == []


def test_mismatching_broker_clock_stops_before_download(tmp_path: Path) -> None:
    settings = CollectionSettings.from_config(make_config(tmp_path), NOW_1)
    client, api = make_client(NOW_1, server_offset_h=3)  # terminal says UTC+3, config UTC+2
    with pytest.raises(BrokerTimezoneError, match="UTC\\+3"):
        collect(client, settings, NOW_1)
    assert api.range_calls == []


def test_short_broker_history_is_reported(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    settings = CollectionSettings.from_config(make_config(tmp_path, start_date="2023-06-01"), NOW_1)
    client, _ = make_client(NOW_1)
    with caplog.at_level(logging.WARNING):
        result = collect(client, settings, NOW_1)
    assert result.data_start == UTC_HOURS[0]
    assert "history starts at" in caplog.text


def test_check_only_reports_and_writes_nothing(tmp_path: Path) -> None:
    settings = CollectionSettings.from_config(make_config(tmp_path), NOW_1)
    client, api = make_client(NOW_1)
    check = run_check(client, settings, NOW_1)
    assert check.ok, check.problems
    assert check.estimated_offset_hours == 2 and check.configured_offset_hours == 2
    assert api.range_calls == []
    assert list(tmp_path.iterdir()) == []

    unset = CollectionSettings.from_config(make_config(tmp_path, broker_timezone=None), NOW_1)
    check = run_check(client, unset, NOW_1)
    assert not check.ok and "broker_timezone" in check.problems[0]


def test_settings_overrides_and_validation(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    settings = CollectionSettings.from_config(
        config, NOW_1, symbol="XAUUSDm", start="2024-01-09", end="2030-01-01"
    )
    assert settings.symbol == "XAUUSDm"
    assert settings.start == datetime(2024, 1, 9, tzinfo=UTC)
    assert settings.end == NOW_1  # future end clamped to now
    assert settings.paths.csv.name == "xauusdm_h1.csv"

    with pytest.raises(ValueError, match="UTC"):
        CollectionSettings.from_config(make_config(tmp_path, timezone="Asia/Ho_Chi_Minh"), NOW_1)
    config["data_collection"]["output_format"] = ["xlsx"]
    with pytest.raises(ValueError, match="output_format"):
        CollectionSettings.from_config(config, NOW_1)
