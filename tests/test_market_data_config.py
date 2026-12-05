"""Market data settings (ENG-14/15) and the analysis manifest (DOW-20, SWING-015, SWING-017)."""

from __future__ import annotations

import copy

import pandas as pd
import pytest

from gold_forecast.config import load_config, load_market_data_config
from gold_forecast.market_data.manifest import (
    DEFAULT_WARMUP_BARS,
    AnalysisManifest,
    AtrParityStatus,
    ManifestExistsError,
    data_snapshot_id,
    load_manifest,
    new_manifest,
    save_manifest,
)
from gold_forecast.market_data.models import PriceSource, SymbolSpecification, Timeframe
from gold_forecast.market_data.settings import MarketDataConfigError, MarketDataSettings
from md_fixtures import candles_from_server, h1_server_times, mt5_market_config, utc

# -- settings ------------------------------------------------------------------


def test_project_configs_load() -> None:
    settings = MarketDataSettings.from_config(load_config(), load_market_data_config())
    assert settings.is_binance and settings.symbol == "BTCUSDT"  # Q-108
    assert settings.binance_contract_type == "PERPETUAL"
    assert settings.binance_base_url == "https://fapi.binance.com"
    assert settings.timeframes == (Timeframe.H1, Timeframe.H4, Timeframe.M15)  # DEC-M15-001
    assert settings.atr_period == 14 and settings.atr_method == "sma_true_range"
    assert settings.quote_max_age_seconds == 15.0  # owner decision Q-074 (2026-12-03)
    clock = settings.broker_clock()
    assert clock.timezone == "UTC" and clock.offset_hours == 0  # Q-108: UTC, no broker clock
    assert settings.gap_rules.continuous  # 24/7
    assert settings.max_unexpected_gap_hours == 0.5  # any missing bar is a long gap


def test_legacy_mt5_configs_load() -> None:
    settings = MarketDataSettings.from_config(load_config(), mt5_market_config())
    assert not settings.is_binance
    assert settings.symbol == "XAUUSD"  # inherited from base.yaml data.symbol
    assert settings.broker_clock().timezone == "Europe/Athens"
    assert settings.max_unexpected_gap_hours == 3 and not settings.gap_rules.continuous


def test_symbol_override_and_config_symbol() -> None:
    md = load_market_data_config()
    assert MarketDataSettings.from_config(load_config(), md, symbol="GOLD").symbol == "GOLD"
    md = {**md, "symbol": "XAUUSDm"}
    assert MarketDataSettings.from_config(load_config(), md).symbol == "XAUUSDm"


@pytest.mark.parametrize(
    ("path", "value", "match"),
    [
        (("atr", "method"), "wilder", "SWING-016"),
        (("atr", "period"), 0, "atr.period"),
        (("timeframes",), ["H1", "M7"], "Invalid timeframe"),
        (("connection", "max_attempts"), 0, "max_attempts"),
        (("quote", "max_age_seconds"), -1, "max_age_seconds"),
        (("history", "latest_bars"), {"H1": 10}, "latest_bars.H4"),
    ],
)
def test_invalid_market_data_config_rejected(path, value, match) -> None:
    md = copy.deepcopy(load_market_data_config())
    node = md
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(MarketDataConfigError, match=match):
        MarketDataSettings.from_config(load_config(), md)


def test_unverified_broker_clock_refused() -> None:
    base = copy.deepcopy(load_config())
    base["data"]["broker_timezone"] = None
    settings = MarketDataSettings.from_config(base, mt5_market_config())
    with pytest.raises(Exception, match="broker_timezone"):
        settings.broker_clock()


def test_symbol_specification_validation_and_hash() -> None:
    spec = SymbolSpecification(
        "XAUUSD", "Srv", 2, 0.01, 0.01, PriceSource.BID, utc("2026-01-12 00:00")
    )
    same = SymbolSpecification(
        "XAUUSD", "Srv", 2, 0.01, 0.01, PriceSource.BID, utc("2026-02-01 00:00")
    )
    assert spec.spec_hash == same.spec_hash  # retrieval time is not part of the identity
    assert spec.points_to_price(25) == pytest.approx(0.25)
    with pytest.raises(ValueError, match="point"):
        SymbolSpecification("XAUUSD", "Srv", 2, 0.0, 0.01, PriceSource.BID, utc("2026-01-12"))
    with pytest.raises(ValueError, match="naive"):
        SymbolSpecification(
            "XAUUSD", "Srv", 2, 0.01, 0.01, PriceSource.BID, pd.Timestamp("2026-01-12")
        )
    assert PriceSource.from_chart_mode(1) is PriceSource.LAST
    assert PriceSource.from_chart_mode(None) is PriceSource.UNKNOWN


# -- manifest -------------------------------------------------------------------------


def manifest(frame: pd.DataFrame) -> AnalysisManifest:
    return new_manifest(
        symbol="XAUUSD",
        timeframe="H1",
        broker_server="TestBroker-Demo",
        broker_timezone="Europe/Athens",
        broker_time_offset_hours=0,
        analysis_start_utc=frame.index[0],
        warmup_bars=250,
        frame=frame,
        created_at=utc("2026-01-20 00:00"),
        algorithm_versions={"atr": "sma_true_range/1"},
    )


def test_manifest_roundtrip_and_no_silent_reseed(tmp_path) -> None:
    frame = candles_from_server(h1_server_times())
    path = tmp_path / "xauusd_h1.manifest.json"
    m = manifest(frame)
    assert m.atr_parity_status is AtrParityStatus.UNVERIFIED
    assert not m.live_alerts_allowed  # SWING-017
    save_manifest(m, path)
    assert load_manifest(path) == m
    with pytest.raises(ManifestExistsError, match="DOW-20"):
        save_manifest(manifest(frame.iloc[10:]), path)
    assert load_manifest(path).analysis_start_utc == frame.index[0]
    assert load_manifest(tmp_path / "missing.json") is None


def test_snapshot_id_tracks_data() -> None:
    frame = candles_from_server(h1_server_times())
    assert data_snapshot_id(frame) == data_snapshot_id(frame.copy())
    changed = frame.copy()
    changed.iloc[5, changed.columns.get_loc("close")] += 0.01
    assert data_snapshot_id(changed) != data_snapshot_id(frame)


def test_manifest_default_warmup_is_250_real_bars(tmp_path) -> None:
    frame = candles_from_server(h1_server_times())
    m = new_manifest(
        symbol="XAUUSD",
        timeframe="H4",
        broker_server="TestBroker-Demo",
        broker_timezone="Europe/Athens",
        broker_time_offset_hours=0,
        analysis_start_utc=frame.index[0],
        frame=frame,
        created_at=utc("2026-01-20 00:00"),
    )
    assert m.warmup_bars == DEFAULT_WARMUP_BARS == 250  # SWING-015 / DATA_CONTRACTS §1.3
    assert m.atr_parity_status is AtrParityStatus.UNVERIFIED and not m.live_alerts_allowed
    path = tmp_path / "m.json"
    save_manifest(m, path)
    assert load_manifest(path).warmup_bars == 250
    save_manifest(m, path, overwrite=True)  # explicit, documented re-provisioning only
    with pytest.raises(ValueError, match="warmup_bars"):
        new_manifest(
            symbol="XAUUSD",
            timeframe="H4",
            broker_server=None,
            broker_timezone="Europe/Athens",
            broker_time_offset_hours=0,
            analysis_start_utc=frame.index[0],
            frame=frame,
            created_at=utc("2026-01-20 00:00"),
            warmup_bars=-1,
        )
