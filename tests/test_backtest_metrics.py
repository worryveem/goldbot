"""Backtest metrics computed by hand (BT-007, BT-008)."""

from __future__ import annotations

import pytest

from gold_forecast.backtest import TradeOutcome, compute_metrics


def outcome(r: float, hour: int, reason: str = "TP", amb: bool = False) -> TradeOutcome:
    t = f"2026-01-05T{hour:02d}:00:00+00:00"
    return TradeOutcome(r, r * 2.0, (t, t, f"sig_{hour}"), reason, amb, 2.5)


def test_bt_007_metrics_by_hand():
    """R in exit order 2, -1, -1, 3, -1: equity 2, 1, 0, 3, 2 -> max drawdown 2."""
    data = [
        outcome(3.0, 4),
        outcome(-1.0, 2, "SL"),
        outcome(2.0, 1),
        outcome(-1.0, 5, "SL_GAP", True),
        outcome(-1.0, 3, "SL"),
    ]
    m = compute_metrics(data, usdt_per_r=5.0)
    assert (m.trades, m.wins, m.losses, m.breakeven) == (5, 2, 3, 0)
    assert m.win_rate == pytest.approx(0.4)
    assert m.net_r == pytest.approx(2.0) and m.net_usdt == pytest.approx(10.0)
    assert m.net_price == pytest.approx(4.0)
    assert m.profit_factor == pytest.approx(5.0 / 3.0)
    assert m.expectancy_r == pytest.approx(0.4) and m.expectancy_usdt == pytest.approx(2.0)
    assert m.max_drawdown_r == pytest.approx(2.0) and m.max_drawdown_usdt == pytest.approx(10.0)
    assert m.avg_win_r == pytest.approx(2.5) and m.avg_loss_r == pytest.approx(-1.0)
    assert m.realized_rr == pytest.approx(2.5)
    assert m.avg_planned_rr == pytest.approx(2.5)
    assert m.exits == {"TP": 2, "SL": 2, "SL_GAP": 1}
    assert m.intrabar_ambiguous == 1


def test_bt_007_input_order_does_not_change_the_drawdown():
    data = [outcome(2.0, 1), outcome(-1.0, 2), outcome(-1.0, 3), outcome(3.0, 4)]
    assert compute_metrics(data, usdt_per_r=1.0) == compute_metrics(data[::-1], usdt_per_r=1.0)


def test_bt_007_empty_and_one_sided_samples():
    empty = compute_metrics([], usdt_per_r=5.0)
    assert empty.trades == 0 and empty.win_rate is None and empty.expectancy_r is None
    assert empty.profit_factor is None and empty.net_r == 0.0
    wins = compute_metrics([outcome(2.0, 1), outcome(0.0, 2)], usdt_per_r=5.0)
    assert wins.profit_factor is None and wins.realized_rr is None  # no losing trade
    assert (wins.wins, wins.breakeven, wins.win_rate) == (1, 1, 0.5)
    assert wins.to_dict()["exits"] == {"TP": 2}
