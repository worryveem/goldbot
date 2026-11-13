"""Opt-in integration tests against a real, logged-in MetaTrader 5 terminal.

Skipped by default. Run with ``pytest --run-mt5`` (or ``pytest -m mt5_live --run-mt5``).
These tests only read data: they never write to ``data/`` and never trade.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from gold_forecast.config import load_config, load_env
from gold_forecast.data.mt5_client import BrokerClock, MT5Client, MT5Credentials
from gold_forecast.data.quality import drop_unclosed_candles, validate_ohlcv

pytestmark = pytest.mark.mt5_live


@pytest.fixture(scope="module")
def client():  # noqa: ANN201
    load_env()
    with MT5Client(MT5Credentials.from_env()) as c:
        yield c


def test_terminal_connection_and_symbol(client: MT5Client) -> None:
    symbol = load_config()["data"]["symbol"]
    assert client.connected
    assert client.broker is not None
    assert client.resolve_symbol(symbol) == symbol


def test_recent_candles_pass_quality_checks(client: MT5Client) -> None:
    data_cfg = load_config()["data"]
    if not data_cfg.get("broker_timezone"):
        pytest.skip("data.broker_timezone is not configured yet (run --check-only first)")
    clock = BrokerClock.from_config(data_cfg)
    now = datetime.now(UTC)
    df = client.fetch_rates(data_cfg["symbol"], "H1", now - timedelta(days=7), now, clock)
    df = drop_unclosed_candles(df, now)
    report = validate_ohlcv(df, now=now)
    assert report.passed, report.errors
