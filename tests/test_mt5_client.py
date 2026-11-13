"""Unit tests for the MT5 client with a mocked MetaTrader5 module (no terminal needed)."""

from __future__ import annotations

import logging
import sys
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from fakes import FakeMT5, make_rates
from gold_forecast.data.mt5_client import (
    BrokerClock,
    BrokerTimezoneError,
    MT5Client,
    MT5ConnectionError,
    MT5Credentials,
    MT5DataError,
    MT5NotInstalledError,
    SymbolNotFoundError,
    iter_chunks,
    rates_to_frame,
)
from gold_forecast.data.quality import REQUIRED_COLUMNS

NY_CLOSE = BrokerClock("America/New_York", 7)  # UTC+2 winter / UTC+3 summer


def connected(api: FakeMT5) -> MT5Client:
    client = MT5Client(api=api)
    client.connect()
    return client


# --- Broker clock / UTC conversion ---------------------------------------------


@pytest.mark.parametrize(
    ("server", "utc"),
    [
        ("2024-01-10 10:00", "2024-01-10 08:00"),  # winter: server = UTC+2
        ("2024-07-10 10:00", "2024-07-10 07:00"),  # summer: server = UTC+3
    ],
)
def test_server_to_utc_new_york_close_server(server: str, utc: str) -> None:
    out = NY_CLOSE.server_to_utc(pd.DatetimeIndex([server]))
    assert out[0] == pd.Timestamp(utc, tz="UTC")
    assert str(out.tz) == "UTC"


def test_server_to_utc_other_zones() -> None:
    times = pd.DatetimeIndex(["2024-01-10 10:00"])
    assert BrokerClock("UTC").server_to_utc(times)[0] == pd.Timestamp("2024-01-10 10:00", tz="UTC")
    athens = BrokerClock("Europe/Athens").server_to_utc(times)[0]
    assert athens == pd.Timestamp("2024-01-10 08:00", tz="UTC")


def test_utc_to_server_and_request_round_trip() -> None:
    utc = datetime(2024, 7, 10, 7, 0, tzinfo=UTC)
    assert NY_CLOSE.utc_to_server(utc) == datetime(2024, 7, 10, 10, 0)
    request = NY_CLOSE.to_mt5_request(utc)
    assert request.tzinfo is UTC
    back = NY_CLOSE.server_to_utc(pd.DatetimeIndex([request.replace(tzinfo=None)]))[0]
    assert back == pd.Timestamp(utc)
    assert NY_CLOSE.utc_offset_at(utc) == timedelta(hours=3)


def test_server_to_utc_refuses_to_guess_dst_ambiguity() -> None:
    # 01:30 on 2024-11-03 happens twice in New York.
    with pytest.raises(BrokerTimezoneError):
        BrokerClock("America/New_York").server_to_utc(pd.DatetimeIndex(["2024-11-03 01:30"]))


def test_broker_clock_requires_configuration() -> None:
    with pytest.raises(BrokerTimezoneError, match="check-only"):
        BrokerClock.from_config({"broker_timezone": None})
    with pytest.raises(BrokerTimezoneError):
        BrokerClock("Mars/Olympus_Mons")
    clock = BrokerClock.from_config({"broker_timezone": "UTC", "broker_time_offset_hours": 2})
    assert clock == BrokerClock("UTC", 2)


def test_rates_to_frame_converts_to_canonical_utc_frame() -> None:
    rates = make_rates(["2024-01-10 10:00", "2024-01-10 11:00"])
    df = rates_to_frame(rates, NY_CLOSE)
    assert list(df.columns) == list(REQUIRED_COLUMNS)
    assert df.index.name == "time"
    assert df.index.tolist() == [
        pd.Timestamp("2024-01-10 08:00", tz="UTC"),
        pd.Timestamp("2024-01-10 09:00", tz="UTC"),
    ]
    assert df["real_volume"].dtype == "int64" and df["spread"].dtype == "int64"
    assert df["open"].iloc[0] == rates["open"][0]  # no rounding


def test_rates_to_frame_handles_empty_and_malformed_arrays() -> None:
    empty = rates_to_frame(make_rates([]), NY_CLOSE)
    assert empty.empty and list(empty.columns) == list(REQUIRED_COLUMNS)
    with pytest.raises(MT5DataError, match="close"):
        rates_to_frame(pd.DataFrame({"time": [0], "open": [1.0]}).to_records(index=False), NY_CLOSE)


def test_iter_chunks_is_contiguous() -> None:
    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 3, 12, tzinfo=UTC)
    chunks = list(iter_chunks(start, end, timedelta(days=1)))
    assert chunks[0][0] == start and chunks[-1][1] == end
    assert all(a[1] == b[0] for a, b in zip(chunks, chunks[1:], strict=False))
    assert len(chunks) == 3


# --- Connection ------------------------------------------------------------------


def test_connect_failure_raises_with_last_error_and_cleans_up() -> None:
    api = FakeMT5(
        init_ok=False, error=(-10003, "IPC initialize failed, MetaTrader 5 x64 not found")
    )
    client = MT5Client(api=api)
    with pytest.raises(MT5ConnectionError, match="-10003"):
        client.connect()
    assert not client.connected
    assert api.shutdown_calls == 1


def test_connect_uses_logged_in_terminal_by_default() -> None:
    api = FakeMT5()
    client = connected(api)
    args, kwargs = api.init_calls[0]
    assert args == ()
    assert "login" not in kwargs and "password" not in kwargs
    assert client.broker is not None and client.broker.server == "TestBroker-Demo"
    assert client.broker.account_type == "demo"


def test_connect_passes_path_and_credentials_without_logging_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    creds = MT5Credentials(
        login=5551234, password="s3cret-pass", server="Broker-Demo", terminal_path=r"C:\MT5\t.exe"
    )
    api = FakeMT5()
    with caplog.at_level(logging.DEBUG):
        MT5Client(creds, api=api).connect()
    args, kwargs = api.init_calls[0]
    assert args == (r"C:\MT5\t.exe",)
    assert kwargs["login"] == 5551234 and kwargs["password"] == "s3cret-pass"
    assert "s3cret-pass" not in caplog.text and "5551234" not in caplog.text
    assert "s3cret-pass" not in repr(creds) and "5551234" not in repr(creds)


def test_context_manager_shuts_down_on_error() -> None:
    api = FakeMT5()
    with pytest.raises(RuntimeError), MT5Client(api=api) as client:
        assert client.connected
        raise RuntimeError("boom")
    assert api.shutdown_calls == 1
    assert not client.connected


def test_missing_metatrader5_package_gives_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)  # makes the import fail
    with pytest.raises(MT5NotInstalledError, match=r"pip install"):
        MT5Client().connect()


def test_calls_before_connect_are_rejected() -> None:
    client = MT5Client(api=FakeMT5())
    with pytest.raises(MT5ConnectionError):
        client.resolve_symbol("XAUUSD")


# --- Symbols ---------------------------------------------------------------------


def test_unknown_symbol_suggests_but_does_not_pick_alternatives() -> None:
    api = FakeMT5(symbols=["XAUUSDm", "XAUUSD.a", "EURUSD", "GOLD"])
    client = connected(api)
    with pytest.raises(SymbolNotFoundError) as excinfo:
        client.resolve_symbol("XAUUSD")
    assert excinfo.value.suggestions == ["GOLD", "XAUUSD.a", "XAUUSDm"]
    assert api.selected == []


def test_hidden_symbol_is_selected_in_market_watch() -> None:
    api = FakeMT5(visible=False)
    assert connected(api).resolve_symbol("XAUUSD") == "XAUUSD"
    assert api.selected == ["XAUUSD"]


def test_estimate_server_offset_only_from_fresh_tick() -> None:
    now = datetime(2024, 1, 10, 12, 0, tzinfo=UTC)
    fresh = int(now.timestamp()) + 2 * 3600 - 3  # tick 3 s ago, server = UTC+2
    assert connected(FakeMT5(tick_time=fresh)).estimate_server_utc_offset("XAUUSD", now) == 2
    stale = int(now.timestamp()) + 2 * 3600 - 40 * 60  # 40 min old (market break)
    assert connected(FakeMT5(tick_time=stale)).estimate_server_utc_offset("XAUUSD", now) is None
    no_tick = connected(FakeMT5())
    assert no_tick.estimate_server_utc_offset("XAUUSD", now, wait_seconds=0) is None


def test_estimate_server_offset_waits_for_first_tick_after_select() -> None:
    # Regression: right after symbol_select() the terminal has no tick for a moment.
    now = datetime(2024, 1, 10, 12, 0, tzinfo=UTC)
    api = FakeMT5(tick_time=int(now.timestamp()) + 2 * 3600, ticks_missing_first=2)
    assert connected(api).estimate_server_utc_offset("XAUUSD", now, wait_seconds=5) == 2
    assert api.tick_calls == 3


# --- Rates -----------------------------------------------------------------------


def test_fetch_rates_chunks_without_losing_or_duplicating_candles() -> None:
    server_times = pd.date_range("2024-01-08 00:00", "2024-01-12 23:00", freq="1h")
    api = FakeMT5(make_rates(server_times))
    client = connected(api)
    start = datetime(2024, 1, 7, 22, 0, tzinfo=UTC)  # = 2024-01-08 00:00 server
    end = datetime(2024, 1, 12, 22, 0, tzinfo=UTC)  # exclusive

    df = client.fetch_rates("XAUUSD", "H1", start, end, NY_CLOSE, chunk_days=1)

    assert len(api.range_calls) == 5
    for (_, prev_to), (next_from, _) in zip(api.range_calls, api.range_calls[1:], strict=False):
        assert next_from - prev_to == timedelta(seconds=1)  # adjacent, inclusive bounds
    assert len(df) == len(server_times)
    assert not df.index.duplicated().any()
    assert df.index.min() == pd.Timestamp(start) and df.index.max() < pd.Timestamp(end)


def test_fetch_rates_none_is_an_error() -> None:
    api = FakeMT5(rates_return_none=True, error=(-2, "Invalid params"))
    client = connected(api)
    start, end = datetime(2024, 1, 8, tzinfo=UTC), datetime(2024, 1, 9, tzinfo=UTC)
    with pytest.raises(MT5DataError, match="Invalid params"):
        client.fetch_rates("XAUUSD", "H1", start, end, NY_CLOSE)


def test_fetch_rates_empty_window_is_not_an_error() -> None:
    client = connected(FakeMT5(make_rates([])))
    start, end = datetime(2024, 1, 6, tzinfo=UTC), datetime(2024, 1, 7, tzinfo=UTC)
    df = client.fetch_rates("XAUUSD", "H1", start, end, NY_CLOSE)
    assert df.empty and list(df.columns) == list(REQUIRED_COLUMNS)


def test_fetch_rates_rejects_naive_datetimes() -> None:
    client = connected(FakeMT5(make_rates([])))
    with pytest.raises(ValueError):
        client.fetch_rates("XAUUSD", "H1", datetime(2024, 1, 1), datetime(2024, 1, 2), NY_CLOSE)
