"""Regressions of the Backtest review (Prompt #20; DEC-BT-001, ENG-31, BT-004).

R1 ``_max_concurrent`` let a trade that opens and closes at the same instant (SL on the
entry bar, TP gap at the next open) cancel itself and hide an overlap; R2 touches out of
time order were processed silently (a later touch could consume a zone first); R3 a signal
whose plan had no net R:R produced ``NaN`` in the report. Plus parity checks: duplicate
touches, net R of an exit at the SL with fees and slippage, inclusive gap rules for SELL.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pandas as pd
import pytest

from entry_fixtures import up_run
from gold_forecast.backtest import (
    BacktestSettings,
    ExitReason,
    TradeSetup,
    TradeStatus,
    run_backtest,
)
from gold_forecast.backtest.engine import _max_concurrent, _simulate
from gold_forecast.strategy.risk.engine import RiskEngine
from gold_forecast.strategy.risk.pricing import CostModel
from gold_forecast.strategy.trendline.filters import Side
from risk_fixtures import ZERO_FEES, buy_confluence
from signal_fixtures import LEVERAGE, REPO_SIGNAL
from test_backtest_simulator import bars, run

T = pd.Timestamp("2026-01-05 10:00", tz="UTC")
H = pd.Timedelta(hours=1)


@pytest.fixture(scope="module")
def up():
    return up_run()


def backtest(run_, touches):  # noqa: ANN001, ANN201
    return run_backtest(
        entry_run=run_.res,
        dow_run=run_.dow,
        h1_series=run_.series,
        spec=run_.spec,
        risk_settings=ZERO_FEES,
        signal_settings=REPO_SIGNAL,
        leverage_settings=LEVERAGE,
        settings=BacktestSettings(),
        touches=touches,
    )


def trade(start: pd.Timestamp, end: pd.Timestamp | None) -> SimpleNamespace:
    return SimpleNamespace(touched_at=start, exit_at=end)


def test_r1_same_instant_trade_counts_while_another_is_open():
    trades = [trade(T, T + 4 * H), trade(T + H, T + H)]  # B opens and closes at T+1h
    assert _max_concurrent(trades) == 2  # was 1: B cancelled itself


def test_r1_back_to_back_trades_do_not_overlap():
    assert _max_concurrent([trade(T, T + H), trade(T + H, T + 3 * H)]) == 1
    assert _max_concurrent([trade(T, T), trade(T, T)]) == 2
    assert _max_concurrent([trade(T, None), trade(T + H, T + 2 * H)]) == 2
    assert _max_concurrent([]) == 0


def test_r2_touches_out_of_time_order_are_refused(up):
    run_, touch = buy_confluence(up)
    earlier = dataclasses.replace(
        touch,
        observed_at=touch.observed_at - pd.Timedelta(seconds=1),
        window_start=touch.window_start - pd.Timedelta(seconds=1),
        window_end=touch.window_end - pd.Timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="chronological"):
        backtest(run_, [touch, earlier])
    assert len(backtest(run_, [earlier, touch]).trades) == 1  # same zone: first touch only


def test_r3_signal_plan_without_net_rr_is_refused(up):
    run_, touch = buy_confluence(up)
    risk = RiskEngine(
        entry_run=run_.res, dow_run=run_.dow, h1_series=run_.series, spec=run_.spec,
        settings=ZERO_FEES,
    )  # fmt: skip
    plan = risk.assess(touch)
    assert plan.rr_net is not None
    fake = SimpleNamespace(**{f.name: getattr(plan, f.name) for f in dataclasses.fields(plan)})
    fake.rr_net = None
    signal = SimpleNamespace(signal_id="s", setup_identity="z", leverage=None)
    bars_ = bars([(1.0, 1.0, 1.0)])
    with pytest.raises(ValueError, match="net R:R"):
        _simulate(signal, fake, touch, bars_, 0, 5.0)  # type: ignore[arg-type]


def test_report_refuses_nan(up):
    run_, touch = buy_confluence(up)
    res = backtest(run_, [touch])
    bad = dataclasses.replace(res, usdt_per_r=float("nan"))
    with pytest.raises(ValueError):
        bad.to_dict()


def test_duplicate_touch_is_one_trade_and_one_suppressed_or_repeat(up):
    run_, touch = buy_confluence(up)
    res = backtest(run_, [touch, touch, touch])
    assert len(res.trades) == 1 and res.max_concurrent_trades == 1
    assert sum(res.decisions.values()) == 3 and res.decisions["BLOCKED"] == 1


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_sl_exit_is_exactly_minus_one_net_r_with_fees_and_slippage(side):
    fill, sl, tp = (100.0, 98.0, 106.0) if side is Side.BUY else (100.0, 102.0, 94.0)
    cost = CostModel(side, 0.03, 0.0004, 0.0006)
    risk = cost.risk(fill, sl)
    setup = TradeSetup(side, fill, sl, tp, 0.03, 0.0004, 0.0006, 0.01, risk)
    assert setup.net_per_unit(sl) / setup.risk_net == pytest.approx(-1.0, abs=1e-12)
    assert setup.net_per_unit(tp) == pytest.approx(cost.reward(fill, tp), abs=1e-12)


def test_sell_gap_open_exactly_at_the_sl_ask_exits_at_that_open():
    sell = TradeSetup(Side.SELL, 100.0, 102.0, 96.0, 0.0, 0.0, 0.0, 0.01, 2.0)
    # bar 1 Bid open 101.80 + spread 0.20 = Ask 102.00 = SL (inclusive, BT-003)
    res = run(sell, [(100.5, 100.6, 100.4), (101.8, 101.9, 101.7)], spread=0.2)
    assert (res.status, res.reason, res.bar_index) == (TradeStatus.CLOSED, ExitReason.SL_GAP, 1)
    assert res.exit_price == pytest.approx(102.0)
