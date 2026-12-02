"""Backtest Engine on the real engines (BT-001...BT-008, ENG-31, ENG-33, ENG-57, ARCH-007).

Uses the hand scenarios of ``risk_fixtures`` (scenario E BUY confluence touched after bar 51
and its SELL mirror) and the offline pipeline candles of ``test_entry_pipeline``
(ReplayMarketDataSource -> MarketDataService -> Swing -> Dow -> Trendline -> Entry -> Risk ->
Signal -> simulation). ``ZERO_FEES`` is a test switch; the repository has ``fees: null``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dow_fixtures import UPDATED
from entry_fixtures import entry_run, h4_case, up_run
from gold_forecast.backtest import (
    BacktestConfigError,
    BacktestSettings,
    ExitReason,
    TradeStatus,
    load_backtest_settings,
    run_backtest,
    run_backtest_pipeline,
)
from gold_forecast.strategy.entry import EntrySettings, replay_bar_touches
from gold_forecast.strategy.trendline import TrendlineSettings
from risk_fixtures import CONFIG, ZERO_FEES, buy_confluence, sell_confluence
from signal_fixtures import LEVERAGE, REPO_SIGNAL
from swing_fixtures import GAP_POLICY, provision
from test_dow_pipeline import service
from test_entry_pipeline import END, H1_FRAME, H4_FRAME, SPEC, pipeline

SETTINGS = BacktestSettings()
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def up():
    return up_run()


def backtest(run, touches=None, risk=ZERO_FEES):  # noqa: ANN001, ANN201
    return run_backtest(
        entry_run=run.res,
        dow_run=run.dow,
        h1_series=run.series,
        spec=run.spec,
        risk_settings=risk,
        signal_settings=REPO_SIGNAL,
        leverage_settings=LEVERAGE,
        settings=SETTINGS,
        touches=touches,
    )


def test_bt_001_valid_signal_becomes_a_simulated_trade(up):
    run, touch = buy_confluence(up)
    res = backtest(run, [touch])
    (trade,) = res.trades
    plan_fill = trade.entry_high  # BUY worst entry = entry_high (Ask band)
    assert trade.fill_price == plan_fill and trade.side.value == "BUY"
    assert trade.entry_bar_index == 52  # the quote lies inside bar 52
    # bar 53 opens above the TP (BT-003): exit at the TP, the gap gain is not taken
    assert (trade.status, trade.exit_reason, trade.exit_price) == (
        TradeStatus.CLOSED,
        ExitReason.TP_GAP,
        trade.tp_price,
    )
    assert trade.r_multiple == pytest.approx(trade.rr_planned)  # TP = planned net R:R
    assert trade.pnl_usdt == pytest.approx(trade.r_multiple * LEVERAGE.target_loss_usdt)
    assert trade.exit_at >= trade.touched_at
    assert res.decisions == {"BLOCKED": 1}  # live gates only: never deliverable (SIGNAL-004)
    assert res.metrics["ALL"].trades == 1


def test_bt_001_sell_fill_is_the_bid_band_low():
    run, touch = sell_confluence()
    (trade,) = backtest(run, [touch]).trades
    assert trade.fill_price == trade.entry_low and trade.side.value == "SELL"
    assert trade.sl_price > trade.entry_high and trade.tp_price < trade.entry_low


def test_risk_014_repository_fees_null_give_no_trade(up):
    run, touch = buy_confluence(up)
    res = backtest(run, [touch, *replay_bar_touches(up.res, up.series, up.spec).events], CONFIG)
    assert res.trades == () and not res.cost_model_complete
    assert res.risk_reasons["cost_model_incomplete"] == res.decisions["REJECTED"]
    assert any("RISK-014" in n for n in res.notes)


def test_signal_002_first_touch_consumes_the_zone(up):
    run, touch = buy_confluence(up)
    res = backtest(run, [touch, touch])
    assert len(res.trades) == 1
    assert res.decisions == {"BLOCKED": 1, "BLOCKED_REPEAT": 1}


def test_bt_005_trade_open_at_the_end_is_excluded():
    short = entry_run(up_run().case.truncated(53), h4_case())  # bars 0..52 only
    _, touch = buy_confluence(short)
    res = backtest(short, [touch])
    (trade,) = res.trades
    assert trade.status is TradeStatus.OPEN and trade.r_multiple is None
    assert res.open_trades == (trade,) and res.metrics["ALL"].trades == 0


def test_eng_31_trade_on_data_cut_after_the_exit_equals_full_history(up):
    short = entry_run(up.case.truncated(56), h4_case())
    a = backtest(short, [buy_confluence(short)[1]]).trades[0].to_dict()
    b = backtest(up, [buy_confluence(up)[1]]).trades[0].to_dict()
    a.pop("segment"), b.pop("segment")  # the 70/30 split depends on the data length
    assert a == b


def test_bt_006_segments_split_the_analysed_bars_70_30(up):
    res = backtest(up)
    assert res.bars_analysed == up.res.bars_processed
    assert res.in_sample_bars == int(0.7 * res.bars_analysed)
    assert res.oos_start_utc == up.series.frame.index[res.in_sample_bars]
    run, touch = buy_confluence(up)
    (trade,) = backtest(run, [touch]).trades
    assert trade.segment == ("IN_SAMPLE" if res.in_sample_bars > 52 else "OUT_OF_SAMPLE")


def test_determinism_same_inputs_same_report(up):
    run, touch = buy_confluence(up)
    touches = [touch, *replay_bar_touches(up.res, up.series, up.spec).events]
    a = backtest(run, touches).to_dict()
    b = backtest(entry_run(up.case, h4_case()), touches).to_dict()
    assert a == b and a["result_id"].startswith("bt_")
    json.dumps(a)  # JSON-safe


def test_unverified_inputs_block_the_backtest(up):
    other = entry_run(up.case.truncated(60), h4_case())
    res = run_backtest(
        entry_run=up.res,
        dow_run=up.dow,
        h1_series=other.series,
        spec=up.spec,
        risk_settings=ZERO_FEES,
        signal_settings=REPO_SIGNAL,
        leverage_settings=LEVERAGE,
        settings=SETTINGS,
    )
    assert res.blocked and res.problems and res.trades == () and res.metrics == {}


def test_pipeline_market_data_to_simulation_matches_the_layers():
    svc = service(END, {"H1": H1_FRAME, "H4": H4_FRAME})
    s1 = svc.get_historical_candles("H1", H1_FRAME.index[0], now=END)
    s4 = svc.get_historical_candles("H4", H4_FRAME.index[0], now=END)
    st1, m1 = provision(s1, warmup=50)
    st4, m4 = provision(s4, warmup=30)
    kwargs = {
        "spec": SPEC,
        "h1_manifest": m1,
        "h4_manifest": m4,
        "h1_swing_settings": st1,
        "h4_swing_settings": st4,
        "gap_policy": GAP_POLICY,
        "dow_settings": UPDATED,
        "trendline_settings": TrendlineSettings(),
        "entry_settings": EntrySettings(),
        "risk_settings": ZERO_FEES,
        "signal_settings": REPO_SIGNAL,
        "leverage_settings": LEVERAGE,
        "settings": SETTINGS,
    }
    res = run_backtest_pipeline(s1, s4, **kwargs)
    again = run_backtest_pipeline(s1, s4, **kwargs)
    assert not res.blocked and res.to_dict() == again.to_dict()
    series, d1, _, _, entries = pipeline(END)
    replay = replay_bar_touches(entries, series, SPEC).events
    assert res.touches_processed == len(replay) > 0
    by_layers = run_backtest(
        entry_run=entries,
        dow_run=d1,
        h1_series=series,
        spec=SPEC,
        risk_settings=ZERO_FEES,
        signal_settings=REPO_SIGNAL,
        leverage_settings=LEVERAGE,
        settings=SETTINGS,
    )
    assert by_layers.to_dict() == res.to_dict()
    assert sum(res.decisions.values()) == len(replay)
    for t in res.trades:  # every trade enters after its zone was created, exits after entry
        assert t.entry_bar_index is not None and t.entry_bar_index >= 50
        if t.exit_bar_index is not None:
            assert t.exit_bar_index >= t.entry_bar_index


def test_bt_settings_are_locked():
    assert load_backtest_settings() == SETTINGS
    for field, value in [
        ("fill_price", "mid_zone"),
        ("same_bar_sl_tp", "tp_first"),
        ("entry_bar_tp", "counted"),
        ("gap_exit", "level"),
        ("overlap", "one_at_a_time"),
        ("open_trades", "mark_to_market"),
        ("in_sample_fraction", 0.8),
        ("segment_by", "exit_bar"),
        ("pnl_units", ("r",)),
        ("acceptance", "profit_factor>1"),
    ]:
        with pytest.raises(BacktestConfigError):
            BacktestSettings(**{field: value})


def test_bt_config_requires_every_key():
    from gold_forecast.config import load_strategy_config

    section = dict(load_strategy_config()["backtest"])
    assert BacktestSettings.from_config({"backtest": section}) == SETTINGS
    with pytest.raises(BacktestConfigError):
        BacktestSettings.from_config({"backtest": {**section, "algorithm": "x"}})
    section.pop("gap_exit")
    with pytest.raises(BacktestConfigError):
        BacktestSettings.from_config({"backtest": section})


def test_eng_57_backtest_never_imports_mt5_telegram_or_order_code():
    text = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (ROOT / "src" / "gold_forecast" / "backtest").glob("*.py")
    )
    banned_names = ("MetaTrader5", "mt5_client", "order" + "_send", "gold_forecast.notify")
    for banned in banned_names:
        assert banned not in text
