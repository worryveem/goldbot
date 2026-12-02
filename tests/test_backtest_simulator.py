"""Exit simulation on hand-written bars (BT-001, BT-002, BT-003, BT-005; DEC-BT-001).

Bid OHLC with a bar spread; BUY exits on the Bid, SELL on the Ask = Bid + spread (RISK-010,
RISK-017). Every expected value is computed by hand in the test.
"""

from __future__ import annotations

import pandas as pd
import pytest

from gold_forecast.backtest import BarArrays, ExitReason, TradeSetup, TradeStatus, simulate_exit
from gold_forecast.strategy.trendline.filters import Side

T0 = pd.Timestamp("2026-01-05 00:00", tz="UTC")


def bars(rows: list[tuple[float, float, float]], spread: float = 0.0) -> BarArrays:
    """``rows`` = (open, high, low) per H1 bar."""
    n = len(rows)
    return BarArrays(
        open_times=pd.date_range(T0, periods=n, freq="1h"),
        opens=pd.Series([r[0] for r in rows]).to_numpy(dtype="float64"),
        highs=pd.Series([r[1] for r in rows]).to_numpy(dtype="float64"),
        lows=pd.Series([r[2] for r in rows]).to_numpy(dtype="float64"),
        spreads=pd.Series([spread] * n).to_numpy(dtype="float64"),
    )


BUY = TradeSetup(Side.BUY, 100.0, 98.0, 104.0, 0.0, 0.0, 0.0, 0.01, 2.0)
SELL = TradeSetup(Side.SELL, 100.0, 102.0, 96.0, 0.0, 0.0, 0.0, 0.01, 2.0)
QUIET = (100.5, 101.0, 99.5)


def run(setup, rows, spread=0.0, entry=0):  # noqa: ANN001, ANN201
    return simulate_exit(setup, bars(rows, spread), entry_bar=entry, first_later_bar=entry + 1)


def test_bt_002_sl_on_the_entry_bar_counts_and_is_ambiguous():
    res = run(BUY, [(100.5, 101.0, 97.9), QUIET])
    assert (res.status, res.reason, res.bar_index, res.exit_price) == (
        TradeStatus.CLOSED,
        ExitReason.SL,
        0,
        98.0,
    )
    assert res.intrabar_ambiguous


def test_bt_002_tp_on_the_entry_bar_is_never_counted():
    res = run(BUY, [(100.5, 104.5, 99.0), QUIET, (101.0, 104.0, 100.8)])
    assert (res.reason, res.bar_index, res.exit_price) == (ExitReason.TP, 2, 104.0)
    assert res.intrabar_ambiguous  # the ignored entry-bar TP is flagged


def test_bt_002_both_levels_on_a_later_bar_count_as_sl():
    res = run(BUY, [QUIET, (100.0, 104.5, 97.5)])
    assert (res.reason, res.bar_index, res.exit_price, res.intrabar_ambiguous) == (
        ExitReason.SL,
        1,
        98.0,
        True,
    )


def test_bt_002_levels_are_inclusive_at_tick_precision():
    res = run(BUY, [QUIET, (100.0, 104.0, 99.0)])
    assert (res.reason, res.exit_price, res.intrabar_ambiguous) == (ExitReason.TP, 104.0, False)
    res = run(BUY, [QUIET, (100.0, 101.0, 98.0)])
    assert res.reason is ExitReason.SL


def test_bt_003_open_beyond_sl_exits_at_the_open():
    res = run(BUY, [QUIET, (97.0, 97.5, 96.0)])
    assert (res.reason, res.bar_index, res.exit_price) == (ExitReason.SL_GAP, 1, 97.0)
    assert BUY.net_per_unit(97.0) / BUY.risk_net == pytest.approx(-1.5)


def test_bt_003_open_beyond_tp_exits_at_the_tp_without_gap_gain():
    res = run(BUY, [QUIET, (105.0, 106.0, 104.5)])
    assert (res.reason, res.exit_price) == (ExitReason.TP_GAP, 104.0)


def test_bt_002_bt_003_sell_exits_on_the_ask():
    spread = 0.3
    assert run(SELL, [QUIET, (100.0, 101.7, 99.0)], spread).reason is ExitReason.SL  # 102.0 Ask
    assert run(SELL, [QUIET, (100.0, 101.69, 99.0)], spread).status is TradeStatus.OPEN
    res = run(SELL, [QUIET, (99.0, 99.5, 95.7)], spread)  # Ask low 96.0 = TP
    assert (res.reason, res.exit_price) == (ExitReason.TP, 96.0)
    res = run(SELL, [QUIET, (101.8, 102.5, 101.5)], spread)  # Ask open 102.1 >= SL
    assert (res.reason, res.exit_price) == (ExitReason.SL_GAP, pytest.approx(102.1))
    res = run(SELL, [QUIET, (95.0, 95.5, 94.0)], spread)  # Ask open 95.3 <= TP
    assert (res.reason, res.exit_price) == (ExitReason.TP_GAP, 96.0)


def test_bt_005_no_exit_before_the_end_stays_open():
    res = run(BUY, [QUIET, QUIET, QUIET])
    assert (res.status, res.reason, res.bar_index, res.exit_price) == (
        TradeStatus.OPEN,
        None,
        None,
        None,
    )


def test_bt_001_net_result_uses_the_plan_cost_model():
    """Fill 100, slippage 0.02, fee 0.1 % per side: entry 100.12, SL value 97.882, TP 103.876."""
    base = TradeSetup(Side.BUY, 100.0, 98.0, 104.0, 0.02, 0.001, 0.001, 0.01, 1.0)
    risk = base.cost_model.risk(100.0, 98.0)
    assert risk == pytest.approx(100.12 - 97.882)
    setup = TradeSetup(Side.BUY, 100.0, 98.0, 104.0, 0.02, 0.001, 0.001, 0.01, risk)
    assert setup.net_per_unit(98.0) / risk == pytest.approx(-1.0)
    assert setup.net_per_unit(104.0) == pytest.approx(103.876 - 100.12)
    assert setup.gross_per_unit(104.0) == pytest.approx(4.0)


def test_touch_outside_every_bar_skips_the_entry_bar_rule():
    res = simulate_exit(BUY, bars([(100.5, 104.2, 99.0)]), entry_bar=None, first_later_bar=0)
    assert (res.reason, res.intrabar_ambiguous) == (ExitReason.TP, False)


def test_no_look_ahead_bars_before_the_entry_never_matter():
    rows = [QUIET, QUIET, (100.0, 104.5, 99.0)]
    a = run(BUY, rows, entry=1)
    b = run(BUY, [(50.0, 200.0, 1.0), *rows[1:]], entry=1)
    assert a == b and a.reason is ExitReason.TP


def test_setup_refuses_inverted_levels():
    with pytest.raises(ValueError):
        TradeSetup(Side.BUY, 100.0, 101.0, 104.0, 0.0, 0.0, 0.0, 0.01, 1.0)
    with pytest.raises(ValueError):
        TradeSetup(Side.SELL, 100.0, 102.0, 101.0, 0.0, 0.0, 0.0, 0.01, 1.0)
    with pytest.raises(ValueError):
        TradeSetup(Side.BUY, 100.0, 98.0, 104.0, 0.0, 0.0, 0.0, 0.01, float("nan"))
