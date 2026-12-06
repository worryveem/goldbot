"""Tests of the Trendline V1 M1 execution replay (scripts/22_trendline_v1_m1_replay.py).

Synthetic bars only exercise the replay rules; they are not used for any reported result.
"""

from __future__ import annotations

import importlib.util
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from gold_forecast.config import PROJECT_ROOT

_PATH = PROJECT_ROOT / "scripts" / "22_trendline_v1_m1_replay.py"
_spec = importlib.util.spec_from_file_location("tlv1_m1_replay", _PATH)
rp = importlib.util.module_from_spec(_spec)
sys.modules["tlv1_m1_replay"] = rp
_spec.loader.exec_module(rp)
lab = rp.lab

T0 = pd.Timestamp("2026-01-05 00:00", tz="UTC")
TICK = 0.1


def line(a_body: float, c_body: float, a_bar: int = 0, c_bar: int = 10, side: int = 1):
    a = lab.Swing(-side, a_bar, a_body, a_body, a_bar + 1)
    b = lab.Swing(side, (a_bar + c_bar) // 2, a_body + 5, a_body + 5, c_bar)
    c = lab.Swing(-side, c_bar, c_body, c_body, c_bar + 1)
    return lab.Line(side, a, b, c, c_bar + 2)


def m30(n: int = 40, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range(T0, periods=n, freq="30min")
    rows = [(price, price + 1.0, price - 1.0, price + 0.2)] * n
    return pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close"])


def minutes(start: pd.Timestamp, rows) -> rp.M1:
    idx = pd.date_range(start, periods=len(rows), freq="1min")
    df = pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close"], dtype=float)
    return rp.M1.of(df)


def engine_with_line(f: pd.DataFrame, m1: rp.M1, ln, k: int, h: float = 0.5, trend: int = 1):
    e = rp.M1Engine(f, TICK, lab.Params(), m1)
    e.trend = trend
    ln.armed = (k - 1, h, 2.0)
    e.lines = {ln.side: ln}
    return e


# -- frozen spec ------------------------------------------------------------------------------
def test_trendline_v1_spec_is_unchanged():
    v1 = lab.TRENDLINE_V1
    assert v1["timeframe"] == "30min"
    assert v1["params"] == lab.Params(width=1)
    assert v1["rules"] == lab.Rules(
        stop="atr", stop_atr=2.5, htf=("H1",), vol_ratio_min=1.0, tag="trendline_v1"
    )
    rp.check_rules(v1["rules"])
    with pytest.raises(ValueError):
        rp.check_rules(lab.Rules(stop="swing"))
    with pytest.raises(ValueError):
        rp.check_rules(lab.Rules(stop="atr", max_hold=10))


# -- trendline interpolation ------------------------------------------------------------------
def test_minute_refs_interpolate_on_the_m30_bar_index():
    ln = line(100.0, 110.0)  # +1 per M30 bar
    k, bar_open = 20, T0.value
    mins = np.array([bar_open, bar_open + 15 * rp.MINUTE_NS])
    buy = rp.minute_refs(ln, k, bar_open, mins, 1)
    assert buy[0] == pytest.approx(120.0)  # minute start of the bar = x 20
    assert buy[1] == pytest.approx(120.5)  # 15 minutes later = x 20.5
    sell = rp.minute_refs(ln, k, bar_open, mins, -1)
    assert sell[0] == pytest.approx(120.0 + 1 / 30)  # the higher end of the minute


# -- M1 touch detection -----------------------------------------------------------------------
def test_m1_touch_takes_the_first_minute_and_consumes_the_arming():
    f = m30()
    k = 20
    ln = line(90.0, 90.0)  # flat at 90, band top 90.5
    rows = [(100, 100.5, 99.5, 100)] * 30
    rows[10] = (100, 100, 90.4, 95)  # first touch
    rows[20] = (95, 95, 89.0, 92)  # second touch, same bar
    m1 = minutes(f.index[k], rows)
    e = engine_with_line(f, m1, ln, k)
    e._touches(k)
    assert len(e.touches) == 1
    assert e.touch_minute == [10]
    t = e.touches[0]
    assert (t.k, t.side, t.ref, t.h) == (k, 1, pytest.approx(90.0), 0.5)
    assert ln.armed is None and ln.last_touch == k
    e._touches(k)
    assert len(e.touches) == 1  # one touch per arming


def test_no_touch_without_arming_against_the_dow_or_on_a_weakened_line():
    f = m30()
    k = 20
    rows = [(100, 100, 80.0, 90)] * 30
    m1 = minutes(f.index[k], rows)
    ln = line(90.0, 90.0)
    e = engine_with_line(f, m1, ln, k)
    ln.armed = None
    e._touches(k)
    assert e.touches == []
    e = engine_with_line(f, m1, line(90.0, 90.0), k, trend=0)
    e._touches(k)
    assert e.touches == []
    ln = line(90.0, 90.0)
    e = engine_with_line(f, m1, ln, k)
    ln.status = "WEAKENED"
    e._touches(k)
    assert e.touches == []


def test_minutes_outside_the_touch_bar_are_ignored():
    f = m30()
    k = 20
    before = [(100, 100, 80.0, 90)] * 30  # bar k - 1 touches, before the state of k exists
    inside = [(100, 100.5, 99.5, 100)] * 30
    idx = pd.date_range(f.index[k - 1], periods=60, freq="1min")
    df = pd.DataFrame(before + inside, index=idx, columns=["open", "high", "low", "close"])
    e = engine_with_line(f, rp.M1.of(df), line(90.0, 90.0), k)
    e._touches(k)
    assert e.touches == []


def test_rearming_only_after_the_touch_bar():
    f = m30(40, price=100.0)  # bodies 100-100.2, far above the line at 90
    k = 20
    rows = [(100, 100, 90.2, 95)] + [(100, 100.5, 99.5, 100)] * 29
    e = engine_with_line(f, minutes(f.index[k], rows), line(90.0, 90.0), k)
    e._touches(k)
    ln = e.lines[1]
    e._arm(k)
    assert ln.armed is None  # not on the touch bar itself (TL2-019)
    e._arm(k + 1)
    assert ln.armed is not None and ln.armed[0] == k + 1


# -- filters read closed data only ------------------------------------------------------------
def fake_touch(k: int, side: int = 1):
    return SimpleNamespace(
        k=k, side=side, ref=100.0, h=0.5, atr=2.0, line=line(90.0, 90.0), approach=1
    )


def test_filters_use_the_previous_bar_atr_and_the_h1_closed_at_the_bar_open():
    f = m30()
    rules = lab.TRENDLINE_V1["rules"]
    k = 21  # opens at 10:30
    atr = np.full(len(f), 2.0)
    med = np.full(len(f), 1.0)
    atr[k] = 0.1  # ATR of the forming bar: must not be read
    h1 = pd.Series([1, -1], index=[f.index[k] - pd.Timedelta(minutes=30), f.index[k] + rp.BAR])
    (plan,) = rp.plans_for([fake_touch(k)], f, TICK, rules, {"H1": h1}, med, atr)
    assert plan is not None  # H1 closed at 10:00 (UP) is used; the 11:00 close (DOWN) is not
    atr[k - 1] = 0.5  # below the 30-day median at the closed bar: filtered
    (plan,) = rp.plans_for([fake_touch(k)], f, TICK, rules, {"H1": h1}, med, atr)
    assert plan is None


def test_plan_costs_and_net_rr():
    rules = lab.TRENDLINE_V1["rules"]
    p = rp.make_plan(fake_touch(5), rules, TICK, {"H1": 1}, 2.0, 1.0)
    entry = 100.5
    cost = 2 * lab.FEE * entry + 2 * lab.SLIP_TICKS * TICK
    dist = 2.5 * 2.0
    assert (p.entry, p.sl) == (pytest.approx(entry), pytest.approx(entry - dist))
    assert p.cost == pytest.approx(cost)
    assert p.tp == pytest.approx(entry + 4 * (dist + cost) + cost)
    # a win at TP is +4R and a stop is -1R after costs
    assert ((p.tp - p.entry) - p.cost) / p.unit == pytest.approx(4.0)
    assert (-(p.entry - p.sl) - p.cost) / p.unit == pytest.approx(-1.0)
    assert rp.make_plan(fake_touch(5), rules, TICK, {"H1": -1}, 2.0, 1.0) is None


# -- M1 exits ---------------------------------------------------------------------------------
def exit_for(rows, side=1, entry=100.0, sl=95.0, tp=120.0):
    m1 = minutes(T0, rows)
    unit, cost = (entry - sl) * side, 0.0
    return rp.exit_on_m1(m1, 0, side, entry, sl, tp, unit, cost, 4.0)


def test_stop_and_target_in_the_same_minute_counts_the_stop():
    ex = exit_for([(100, 101, 99, 100), (100, 121, 94, 100)])
    assert (ex.index, ex.r, ex.kind) == (1, -1.0, "sl")


def test_no_target_on_the_entry_minute_but_a_stop_counts():
    ex = exit_for([(100, 125, 99, 100), (100, 101, 94, 95)])
    assert (ex.index, ex.kind) == (1, "sl")
    assert exit_for([(100, 101, 94, 95)]).kind == "sl"


def test_gaps_beyond_stop_and_target():
    ex = exit_for([(100, 101, 99, 100), (93, 94, 92, 93)])
    assert ex.kind == "sl_gap" and ex.r == pytest.approx(-7 / 5)
    ex = exit_for([(100, 101, 99, 100), (122, 123, 121, 122)])
    assert ex.kind == "tp_gap" and ex.r == 4.0
    ex = exit_for([(100, 101, 99, 100), (79, 80, 78, 79)], side=-1, sl=105.0, tp=80.0)
    assert ex.kind == "tp_gap" and ex.r == 4.0


def test_sell_mirror_and_open_trade_at_the_end():
    ex = exit_for([(100, 101, 99, 100), (100, 101, 79, 80)], side=-1, sl=105.0, tp=80.0)
    assert ex.kind == "tp" and ex.r == 4.0
    assert exit_for([(100, 101, 99, 100), (100, 110, 96, 105)]) is None


def test_locate_m30_touch_finds_the_first_minute_reaching_the_band():
    f = m30()
    k = 20
    rows = [(102, 102.5, 101.5, 102)] * 30  # above the band [99.5, 100.5]
    rows[7] = (102, 102, 100.4, 101)  # wick into the band top 100.5
    m1 = minutes(f.index[k], rows)
    t = fake_touch(k)
    assert rp.locate_m30_touch(t, f.index[k].value, m1) == 7
