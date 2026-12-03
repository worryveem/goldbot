"""Theoretical Binance Futures leverage (LEV-001...004, DEC-LEV-001). Hand values from
TECHNICAL_SPEC §9.1: entry 3002, SL 2996, margin 5, loss 5 -> leverage = 3002 / 6."""

from __future__ import annotations

import copy
import dataclasses
import math

import pandas as pd
import pytest

from gold_forecast.config import load_strategy_config
from gold_forecast.strategy.risk import (
    LeverageSettings,
    RiskConfigError,
    compute_futures_leverage,
    load_leverage_settings,
)
from gold_forecast.strategy.trendline import Side

T = pd.Timestamp("2026-01-14 10:05", tz="UTC")
DEFAULT = LeverageSettings(
    exchange="binance_futures", contract="XAUUSDT", margin_usdt=5.0, target_loss_usdt=5.0
)


def test_lev_002_long_hand_value():
    lev = compute_futures_leverage(Side.BUY, 3002.0, 2996.0, settings=DEFAULT, computed_at=T)
    assert lev.distance_ratio == pytest.approx(6 / 3002)
    assert lev.leverage_theoretical == pytest.approx(3002 / 6)  # ~ 500.33, not rounded (Q-100)
    assert lev.notional_usdt == pytest.approx(5 * 3002 / 6)
    assert lev.includes_costs is False and lev.formula_version == "LEV-002/v1"
    assert (lev.exchange, lev.contract) == ("binance_futures", "XAUUSDT")


def test_lev_003_short_uses_the_same_formula():
    lev = compute_futures_leverage(Side.SELL, 2996.0, 3002.0, settings=DEFAULT, computed_at=T)
    assert lev.distance_ratio == pytest.approx(6 / 2996)
    assert lev.leverage_theoretical == pytest.approx(2996 / 6)


def test_lev_002_margin_different_from_target_loss():
    settings = LeverageSettings(
        "binance_futures", "XAUUSDT", margin_usdt=10.0, target_loss_usdt=5.0
    )
    lev = compute_futures_leverage(Side.BUY, 3002.0, 2996.0, settings=settings, computed_at=T)
    assert lev.leverage_theoretical == pytest.approx(3002 / 6 / 2)


@pytest.mark.parametrize(
    ("side", "entry", "sl"),
    [
        (Side.BUY, 3000.0, 3000.0),  # entry == SL: undefined, no invented number
        (Side.BUY, 3000.0, 3005.0),  # stop on the wrong side for a LONG
        (Side.SELL, 3000.0, 2995.0),  # stop on the wrong side for a SHORT
        (Side.BUY, math.nan, 2995.0),
        (Side.BUY, 3000.0, 0.0),
        (Side.BUY, -1.0, -2.0),
    ],
)
def test_lev_002_invalid_input_raises(side, entry, sl):
    with pytest.raises(ValueError):
        compute_futures_leverage(side, entry, sl, settings=DEFAULT, computed_at=T)


@pytest.mark.parametrize(
    ("field", "value"), [("margin_usdt", 0.0), ("target_loss_usdt", -5.0), ("contract", "")]
)
def test_lev_settings_refuse_invalid_values(field, value):
    kwargs = {
        "exchange": "binance_futures",
        "contract": "XAUUSDT",
        "margin_usdt": 5.0,
        "target_loss_usdt": 5.0,
    }
    kwargs[field] = value
    with pytest.raises(RiskConfigError):
        LeverageSettings(**kwargs)


def test_lev_config_defaults_and_missing_keys():
    settings = load_leverage_settings()
    # LEV-002 defaults 5 / 5 from configs/strategy.yaml; Q-108: BTCUSDT USDⓈ-M perpetual
    assert settings == dataclasses.replace(DEFAULT, contract="BTCUSDT")
    config = copy.deepcopy(load_strategy_config())
    del config["futures_leverage"]["margin_usdt"]
    with pytest.raises(RiskConfigError, match="ENG-15"):
        LeverageSettings.from_config(config)


def test_lev_004_record_has_no_liquidation_or_order_field():
    lev = compute_futures_leverage(Side.BUY, 3002.0, 2996.0, settings=DEFAULT, computed_at=T)
    keys = set(lev.to_dict())
    assert not {k for k in keys if "liquid" in k or "order" in k or "margin_mode" in k}
    with pytest.raises(ValueError):
        type(lev)(**{**lev.__dict__, "includes_costs": True})
