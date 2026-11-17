"""``MarketDataService.sync_history`` with a mocked MT5 terminal (Prompt #04, boundary 8.4).

Covers a connection lost in the middle of the download: bounded retries with reconnect,
no stored bar lost or duplicated, nothing written (and the sync not recorded as done)
while the download is incomplete, and non-connection errors are never retried.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from fakes import FakeMT5, make_rates
from gold_forecast.config import load_config, load_market_data_config
from gold_forecast.data.mt5_client import MT5Client, MT5ConnectionError
from gold_forecast.data.quality import QualityError
from gold_forecast.data.storage import MetadataMismatchError, RawPaths, load_candles, read_metadata
from gold_forecast.market_data.adapters import MT5MarketDataSource, ReplayMarketDataSource
from gold_forecast.market_data.models import Timeframe
from gold_forecast.market_data.service import (
    MarketDataError,
    MarketDataService,
    MarketDataUnavailableError,
    SymbolSpecificationMismatchError,
)
from gold_forecast.market_data.settings import MarketDataSettings
from md_fixtures import CLOCK, candles_from_server, h4_server_times, utc

H4 = FakeMT5.TIMEFRAME_H4
WEEK_H4 = h4_server_times()  # Mon 2026-01-12 .. Fri 2026-01-16, server 00/04/.../20
NOW_1 = utc("2026-01-14 12:30")  # Wednesday: H4 bar 12:00 server (10:00Z) is forming
NOW_2 = utc("2026-01-17 10:00")  # Saturday: the whole week is closed


def base_config(raw_dir: Path) -> dict[str, Any]:
    config = copy.deepcopy(load_config())
    config["paths"]["raw_dir"] = str(raw_dir)
    config["data"].update(
        {
            "symbol": "XAUUSD",
            "start_date": "2026-01-11",  # UTC: the first bar opens Sunday 22:00Z
            "broker_timezone": "Europe/Athens",
            "broker_time_offset_hours": 0,
        }
    )
    config["data_collection"]["chunk_days"] = 1  # several requests -> a mid-download drop
    return config


class DroppingMT5(FakeMT5):
    """FakeMT5 whose link dies on the ``drop_on_call``-th ``copy_rates_range`` request."""

    def __init__(self, *args: Any, drop_on_call: int | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.drop_on_call = drop_on_call

    def copy_rates_range(self, symbol, timeframe, date_from, date_to):  # noqa: ANN001, ANN201
        if self.drop_on_call is not None and len(self.range_calls) + 1 == self.drop_on_call:
            self.connection_lost = True
        return super().copy_rates_range(symbol, timeframe, date_from, date_to)


def terminal(now: pd.Timestamp, **kwargs: Any) -> DroppingMT5:
    server_epoch = int(now.timestamp()) + 2 * 3600  # January: server = UTC+2
    now_server = CLOCK.utc_index_to_server(pd.DatetimeIndex([now]))[0]
    week = WEEK_H4
    visible = week[week <= now_server]
    kwargs.setdefault("rates_by_timeframe", {H4: make_rates(visible)})
    return DroppingMT5(tick_time=server_epoch - 5, **kwargs)


def service_for(fake: FakeMT5, raw_dir: Path, now: pd.Timestamp) -> MarketDataService:
    settings = MarketDataSettings.from_config(base_config(raw_dir), load_market_data_config())
    settings = dataclasses.replace(settings, retry_delay_seconds=0.0, verify_broker_clock=False)
    source = MT5MarketDataSource(MT5Client(api=fake), CLOCK, chunk_days=1)
    service = MarketDataService(source, settings, now=lambda: now, sleep=lambda _s: None)
    service.connect()
    return service


def snapshot(directory: Path) -> dict[str, str]:
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.iterdir())
        if p.is_file()
    }


def expected_closed(now: pd.Timestamp) -> pd.DataFrame:
    frame = candles_from_server(WEEK_H4)
    return frame[frame.index + pd.Timedelta(hours=4) <= now]


def stored(raw_dir: Path) -> pd.DataFrame:
    return load_candles(RawPaths.for_dataset(raw_dir, "XAUUSD", "H4"))


def test_sync_writes_only_closed_bars_and_symbol_spec(tmp_path: Path) -> None:
    result = service_for(terminal(NOW_1), tmp_path, NOW_1).sync_history("H4")
    data = stored(tmp_path)
    assert result.mode == "full"
    pd.testing.assert_index_equal(data.index, expected_closed(NOW_1).index)
    assert data.index[-1] == utc("2026-01-14 06:00")  # 08:00 server; 12:00 server forming
    spec = read_metadata(tmp_path / "xauusd_h4.symbol.json")
    assert spec is not None and spec["trade_tick_size"] == 0.01


def test_connection_lost_mid_sync_recovers_without_loss_or_duplicates(tmp_path: Path) -> None:
    service_for(terminal(NOW_1), tmp_path, NOW_1).sync_history("H4")
    before = stored(tmp_path)

    fake = terminal(NOW_2, drop_on_call=2)
    result = service_for(fake, tmp_path, NOW_2).sync_history("H4")

    data = stored(tmp_path)
    assert result.mode == "incremental"
    assert len(fake.init_calls) == 2  # initial connect + exactly one reconnect
    assert data.index.is_unique and data.index.is_monotonic_increasing
    pd.testing.assert_index_equal(data.index, expected_closed(NOW_2).index)
    pd.testing.assert_frame_equal(data.loc[before.index], before)  # stored bars kept as is
    assert len(data) == len(WEEK_H4) == 30


def test_sync_that_never_recovers_writes_nothing_and_is_bounded(tmp_path: Path) -> None:
    service_for(terminal(NOW_1), tmp_path, NOW_1).sync_history("H4")
    manifest = tmp_path / "xauusd_h4.manifest.json"
    manifest.write_text('{"analysis_start_utc": "2026-01-12T00:00:00Z"}\n', encoding="utf-8")
    before = snapshot(tmp_path)
    meta_before = read_metadata(tmp_path / "xauusd_h4.meta.json")

    fake = terminal(NOW_2, drop_on_call=2, restore_on_initialize=False)
    service = service_for(fake, tmp_path, NOW_2)
    with pytest.raises(MarketDataUnavailableError) as exc:
        service.sync_history("H4")

    assert isinstance(exc.value.__cause__, MT5ConnectionError)
    assert len(fake.init_calls) == 3  # 1 connect + 1 reconnect after each failed attempt
    assert snapshot(tmp_path) == before  # data, metadata, spec sidecar and manifest intact
    assert read_metadata(tmp_path / "xauusd_h4.meta.json") == meta_before  # not "done"
    assert not list(tmp_path.glob(".*.tmp"))


def test_first_sync_interrupted_leaves_no_files(tmp_path: Path) -> None:
    fake = terminal(NOW_2, drop_on_call=2, restore_on_initialize=False)
    with pytest.raises(MarketDataUnavailableError):
        service_for(fake, tmp_path, NOW_2).sync_history("H4")
    assert snapshot(tmp_path) == {}  # no partial data, no metadata, no spec sidecar


def test_invalid_new_bars_are_not_retried_and_not_written(tmp_path: Path) -> None:
    service_for(terminal(NOW_1), tmp_path, NOW_1).sync_history("H4")
    before = snapshot(tmp_path)
    rates = make_rates(WEEK_H4)
    rates["high"][-1] = rates["low"][-1] - 1.0  # broken OHLC in a new bar
    fake = terminal(NOW_2, rates_by_timeframe={H4: rates})
    with pytest.raises(QualityError):
        service_for(fake, tmp_path, NOW_2).sync_history("H4")
    assert len(fake.init_calls) == 1  # a data error is not a connection problem
    assert len(set(fake.range_calls)) == len(fake.range_calls)  # one download pass only
    assert snapshot(tmp_path) == before


def test_stored_data_of_another_broker_is_not_merged(tmp_path: Path) -> None:
    service_for(terminal(NOW_1), tmp_path, NOW_1).sync_history("H4")
    (tmp_path / "xauusd_h4.symbol.json").unlink()  # isolate the raw-metadata identity check
    before = snapshot(tmp_path)
    fake = terminal(NOW_2, server="OtherBroker-Live")
    with pytest.raises(MetadataMismatchError):
        service_for(fake, tmp_path, NOW_2).sync_history("H4")
    assert len(fake.init_calls) == 1 and fake.range_calls == []
    assert snapshot(tmp_path) == before


def test_changed_symbol_specification_is_refused(tmp_path: Path) -> None:
    service_for(terminal(NOW_1), tmp_path, NOW_1).sync_history("H4")
    before = snapshot(tmp_path)
    fake = terminal(NOW_2, symbol_props={"trade_tick_size": 0.05})
    with pytest.raises(SymbolSpecificationMismatchError):
        service_for(fake, tmp_path, NOW_2).sync_history("H4")
    assert fake.range_calls == [] and snapshot(tmp_path) == before


def test_sync_needs_the_mt5_source(tmp_path: Path) -> None:
    settings = MarketDataSettings.from_config(base_config(tmp_path), load_market_data_config())
    replay = ReplayMarketDataSource("XAUUSD", {Timeframe.H4: expected_closed(NOW_2)}, now=NOW_2)
    service = MarketDataService(replay, settings, now=lambda: NOW_2)
    with pytest.raises(MarketDataError, match="MT5"):
        service.sync_history("H4")
