"""Trendline geometry, touch / break primitives and settings (TREND-002/003/007/010/011, ENG-14)."""

from __future__ import annotations

import dataclasses

import pytest

from dow_fixtures import up_case
from gold_forecast.config import load_strategy_config
from gold_forecast.strategy.trendline import (
    LineSide,
    TrendlineConfigError,
    TrendlineDirection,
    TrendlineSettings,
    assess_touch,
    breaks_middle_pivot,
    closes_beyond_line,
    line_value,
    load_trendline_settings,
    position,
    side_of,
)
from trendline_fixtures import run

BULL, BEAR = TrendlineDirection.BULL, TrendlineDirection.BEAR


def _v2(mirrored: bool = False):  # noqa: ANN202
    c = up_case().mirrored() if mirrored else up_case()
    d = BEAR if mirrored else BULL
    return [x for x in run(c).tl.lines if x.direction is d][1]


def test_trend_003_line_value_is_linear_in_bar_index():
    assert line_value(97.0, 5, 99.0, 9, 5) == 97.0
    assert line_value(97.0, 5, 99.0, 9, 9) == 99.0
    assert line_value(97.0, 5, 99.0, 9, 13) == 101.0
    assert line_value(97.0, 5, 99.0, 9, 7) == 98.0
    with pytest.raises(ValueError):
        line_value(97.0, 9, 99.0, 9, 10)


def test_trend_003_value_at_refuses_bars_before_anchor_1():
    line = _v2()
    assert line.value_at(5) == 97.0
    with pytest.raises(ValueError):
        line.value_at(4)


def test_side_of_uses_normalized_tick_precision():
    # 100.2 - 100.0 = 0.20000000000000284 in floats: snapped to 20 ticks
    assert side_of(100.2, 100.2, 0.01) is LineSide.ON
    assert side_of(0.1 + 0.2, 0.3, 0.01) is LineSide.ON
    assert side_of(100.01, 100.0, 0.01) is LineSide.ABOVE
    assert side_of(99.99, 100.0, 0.01) is LineSide.BELOW
    with pytest.raises(ValueError):
        side_of(1.0, 1.0, 0.0)


@pytest.mark.parametrize(
    ("direction", "close", "expected"),
    [
        (BULL, 109.01, True),
        (BULL, 109.0, False),  # equality is no break (TREND-007)
        (BULL, 108.99, False),
        (BEAR, 90.99, True),
        (BEAR, 91.0, False),
        (BEAR, 91.01, False),
    ],
)
def test_trend_007_break_prerequisite_is_strict_close(direction, close, expected):
    middle = 109.0 if direction is BULL else 91.0
    assert breaks_middle_pivot(direction, close, middle, 0.01) is expected


@pytest.mark.parametrize(
    ("direction", "close", "expected"),
    [
        (BULL, 101.49, True),
        (BULL, 101.5, False),
        (BULL, 101.51, False),
        (BEAR, 98.51, True),
        (BEAR, 98.5, False),
        (BEAR, 98.49, False),
    ],
)
def test_trend_010_line_break_is_strict_close_without_buffer(direction, close, expected):
    value = 101.5 if direction is BULL else 98.5
    assert closes_beyond_line(direction, close, value, 0.01) is expected


@pytest.mark.parametrize("mirrored", [False, True])
def test_position_reports_value_side_and_distance(mirrored):
    line = _v2(mirrored)
    pos = position(line, 12, 90.0 if mirrored else 106.0, 0.01)
    assert pos.line_value == (99.5 if mirrored else 100.5)
    assert pos.distance == (-9.5 if mirrored else 5.5)
    assert pos.on_correct_side and pos.side is (LineSide.BELOW if mirrored else LineSide.ABOVE)


def test_trend_011_touch_needs_band_and_correct_closed_side():
    line = _v2()  # line(12) = 100.5
    h = 0.4
    t = assess_touch(
        line, 12, probe_price=100.8, last_close=106.0, band_half_width=h, tick_size=0.01
    )
    assert t.band_low == pytest.approx(100.1) and t.band_high == pytest.approx(100.9)
    assert t.in_band and t.reached_band and t.touched
    # wick through the whole band is still a touch (it entered the band on the way)
    t2 = assess_touch(line, 12, 99.0, 106.0, h, 0.01)
    assert t2.reached_band and not t2.in_band and t2.touched
    # far above the band: no touch (TREND-005 does not require one - ENT-02/03)
    assert not assess_touch(line, 12, 101.5, 106.0, h, 0.01).touched
    # last closed bar not on the correct side -> no touch (TREND-002)
    t3 = assess_touch(line, 12, 100.6, 100.5, h, 0.01)
    assert t3.reached_band and not t3.last_close_on_correct_side and not t3.touched


def test_trend_011_touch_mirror_for_bear_lines():
    line = _v2(mirrored=True)  # line(12) = 99.5
    t = assess_touch(line, 12, 99.2, 94.0, 0.4, 0.01)
    assert t.touched and t.band_low == pytest.approx(99.1)
    assert not assess_touch(line, 12, 98.0, 94.0, 0.4, 0.01).touched


@pytest.mark.parametrize("band", [0.0, -1.0, float("nan"), float("inf")])
def test_trend_011_band_has_no_default_and_must_be_positive(band):
    with pytest.raises(ValueError, match="TREND-011"):
        assess_touch(_v2(), 12, 100.5, 106.0, band, 0.01)


def test_tl_04_touch_is_not_a_break():
    line = _v2()
    touch = assess_touch(line, 12, 100.0, 106.0, 0.6, 0.01)
    assert touch.touched
    assert not closes_beyond_line(BULL, 106.0, line.value_at(12), 0.01)


# -- settings (ENG-14, ENG-15, ENG-52) -------------------------------------------------------


def test_settings_load_from_repository_config():
    settings = load_trendline_settings()
    assert settings == TrendlineSettings()
    assert settings.params_hash == TrendlineSettings().params_hash


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("anchor_level", "MINOR"),
        ("anchor_relation", "price_strict"),
        ("break_prerequisite", "wick"),
        ("axis", "wall_clock"),
        ("line_break", "one_tick_buffer"),
        ("dow_gating", "activate_later"),
        ("touch_band", 0.5),
        ("max_active_per_direction", 2),
    ],
)
def test_settings_refuse_non_locked_values(key, value):
    config = load_strategy_config()
    config["trendline"][key] = value
    with pytest.raises(TrendlineConfigError):
        TrendlineSettings.from_config(config)


def test_settings_refuse_missing_keys_and_section():
    config = load_strategy_config()
    del config["trendline"]["touch_band"]
    with pytest.raises(TrendlineConfigError, match="missing"):
        TrendlineSettings.from_config(config)
    with pytest.raises(TrendlineConfigError):
        TrendlineSettings.from_config({"trendline": {}})


def test_settings_hash_changes_with_identity():
    base = TrendlineSettings()
    assert base.identity()["dow_gating"] == "matching_at_birth"
    with pytest.raises(TrendlineConfigError):
        dataclasses.replace(base, rule_version="V2")
