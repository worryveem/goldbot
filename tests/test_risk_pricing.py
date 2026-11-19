"""Unit tests of the Risk Engine price arithmetic (RISK-001, RISK-003, RISK-004, RISK-007,
RISK-010, RISK-014, RISK-016). Hand-computed values only (ENG-60)."""

from __future__ import annotations

import math

import pytest

from gold_forecast.strategy.risk import (
    CostModel,
    PricePurpose,
    RoundDirection,
    gross_rr,
    meets_ratio,
    round_for,
    round_to_tick,
    rounding_direction,
    sl_buffer,
    worst_entry,
)
from gold_forecast.strategy.trendline import Side

BUY, SELL = Side.BUY, Side.SELL


# -- RISK-001 buffer -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("atr", "spread", "tick", "expected"),
    [
        (4.0, 0.30, 0.01, 1.0),  # 0.25 * ATR wins
        (0.8, 0.30, 0.01, 0.30),  # spread wins
        (0.01, 0.0, 0.25, 0.50),  # 2 * tick wins (tick 0.25: point != tick_size)
    ],
)
def test_risk_001_buffer_is_the_max_of_three_terms(atr, spread, tick, expected):
    got = sl_buffer(atr, spread, tick, atr_mult=0.25, spread_mult=1, tick_mult=2)
    assert got == pytest.approx(expected)


@pytest.mark.parametrize(
    ("atr", "spread", "tick"),
    [(0.0, 0.3, 0.01), (math.nan, 0.3, 0.01), (1.0, -0.1, 0.01), (1.0, 0.3, 0.0)],
)
def test_risk_008_buffer_refuses_invalid_atr_spread_or_tick(atr, spread, tick):
    with pytest.raises(ValueError):
        sl_buffer(atr, spread, tick, atr_mult=0.25, spread_mult=1, tick_mult=2)


# -- RISK-010 / RISK-016 rounding --------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "tick", "direction", "expected"),
    [
        (96.521425, 0.01, RoundDirection.DOWN, 96.52),
        (96.521425, 0.01, RoundDirection.UP, 96.53),
        (102.22000000000001, 0.01, RoundDirection.DOWN, 102.22),  # float noise: on the grid
        (101.99999999999999, 0.01, RoundDirection.UP, 102.0),
        (100.1, 0.25, RoundDirection.UP, 100.25),  # tick 0.25
        (100.1, 0.25, RoundDirection.DOWN, 100.0),
    ],
)
def test_risk_010_round_to_tick(price, tick, direction, expected):
    assert round_to_tick(price, tick, direction) == expected


def test_risk_016_rounding_directions_preserve_each_constraint():
    # SL away from entry; TP_2R away (keeps >= 2R); TP_ext / 4R toward entry (never beyond)
    assert rounding_direction(BUY, PricePurpose.STOP) is RoundDirection.DOWN
    assert rounding_direction(SELL, PricePurpose.STOP) is RoundDirection.UP
    assert rounding_direction(BUY, PricePurpose.TARGET_MIN_R) is RoundDirection.UP
    assert rounding_direction(SELL, PricePurpose.TARGET_MIN_R) is RoundDirection.DOWN
    assert rounding_direction(BUY, PricePurpose.TARGET_CAP) is RoundDirection.DOWN
    assert rounding_direction(SELL, PricePurpose.TARGET_CAP) is RoundDirection.UP
    assert round_for(BUY, PricePurpose.STOP, 96.521, 0.01) == 96.52
    assert round_for(SELL, PricePurpose.STOP, 103.978, 0.01) == 103.98


def test_risk_016_rounding_tp_2r_toward_entry_would_break_risk_004():
    """Why DEC-RISK-001 rounds TP_2R away from entry: toward entry gives < 2.0 net."""
    costs = CostModel(BUY, 0.01, 0.0, 0.0)
    exact = costs.target_for_r(100.005, 98.0, 2.0)  # 100.015 + 0.01 + 2*2.025 = 104.075
    risk = costs.risk(100.005, 98.0)
    toward = round_to_tick(exact, 0.01, RoundDirection.DOWN)
    away = round_for(BUY, PricePurpose.TARGET_MIN_R, exact, 0.01)
    assert not meets_ratio(costs.reward(100.005, toward), risk, 2.0, 0.01)
    assert meets_ratio(costs.reward(100.005, away), risk, 2.0, 0.01)


# -- RISK-003 worst-case entry ---------------------------------------------------------------


@pytest.mark.parametrize(("low", "high"), [(97.575, 98.4), (100.0, 100.0), (99.0, 103.5)])
def test_risk_003_worst_entry_is_the_band_edge_never_the_midpoint(low, high):
    assert worst_entry(BUY, low, high) == high
    assert worst_entry(SELL, low, high) == low


def test_risk_003_worst_entry_refuses_an_inverted_band():
    with pytest.raises(ValueError):
        worst_entry(BUY, 2.0, 1.0)


# -- RISK-003 / RISK-007 / RISK-014 cost model ------------------------------------------------


def test_risk_007_buy_net_risk_and_reward_with_slippage_only():
    costs = CostModel(BUY, slippage=0.01, entry_rate=0.0, exit_rate=0.0)
    assert costs.risk(98.4, 96.52) == pytest.approx(1.90)
    assert costs.reward(98.4, 104.6) == pytest.approx(6.18)
    assert costs.target_for_r(98.4, 96.52, 2.0) == pytest.approx(102.22)


def test_risk_002_sell_is_symmetric_on_the_ask_exit_side():
    costs = CostModel(SELL, slippage=0.01, entry_rate=0.0, exit_rate=0.0)
    assert costs.risk(101.9, 103.98) == pytest.approx(2.10)
    assert costs.reward(101.9, 95.4) == pytest.approx(6.48)
    assert costs.target_for_r(101.9, 103.98, 2.0) == pytest.approx(97.68)


def test_risk_014_fee_rate_of_the_price_per_side_hand_values():
    r = 0.001
    costs = CostModel(BUY, slippage=0.01, entry_rate=r, exit_rate=r)
    e_eff = 98.4 + 0.01 + r * 98.4  # 98.5084
    exit_sl = 96.52 * (1 - r) - 0.01  # 96.41348
    assert costs.risk(98.4, 96.52) == pytest.approx(e_eff - exit_sl)
    risk = e_eff - exit_sl
    assert costs.target_for_r(98.4, 96.52, 2.0) == pytest.approx(
        (e_eff + 0.01 + 2 * risk) / (1 - r)
    )
    # the exact 2R price gives exactly 2R net
    tp = costs.target_for_r(98.4, 96.52, 2.0)
    assert costs.reward(98.4, tp) == pytest.approx(2 * risk)


def test_risk_014_sell_fee_hand_values():
    r = 0.0005
    costs = CostModel(SELL, slippage=0.02, entry_rate=r, exit_rate=r)
    e_eff = 101.9 - 0.02 - r * 101.9
    risk = 103.98 * (1 + r) + 0.02 - e_eff
    assert costs.risk(101.9, 103.98) == pytest.approx(risk)
    tp = costs.target_for_r(101.9, 103.98, 2.0)
    assert tp == pytest.approx((e_eff - 0.02 - 2 * risk) / (1 + r))
    assert costs.reward(101.9, tp) == pytest.approx(2 * risk)


def test_risk_007_absent_fees_mark_the_model_incomplete():
    costs = CostModel(BUY, slippage=0.01, entry_rate=None, exit_rate=None)
    assert not costs.complete
    assert costs.without_fees().complete  # explicit "excluding fees" figures only
    with pytest.raises(ValueError):
        CostModel(BUY, slippage=0.01, entry_rate=0.001, exit_rate=None)
    with pytest.raises(ValueError):
        CostModel(BUY, slippage=-0.01, entry_rate=0.0, exit_rate=0.0)


def test_risk_003_spread_is_not_counted_twice():
    """BUY: spread is inside the Ask entry; the cost model adds only slippage (and fees)."""
    costs = CostModel(BUY, slippage=0.0, entry_rate=0.0, exit_rate=0.0)
    # Ask entry 98.4 = Bid 98.1 + spread 0.30; SL on the Bid side 96.52
    assert costs.risk(98.4, 96.52) == pytest.approx(98.4 - 96.52)


def test_target_for_r_needs_positive_risk():
    costs = CostModel(BUY, slippage=0.0, entry_rate=0.0, exit_rate=0.0)
    with pytest.raises(ValueError):
        costs.target_for_r(100.0, 100.0, 2.0)


# -- RISK-004 ratio ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reward", "risk", "ok"),
    [
        (4.2, 2.1, True),  # exactly 2.0 (float 4.2/2.1 noise does not fail it)
        (4.19, 2.1, False),  # below 2.0
        (6.18, 1.90, True),  # above
        (1.0, 0.0, False),  # no risk
    ],
)
def test_risk_004_net_rr_at_least_two(reward, risk, ok):
    assert meets_ratio(reward, risk, 2.0, 0.01) is ok


def test_gross_rr_hand_values():
    assert gross_rr(BUY, 98.4, 96.52, 104.6) == pytest.approx(6.2 / 1.88)
    assert gross_rr(SELL, 101.9, 103.98, 95.4) == pytest.approx(6.5 / 2.08)
    with pytest.raises(ValueError):
        gross_rr(BUY, 98.4, 99.0, 104.6)
