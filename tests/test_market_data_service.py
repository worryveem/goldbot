"""MarketDataService over a mocked MT5 terminal (FakeMT5) and over a historical replay.

No real terminal, broker account or network is needed (ENG-63).
"""

from __future__ import annotations

import pandas as pd
import pytest

from fakes import FakeMT5, make_rates
from gold_forecast.data.mt5_client import (
    MT5Client,
    MT5ConnectionError,
    MT5ConnectionLostError,
    MT5DataError,
    SymbolNotFoundError,
)
from gold_forecast.market_data.adapters import (
    MarketDataSource,
    MT5MarketDataSource,
    ReplayMarketDataSource,
    SymbolSpecificationError,
)
from gold_forecast.market_data.models import DataStatus, PriceSource, QuoteStatus, Timeframe
from gold_forecast.market_data.service import (
    MarketDataQualityError,
    MarketDataService,
    MarketDataUnavailableError,
)
from md_fixtures import (
    CLOCK,
    candles_from_server,
    h1_server_times,
    h4_server_times,
    make_settings,
    utc,
)

H1 = FakeMT5.TIMEFRAME_H1
H4 = FakeMT5.TIMEFRAME_H4
# "Now" = Tuesday 2026-01-13 15:30 server (13:30Z). Bars up to and including the forming
# H1 bar (15:00 server) and the forming H4 bar (12:00 server) exist in the terminal.
NOW = utc("2026-01-13 13:30")
H1_UNTIL_NOW = h1_server_times(days=2)[h1_server_times(days=2) <= pd.Timestamp("2026-01-13 15:00")]
H4_UNTIL_NOW = h4_server_times(days=2)[h4_server_times(days=2) <= pd.Timestamp("2026-01-13 12:00")]


def fake_terminal(**kwargs) -> FakeMT5:
    kwargs.setdefault(
        "rates_by_timeframe", {H1: make_rates(H1_UNTIL_NOW), H4: make_rates(H4_UNTIL_NOW)}
    )
    return FakeMT5(**kwargs)


def make_service(fake: FakeMT5, sleeps: list[float] | None = None, **overrides):
    settings = make_settings(**overrides)
    source = MT5MarketDataSource(MT5Client(api=fake), CLOCK)
    record = sleeps if sleeps is not None else []
    return MarketDataService(source, settings, now=lambda: NOW, sleep=record.append)


# -- connection / symbol ---------------------------------------------------------


def test_connect_reads_symbol_specification() -> None:
    fake = fake_terminal()
    service = make_service(fake)
    spec = service.connect()
    assert service.symbol == "XAUUSD"
    assert (spec.digits, spec.point, spec.trade_tick_size) == (2, 0.01, 0.01)
    assert spec.price_source is PriceSource.BID  # chart_mode 0 (DOW-18)
    assert spec.broker_server == "TestBroker-Demo"
    assert len(fake.init_calls) == 1


def test_symbol_with_broker_suffix_is_configurable() -> None:
    fake = fake_terminal(symbols=("XAUUSDm",))
    service = make_service(fake, symbol="XAUUSDm")
    assert service.connect().symbol == "XAUUSDm"
    assert service.get_latest_closed_candle("H1").symbol == "XAUUSDm"


def test_wrong_symbol_suggests_but_never_auto_picks() -> None:
    fake = fake_terminal(symbols=("XAUUSDm", "GOLD"))
    service = make_service(fake)
    with pytest.raises(SymbolNotFoundError) as exc:
        service.connect()
    assert "XAUUSDm" in exc.value.suggestions
    assert len(fake.init_calls) == 1  # not retried: a missing symbol is not transient


def test_hidden_symbol_is_selected() -> None:
    fake = fake_terminal(visible=False)
    make_service(fake).connect()
    assert fake.selected == ["XAUUSD"]


def test_invalid_symbol_metadata_rejected() -> None:
    fake = fake_terminal(symbol_props={"trade_tick_size": 0.0})
    with pytest.raises(SymbolSpecificationError, match="trade_tick_size"):
        make_service(fake).connect()


def test_initialize_failure_is_bounded() -> None:
    fake = fake_terminal(init_ok=False, error=(-6, "Terminal: Authorization failed"))
    sleeps: list[float] = []
    service = make_service(fake, sleeps)
    with pytest.raises(MarketDataUnavailableError, match="3 attempt"):
        service.connect()
    assert len(fake.init_calls) == 3 and len(sleeps) == 2


# -- closed candles ------------------------------------------------------------------


def test_latest_h1_excludes_forming_bar() -> None:
    fake = fake_terminal()
    service = make_service(fake)
    service.connect()
    series = service.get_latest_closed_candles("H1", 5)
    assert fake.from_pos_calls[-1] == ("XAUUSD", H1, 0, 6)  # one extra for the forming bar
    assert len(series) == 5
    assert series.frame.index[-1] == utc("2026-01-13 12:00")  # 14:00 server, closed 13:00Z
    assert (series.frame.index + pd.Timedelta(hours=1) <= NOW).all()
    assert all(c.is_closed for c in series)
    assert series.quality.status is DataStatus.OK


def test_latest_h4_waits_for_its_own_boundary() -> None:
    service = make_service(fake_terminal())
    service.connect()
    candle = service.get_latest_closed_candle("H4")
    # 12:00 server H4 bar (10:00Z) is forming until 14:00Z although H1 bars after it closed.
    assert candle.open_time == utc("2026-01-13 06:00")
    assert candle.close_time == utc("2026-01-13 10:00")


def test_timestamps_are_utc_from_server_time() -> None:
    service = make_service(fake_terminal())
    service.connect()
    frame = service.get_historical_candles("H1", utc("2026-01-11 00:00")).frame
    assert str(frame.index.tz) == "UTC"
    assert frame.index[0] == utc("2026-01-11 23:00")  # Monday 01:00 server (UTC+2)


def test_insufficient_history_is_reported() -> None:
    service = make_service(fake_terminal())
    service.connect()
    with pytest.raises(MarketDataQualityError) as exc:
        service.get_latest_closed_candles("H4", 500)
    assert exc.value.result.status is DataStatus.INSUFFICIENT


def test_empty_mt5_data() -> None:
    fake = fake_terminal(rates_by_timeframe={H1: make_rates([]), H4: make_rates([])})
    service = make_service(fake)
    service.connect()
    with pytest.raises(MarketDataQualityError) as exc:
        service.get_latest_closed_candles("H1", 3)
    assert exc.value.result.status is DataStatus.EMPTY


def test_mt5_none_without_ipc_error_is_retried_then_raised() -> None:
    fake = fake_terminal(rates_return_none=True, error=(-1, "Terminal: Call failed"))
    sleeps: list[float] = []
    service = make_service(fake, sleeps)
    service.connect()
    with pytest.raises(MarketDataUnavailableError) as exc:
        service.get_latest_closed_candles("H1", 3)
    assert isinstance(exc.value.__cause__, MT5DataError)
    assert len(fake.from_pos_calls) == 3 and len(sleeps) == 2


def test_connection_lost_reconnects_once_and_serves_data() -> None:
    fake = fake_terminal()
    service = make_service(fake)
    service.connect()
    fake.connection_lost = True
    series = service.get_latest_closed_candles("H1", 3)
    assert len(series) == 3
    assert len(fake.init_calls) == 2  # reconnected


def test_connection_lost_without_recovery_never_returns_data() -> None:
    fake = fake_terminal(restore_on_initialize=False)
    service = make_service(fake)
    service.connect()
    fake.connection_lost = True
    with pytest.raises(MarketDataUnavailableError) as exc:
        service.get_latest_closed_candles("H1", 3)
    assert isinstance(exc.value.__cause__, MT5ConnectionError)
    # 1 initial connect + one reconnect after each of the first 2 failed attempts: bounded.
    assert len(fake.init_calls) == 3


def test_client_detects_ipc_loss() -> None:
    fake = fake_terminal()
    client = MT5Client(api=fake)
    client.connect()
    assert client.is_alive()
    fake.connection_lost = True
    with pytest.raises(MT5ConnectionLostError):
        client.fetch_latest_rates("XAUUSD", "H1", 3, CLOCK)
    assert not client.connected


def test_stale_latest_data_fails_closed() -> None:
    service = make_service(fake_terminal())
    service.connect()
    later = NOW + pd.Timedelta(hours=6)  # market open, no new bars delivered
    with pytest.raises(MarketDataQualityError) as exc:
        service.get_latest_closed_candles("H1", 3, now=later)
    assert exc.value.result.status is DataStatus.STALE
    # A historical request at the same instant is not a freshness check.
    assert len(service.get_historical_candles("H1", utc("2026-01-13 00:00"), now=later)) > 0


def test_invalid_mt5_bars_never_reach_the_strategy() -> None:
    rates = make_rates(H1_UNTIL_NOW)
    rates["high"][-3] = rates["low"][-3] - 1.0
    service = make_service(fake_terminal(rates_by_timeframe={H1: rates}))
    service.connect()
    with pytest.raises(MarketDataQualityError) as exc:
        service.get_latest_closed_candles("H1", 5)
    assert exc.value.result.status is DataStatus.INVALID


def test_historical_end_is_clamped_to_now() -> None:
    service = make_service(fake_terminal())
    service.connect()
    series = service.get_historical_candles("H1", utc("2026-01-12 00:00"), utc("2026-02-01"))
    assert series.as_of == NOW
    assert series.frame.index[-1] + pd.Timedelta(hours=1) <= NOW


# -- quotes ----------------------------------------------------------------------------


def server_ms(ts_utc: pd.Timestamp) -> int:
    server = CLOCK.utc_index_to_server(pd.DatetimeIndex([ts_utc]))[0]
    return int((server - pd.Timestamp("1970-01-01")) / pd.Timedelta(milliseconds=1))


def test_quote_time_converted_and_spread_computed() -> None:
    tick_time = NOW - pd.Timedelta(seconds=2)
    fake = fake_terminal(tick={"bid": 2650.12, "ask": 2650.40, "time_msc": server_ms(tick_time)})
    service = make_service(fake)
    service.connect()
    q = service.get_current_quote()
    assert q.status is QuoteStatus.VALID
    assert q.quote_time == tick_time  # server time (UTC+2) converted back to UTC
    assert q.spread == pytest.approx(0.28)
    assert q.spread_points == pytest.approx(28.0)


def test_quote_missing_stale_and_unconfigured() -> None:
    old = NOW - pd.Timedelta(seconds=30)
    service = make_service(fake_terminal(tick={"bid": 1.0, "ask": 1.1, "time_msc": server_ms(old)}))
    service.connect()
    assert service.get_current_quote().status is QuoteStatus.STALE

    service = make_service(fake_terminal())  # no tick at all
    service.connect()
    assert service.get_current_quote().status is QuoteStatus.MISSING

    tick = {"bid": 1.0, "ask": 1.1, "time_msc": server_ms(NOW)}
    service = make_service(fake_terminal(tick=tick), quote_max_age_seconds=None)
    service.connect()
    assert service.get_current_quote().status is QuoteStatus.FRESHNESS_UNKNOWN


def test_quote_connection_lost_raises_instead_of_fake_quote() -> None:
    fake = fake_terminal(restore_on_initialize=False, tick={"bid": 1.0, "ask": 1.1, "time": 1})
    service = make_service(fake)
    service.connect()
    fake.connection_lost = True
    with pytest.raises(MarketDataUnavailableError):
        service.get_current_quote()


# -- live vs replay, multi-timeframe, ATR -------------------------------------------


def replay_service(now: pd.Timestamp) -> MarketDataService:
    """Replay over the FULL week (bars after ``now`` exist in storage)."""
    frames = {
        Timeframe.H1: candles_from_server(h1_server_times(days=5)),
        Timeframe.H4: candles_from_server(h4_server_times(days=5)),
    }
    source = ReplayMarketDataSource("XAUUSD", frames, now=now)
    return MarketDataService(source, make_settings(), now=lambda: now, sleep=lambda s: None)


def test_live_and_replay_give_identical_data_at_same_time() -> None:
    live = make_service(fake_terminal())
    live.connect()
    replay = replay_service(NOW)
    replay._with_retries("connect", replay._open, reconnect=False)  # no spec stored
    for tf, n in (("H1", 8), ("H4", 5)):
        a = live.get_latest_closed_candles(tf, n).frame
        b = replay.get_latest_closed_candles(tf, n).frame
        pd.testing.assert_frame_equal(a, b)


def test_replay_never_serves_future_bars() -> None:
    replay = replay_service(NOW)
    replay._with_retries("connect", replay._open, reconnect=False)
    series = replay.get_historical_candles("H1", utc("2026-01-01"), utc("2026-02-01"))
    assert series.frame.index[-1] == utc("2026-01-13 12:00")
    assert replay.get_current_quote().status is QuoteStatus.MISSING  # no historical ticks


def test_multi_timeframe_view_and_atr() -> None:
    service = make_service(fake_terminal())
    service.connect()
    view = service.get_multi_timeframe_view(h1_count=20, h4_count=5)
    assert view.as_of == NOW
    assert view.latest_h4 == utc("2026-01-13 06:00")
    atr_h1 = service.calculate_atr(view.h1)
    atr_h4 = service.calculate_atr(view.h4)
    assert atr_h1.timeframe is Timeframe.H1 and atr_h1.n_valid == 20 - 14
    assert atr_h4.timeframe is Timeframe.H4 and not atr_h4.is_sufficient  # 5 bars < 15


def test_sources_implement_protocol() -> None:
    assert isinstance(MT5MarketDataSource(MT5Client(api=FakeMT5()), CLOCK), MarketDataSource)
    assert isinstance(ReplayMarketDataSource("XAUUSD", {}, now=NOW), MarketDataSource)
