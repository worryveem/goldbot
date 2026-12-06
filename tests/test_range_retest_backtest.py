"""Tests of the RANGE_RETEST research backtest (scripts/20_range_retest_backtest.py).

Synthetic bars only exercise the rules (range, breakout, realtime retest, M1 exits); they are
not used for any reported result.
"""

from __future__ import annotations

import importlib.util
import sys

import numpy as np
import pandas as pd
import pytest

from gold_forecast.config import PROJECT_ROOT

_PATH = PROJECT_ROOT / "scripts" / "20_range_retest_backtest.py"
_spec = importlib.util.spec_from_file_location("range_retest_script", _PATH)
rr = importlib.util.module_from_spec(_spec)
sys.modules["range_retest_script"] = rr
_spec.loader.exec_module(rr)

T0 = pd.Timestamp("2026-01-05 00:00", tz="UTC")
NO_COSTS = rr.Costs(0.0, 0.0, 0.0, 0.1)


def m15_frame(rows: list[tuple[float, float, float, float]], drop: int | None = None):
    idx = pd.date_range(T0, periods=len(rows), freq="15min")
    f = pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close"], dtype=float)
    return f.drop(f.index[drop]) if drop is not None else f


def range_rows(n: int = 16) -> list[tuple[float, float, float, float]]:
    """Bodies 100-101 (alternating), wicks 97-103: Upper 101, Lower 100, wick SL 97 / 103."""
    return [(100.0, 103.0, 97.0, 101.0) if k % 2 else (101.0, 103.0, 97.0, 100.0) for k in range(n)]


def m1_frame(start: pd.Timestamp, rows: list[tuple[float, float, float, float]]):
    idx = pd.date_range(start, periods=len(rows), freq="1min")
    return pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close"], dtype=float)


def arrays(m1: pd.DataFrame):
    return rr.m1_arrays(m1)


# -- range and breakout -----------------------------------------------------------------------
def test_buy_breakout_uses_bodies_not_wicks_and_freezes_the_range():
    f = m15_frame([*range_rows(), (101.0, 102.0, 100.5, 101.5)])
    (bo,) = rr.detect_breakouts(f)
    assert bo.side == 1
    assert (bo.upper, bo.lower, bo.sl) == (101.0, 100.0, 97.0)  # bodies, SL = lowest wick
    assert bo.bar == 16  # the breakout bar is not one of the 16 range bars
    assert bo.range_start == T0
    assert bo.confirmed_at == T0 + 17 * rr.M15  # decided at the breakout close
    assert bo.setup_id.startswith("RANGE_RETEST_BUY_")


def test_sell_breakout_mirror():
    f = m15_frame([*range_rows(), (100.0, 100.5, 99.0, 99.5)])
    (bo,) = rr.detect_breakouts(f)
    assert bo.side == -1
    assert (bo.upper, bo.lower, bo.sl) == (101.0, 100.0, 103.0)


@pytest.mark.parametrize("close", [101.0, 100.0, 100.5])
def test_close_on_or_inside_the_boundary_is_no_breakout(close):
    f = m15_frame([*range_rows(), (100.5, 102.0, 99.0, close)])
    assert rr.detect_breakouts(f) == []


def test_wick_beyond_the_boundary_is_no_breakout():
    f = m15_frame([*range_rows(), (100.5, 110.0, 90.0, 100.6)])
    assert rr.detect_breakouts(f) == []


def test_range_wider_than_two_atr_is_rejected():
    rows = [
        (100.0, 101.1, 99.9, 101.0) if k % 2 else (101.0, 101.1, 99.9, 100.0) for k in range(16)
    ]
    rows[8] = (100.0, 106.0, 100.0, 106.0)  # one body makes the range 6 wide, ATR ~2
    f = m15_frame([*rows, (106.0, 107.5, 105.5, 107.0)])
    assert rr.detect_breakouts(f) == []
    assert len(rr.detect_breakouts(f, max_height_atr=10.0)) == 1


def test_missing_m15_bar_breaks_the_sixteen_consecutive_bars():
    f = m15_frame([*range_rows(), (101.0, 102.0, 100.5, 101.5)], drop=5)
    assert rr.detect_breakouts(f) == []


def test_atr_needs_fourteen_true_ranges_before_a_range_is_accepted():
    f = m15_frame([*range_rows(), (101.0, 102.0, 100.5, 101.5)])
    assert len(rr.detect_breakouts(f)) == 1
    short = m15_frame([*range_rows(12), (101.0, 102.0, 100.5, 101.5)])
    assert rr.detect_breakouts(short, bars=12) == []  # ATR14 at bar 11 is not defined yet


def test_a_range_containing_an_earlier_breakout_bar_is_not_used():
    rows = [*range_rows(), (101.0, 102.0, 100.5, 101.5), (101.5, 102.5, 101.0, 102.0)]
    f = m15_frame(rows)
    assert [b.bar for b in rr.detect_breakouts(f)] == [16]
    stacked = rr.detect_breakouts(f, exclude_breakout_bars=False)
    assert [b.bar for b in stacked] == [16, 17]
    assert stacked[1].upper == 101.5  # body of the first breakout bar


def test_no_look_ahead_and_no_repaint_on_every_prefix():
    rng = np.random.default_rng(7)
    c = 100 + np.cumsum(rng.normal(0, 0.3, 1500))
    o = np.r_[100.0, c[:-1]]
    h = np.maximum(o, c) + rng.uniform(0, 0.4, len(c))
    lo = np.minimum(o, c) - rng.uniform(0, 0.4, len(c))
    f = m15_frame(list(zip(o, h, lo, c, strict=True)))
    for exclude in (True, False):
        full = rr.detect_breakouts(f, exclude_breakout_bars=exclude)
        assert full, "fixture must produce breakouts"
        for cut in (200, 517, 900, 1499):
            part = rr.detect_breakouts(f.iloc[:cut], exclude_breakout_bars=exclude)
            assert part == [b for b in full if b.bar < cut]
    ids = [b.setup_id for b in rr.detect_breakouts(f)]
    assert len(ids) == len(set(ids))
    assert {b.side for b in full} == {1, -1}


# -- realtime retest (M1) ---------------------------------------------------------------------
def buy_breakout():
    f = m15_frame([*range_rows(), (101.0, 102.0, 100.5, 101.5)])
    return rr.detect_breakouts(f)[0]


def sell_breakout():
    f = m15_frame([*range_rows(), (100.0, 100.5, 99.0, 99.5)])
    return rr.detect_breakouts(f)[0]


def test_buy_retest_fires_when_the_price_touches_the_boundary_exactly():
    bo = buy_breakout()
    m1 = m1_frame(bo.confirmed_at, [(101.6, 101.8, 101.2, 101.4), (101.4, 101.5, 101.0, 101.3)])
    sig = rr.find_retest(bo, *arrays(m1))
    assert sig is not None
    assert (sig.m1_index, sig.entry) == (1, 101.0)
    assert sig.time == bo.confirmed_at + pd.Timedelta(minutes=1)


@pytest.mark.parametrize("unit", ["ns", "us", "ms"])
def test_retest_time_does_not_depend_on_the_index_unit(unit):
    bo = buy_breakout()
    m1 = m1_frame(bo.confirmed_at, [(101.6, 101.8, 101.2, 101.4), (101.4, 101.5, 101.0, 101.3)])
    m1.index = m1.index.as_unit(unit)
    sig = rr.find_retest(bo, *arrays(m1))
    assert sig.time == bo.confirmed_at + pd.Timedelta(minutes=1)


def test_no_retest_when_the_price_stays_above_the_boundary():
    bo = buy_breakout()
    m1 = m1_frame(bo.confirmed_at, [(101.6, 101.8, 101.1, 101.4)] * 30)
    assert rr.find_retest(bo, *arrays(m1)) is None


def test_touch_inside_the_breakout_bar_is_ignored():
    bo = buy_breakout()
    start = bo.confirmed_at - pd.Timedelta(minutes=3)  # last 3 minutes of the breakout bar
    rows = [(101.2, 101.3, 100.8, 101.2)] * 3 + [
        (101.5, 101.6, 101.2, 101.5),
        (101.4, 101.4, 100.9, 101.0),
    ]
    m1 = m1_frame(start, rows)
    sig = rr.find_retest(bo, *arrays(m1))
    assert sig.m1_index == 4  # not the touches before the breakout close


def test_gap_through_the_boundary_enters_at_the_open():
    bo = buy_breakout()
    m1 = m1_frame(bo.confirmed_at, [(101.6, 101.8, 101.2, 101.4), (100.7, 100.9, 100.2, 100.5)])
    assert rr.find_retest(bo, *arrays(m1)).entry == 100.7


def test_sell_retest_fires_at_the_lower_boundary():
    bo = sell_breakout()
    m1 = m1_frame(bo.confirmed_at, [(99.4, 99.9, 99.3, 99.8), (99.8, 100.0, 99.7, 99.9)])
    sig = rr.find_retest(bo, *arrays(m1))
    assert (sig.m1_index, sig.entry) == (1, 100.0)


def test_expiry_stops_the_watch_when_given():
    bo = buy_breakout()
    m1 = m1_frame(
        bo.confirmed_at, [(101.6, 101.8, 101.2, 101.4)] * 10 + [(101.2, 101.2, 100.9, 101.0)]
    )
    assert rr.find_retest(bo, *arrays(m1)) is not None
    assert rr.find_retest(bo, *arrays(m1), expiry=bo.confirmed_at + pd.Timedelta(minutes=5)) is None


# -- exits (M1) -------------------------------------------------------------------------------
def trade_for(bo, rows, costs=NO_COSTS):
    m1 = m1_frame(bo.confirmed_at, rows)
    sig = rr.find_retest(bo, *arrays(m1))
    return rr.simulate_exit(sig, *arrays(m1), costs)


def test_buy_tp_at_two_r_and_never_on_the_trigger_bar():
    bo = buy_breakout()  # entry 101, SL 97, risk 4, TP 109
    rows = [
        (101.5, 110.0, 101.0, 101.2),
        (101.2, 108.0, 101.1, 107.0),
        (107.0, 109.0, 106.0, 108.0),
    ]
    tr = trade_for(bo, rows)
    assert tr.tp == 109.0
    assert tr.exit_time == bo.confirmed_at + pd.Timedelta(minutes=2)
    assert tr.gross_r == pytest.approx(2.0)


def test_sl_and_tp_in_the_same_m1_bar_counts_the_stop():
    bo = buy_breakout()
    rows = [(101.5, 101.6, 101.0, 101.2), (101.2, 109.5, 96.5, 101.0)]
    tr = trade_for(bo, rows)
    assert tr.exit_price == 97.0
    assert tr.gross_r == pytest.approx(-1.0)


def test_trigger_bar_reaching_the_stop_is_a_loss():
    bo = buy_breakout()
    tr = trade_for(bo, [(101.5, 101.6, 96.0, 96.5)])
    assert tr.gross_r == pytest.approx(-1.0)


def test_bar_opening_beyond_the_stop_exits_at_its_open():
    bo = buy_breakout()
    rows = [(101.5, 101.6, 101.0, 101.2), (95.0, 95.5, 94.0, 95.0)]
    tr = trade_for(bo, rows)
    assert tr.exit_price == 95.0
    assert tr.gross_r == pytest.approx(-1.5)


def test_bar_opening_beyond_tp_exits_at_tp():
    bo = buy_breakout()
    rows = [(101.5, 101.6, 101.0, 101.2), (111.0, 112.0, 96.0, 111.0)]
    tr = trade_for(bo, rows)
    assert tr.exit_price == 109.0


def test_sell_win_mirror():
    bo = sell_breakout()  # entry 100, SL 103, TP 94
    rows = [(99.4, 100.0, 99.3, 99.8), (99.8, 99.9, 93.5, 94.0)]
    tr = trade_for(bo, rows)
    assert (tr.sl, tr.tp, tr.exit_price) == (103.0, 94.0, 94.0)
    assert tr.gross_r == pytest.approx(2.0)


def test_open_trade_at_the_end_is_excluded():
    bo = buy_breakout()
    assert trade_for(bo, [(101.5, 101.6, 101.0, 101.2), (101.2, 105.0, 100.0, 104.0)]) is None


def test_costs_follow_the_config_model():
    bo = buy_breakout()
    costs = rr.Costs(0.0005, 0.0005, 1, 0.1)
    rows = [(101.5, 101.6, 101.0, 101.2), (101.2, 109.0, 101.1, 108.0)]
    tr = trade_for(bo, rows, costs)
    cost = 0.0005 * 101.0 + 0.0005 * 109.0 + 2 * 0.1
    assert tr.cost_r == pytest.approx(cost / 4.0)
    assert tr.net_r == pytest.approx(2.0 - cost / 4.0)


# -- one signal per breakout ------------------------------------------------------------------
def test_one_signal_per_breakout_even_with_repeated_touches():
    f = m15_frame([*range_rows(), (101.0, 102.0, 100.5, 101.5)])
    bo = rr.detect_breakouts(f)[0]
    touch = (101.2, 101.4, 100.9, 101.1)
    away = (101.3, 101.8, 101.2, 101.6)
    m1 = m1_frame(bo.confirmed_at, [away, touch, away, touch, away, (101.6, 110.0, 101.5, 109.5)])
    m1 = pd.concat([m1_frame(T0, [(100.5, 101.0, 100.0, 100.5)] * (17 * 15)), m1])
    bos, sigs, trades = rr.run_variant(
        f, m1, NO_COSTS, exclude_breakout_bars=True, expiry_bars=None
    )
    assert len(bos) == 1 and len(sigs) == 1 and len(trades) == 1
    assert sigs[0].m1_index == 17 * 15 + 1
