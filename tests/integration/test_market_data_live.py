"""Opt-in Market Data Engine checks against a real, logged-in MetaTrader 5 terminal.

Skipped by default; run with ``pytest --run-mt5``. Read-only: nothing is written to
``data/`` and no trading function exists in the code under test. Results of these tests
are UNVERIFIED in docs/TEST_REPORT.md until someone runs them on a real terminal.
"""

from __future__ import annotations

import pytest

from gold_forecast.config import load_config, load_env, load_market_data_config
from gold_forecast.data.mt5_client import MT5Client, MT5Credentials
from gold_forecast.market_data import (
    DataStatus,
    MarketDataService,
    MarketDataSettings,
    MT5MarketDataSource,
    Timeframe,
)

pytestmark = pytest.mark.mt5_live


@pytest.fixture(scope="module")
def service():  # noqa: ANN201
    load_env()
    settings = MarketDataSettings.from_config(load_config(), load_market_data_config())
    source = MT5MarketDataSource(MT5Client(MT5Credentials.from_env()), settings.broker_clock())
    with MarketDataService(source, settings) as svc:
        yield svc


def test_symbol_specification(service: MarketDataService) -> None:
    spec = service.get_symbol_info()
    assert spec.point > 0 and spec.trade_tick_size > 0 and spec.digits >= 0


@pytest.mark.parametrize("tf", [Timeframe.H1, Timeframe.H4])
def test_latest_closed_bars_direct_from_broker(service: MarketDataService, tf: Timeframe) -> None:
    series = service.get_latest_closed_candles(tf, 300, check_freshness=False)
    assert series.quality.status in (DataStatus.OK, DataStatus.WARNING)
    assert (series.frame.index + tf.duration <= series.as_of).all()
    assert service.calculate_atr(series).n_valid == 300 - 14


def test_quote_has_explicit_status(service: MarketDataService) -> None:
    quote = service.get_current_quote()
    assert quote.status.value in {
        "VALID",
        "MISSING",
        "STALE",
        "FRESHNESS_UNKNOWN",
        "CLOCK_SKEW",
        "INVALID_PRICES",
    }
