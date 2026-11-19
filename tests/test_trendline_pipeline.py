"""Offline end-to-end pipeline around the Trendline Engine (Prompt #09 §11 F).

Historical candles -> ``ReplayMarketDataSource`` -> ``MarketDataService`` (validation) ->
Swing Engine -> Dow Engine -> Trendline Engine, for H1 and H4 separately (H4 is the broker's
own series, never aggregated from H1). Candles are the closed-form ``formula_rows`` series
(deterministic, not market-like). The invariants tie every line back to the candles, the
confirmed Structural pivots and the Dow state they rest on.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from gold_forecast.strategy.dow import DowEngine, TrendState
from gold_forecast.strategy.swing import InputMode, SwingEngine
from gold_forecast.strategy.trendline import (
    CandidateOutcome,
    Side,
    TrendlineDirection,
    TrendlineEngine,
    TrendlineStatus,
    analyze_trendlines,
    trend_filter,
)
from gold_forecast.strategy.trendline.geometry import breaks_middle_pivot
from swing_fixtures import GAP_POLICY, make_spec
from test_dow_pipeline import END, _settings, pipeline, service
from trendline_fixtures import SETTINGS

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "gold_forecast" / "strategy" / "trendline"


def _trendlines(tf: str, warmup: int):  # noqa: ANN202
    series, settings, manifest, swing, dow = pipeline(tf, warmup)
    return (
        series,
        settings,
        manifest,
        swing,
        dow,
        analyze_trendlines(series, swing, dow, settings=SETTINGS),
    )


@pytest.mark.parametrize(("tf", "warmup"), [("H1", 100), ("H4", 60)])
def test_end_to_end_lines_are_consistent_with_candles_pivots_and_dow(tf, warmup):
    series, _, _, _, dow, tl = _trendlines(tf, warmup)
    assert not tl.is_blocked and tl.bars_processed == len(series.frame)
    assert tl.lines, "the formula series must produce at least one line"
    closes = series.frame["close"].to_numpy()
    labeled = {s.swing_id: s for s in dow.labeled_swings}
    order = [s.swing_id for s in dow.labeled_swings]
    for line in tl.lines:
        a = line.anchors
        i = order.index(a.anchor_1_id)
        assert order[i : i + 3] == [a.anchor_1_id, a.pivot_mid_id, a.anchor_2_id]  # TREND-001
        assert labeled[a.anchor_2_id].label.value == (
            "HL" if line.direction is TrendlineDirection.BULL else "LH"
        )  # TREND-008
        assert closes[line.break_bar_index] == line.break_close
        assert breaks_middle_pivot(line.direction, line.break_close, a.break_level, tl.tick_size)
        assert not any(  # first close break after the anchor_2 pivot bar (TREND-007)
            breaks_middle_pivot(line.direction, closes[j], a.break_level, tl.tick_size)
            for j in range(a.anchor_2_bar_index + 1, line.break_bar_index)
        )
        assert line.available_at == max(a.anchors_confirmed_at, line.break_prerequisite_time)
        assert line.born_active == (line.dow_state_at_birth is line.direction.matching_trend)
        if line.status is TrendlineStatus.BROKEN:  # TREND-002: close strictly beyond
            assert closes[line.status_bar_index] == line.break_trigger_close
            beyond = line.break_trigger_close - line.break_line_value
            assert beyond < 0 if line.direction is TrendlineDirection.BULL else beyond > 0
    for cand in tl.candidates:
        if cand.outcome is CandidateOutcome.EXPIRED:
            nxt = order.index(cand.anchors.anchor_2_id) + 1
            assert labeled[order[nxt]].confirmation_bar_index == cand.closed_bar_index


@pytest.mark.parametrize(("tf", "warmup"), [("H1", 100), ("H4", 60)])
def test_active_line_only_while_dow_matches_and_one_per_direction(tf, warmup):
    series, _, _, _, dow, tl = _trendlines(tf, warmup)
    for i in range(len(series.frame)):
        t = series.frame.index[i] + series.timeframe.duration
        state = tl.state_at(t)
        assert state.dow_trend is dow.structure_at(t).trend_state  # read, not recomputed
        for direction in TrendlineDirection:
            line = state.active(direction)
            if line is not None:
                assert state.dow_trend is direction.matching_trend  # TREND-004 / 009
        for side in Side:
            if trend_filter(state, side, tl.tick_size).passed if tf == "H1" else False:
                assert state.dow_trend is side.trend


@pytest.mark.parametrize(("tf", "warmup"), [("H1", 100), ("H4", 60)])
def test_replay_source_bar_by_bar_equals_batch(tf, warmup):
    series, settings, manifest, _, _, batch = _trendlines(tf, warmup)
    frame = series.frame
    swing = SwingEngine(
        manifest=manifest,
        settings=settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
    )
    dow = DowEngine(settings=_settings(), swing_settings=settings)
    tl_engine = TrendlineEngine(settings=SETTINGS)
    svc = service(END)
    for i in range(len(frame) - 120, len(frame)):
        now = frame.index[i] + series.timeframe.duration
        svc.source.set_now(now)
        visible = svc.get_historical_candles(tf, frame.index[0], now=now)
        assert visible.frame.index[-1] == frame.index[i]  # only bars closed at now
        sw = swing.update(visible)
        result = tl_engine.update(visible, sw, dow.update(visible, sw))
        assert result.state == batch.state_at(now)
    assert (result.lines, result.events, result.snapshot) == (
        batch.lines,
        batch.events,
        batch.snapshot,
    )


def test_forming_bar_is_never_seen():
    series, _, _, _, _, batch = _trendlines("H1", 100)
    frame = series.frame
    last_closed = frame.index[-10]
    mid_bar = last_closed + series.timeframe.duration + series.timeframe.duration / 2
    svc = service(mid_bar)
    visible = svc.get_historical_candles("H1", frame.index[0], now=mid_bar)
    # now is half-way through bar -9: it is still forming and must not be visible
    assert visible.frame.index[-1] == frame.index[-10]
    assert frame.index[-9] not in visible.frame.index
    sw = pipeline("H1", 100)  # reuse settings/manifest of the same anchor
    swing = SwingEngine(
        manifest=sw[2],
        settings=sw[1],
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
    ).update(visible)
    dow = DowEngine(settings=_settings(), swing_settings=sw[1]).update(visible, swing)
    seen = TrendlineEngine(settings=SETTINGS).update(visible, swing, dow)
    assert seen.state == batch.state_at(frame.index[-10] + series.timeframe.duration)
    with pytest.raises(ValueError, match="look-ahead"):
        seen.state_at(mid_bar + series.timeframe.duration)  # beyond what was observed


def test_trendline_never_changes_dow():
    series, settings, _, swing, dow, tl = _trendlines("H1", 100)
    before = (dow.events, dow.labeled_swings, dow.protected_swings, dow.snapshot)
    analyze_trendlines(series, swing, dow, settings=SETTINGS)
    assert (dow.events, dow.labeled_swings, dow.protected_swings, dow.snapshot) == before
    assert dow.trend_state in TrendState


def test_package_imports_no_mt5_or_network_client():
    # Trading function names are covered by the repository-wide scan of test_trading_safety
    # (ENG-50, ENG-53); here: the package imports neither MT5 nor any network/Telegram client.
    forbidden_modules = {"MetaTrader5", "telegram", "requests", "httpx"}
    for path in PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not {a.name.split(".")[0] for a in node.names} & forbidden_modules, path
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] not in forbidden_modules, path


def test_package_only_depends_on_lower_layers():
    """ENG-13: trendline imports market_data / swing / dow, never entry / risk / signals."""
    for path in PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("gold_forecast"):
                module = node.module
                assert not any(
                    part in module
                    for part in ("entry", "risk", "signals", "notify", "dashboard", "models.")
                ), (path, module)
