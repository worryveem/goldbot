"""Equal High/Low tolerance (SWING-009, SWING-019) and LOCKED swing configuration (ENG-14)."""

from __future__ import annotations

import copy

import pandas as pd
import pytest

from gold_forecast.config import load_strategy_config
from gold_forecast.market_data.models import Timeframe
from gold_forecast.strategy.swing import (
    PivotKind,
    PivotRelation,
    SwingConfigError,
    SwingLevel,
    SwingPivot,
    SwingSettings,
    compare_pivots,
    equal_tolerance,
    load_swing_settings,
)

SETTINGS = SwingSettings()
T0 = pd.Timestamp("2026-01-12 01:00", tz="UTC")


def pivot(price: float, atr: float, sequence: int, kind: PivotKind = PivotKind.HIGH) -> SwingPivot:
    t = T0 + pd.Timedelta(hours=10 * sequence)
    return SwingPivot(
        swing_id=f"swg_test_{sequence}",
        symbol="XAUUSD",
        timeframe=Timeframe.H1,
        level=SwingLevel.STRUCTURAL,
        kind=kind,
        price=price,
        pivot_time=t,
        pivot_bar_index=10 * sequence,
        confirmed_time=t + pd.Timedelta(hours=3),
        confirmation_bar_time=t + pd.Timedelta(hours=2),
        confirmation_bar_index=10 * sequence + 2,
        confirmation_close=price,
        threshold=price,
        atr_at_pivot=atr,
        k=3.0,
        sequence=sequence,
        bootstrap=False,
        in_warmup=False,
        crosses_long_unclassified_gap=False,
        algorithm_id="zigzag_atr/v1.1",
        params_hash="test",
        atr_source="test",
        atr_parity_status="UNVERIFIED",
    )


@pytest.mark.parametrize(
    ("tick", "atr", "expected"),
    [
        (0.01, 2.0, 0.04),  # 0.02 * ATR dominates
        (0.01, 0.5, 0.02),  # 2 ticks dominate
        (0.25, 2.0, 0.5),  # coarse tick (not 0.01): 2 * 0.25
        (0.05, 10.0, 0.2),
    ],
)
def test_swing_009_epsilon_is_max_of_two_ticks_and_two_percent_atr(tick, atr, expected) -> None:  # noqa: ANN001
    assert equal_tolerance(atr, tick, SETTINGS) == pytest.approx(expected, abs=1e-12)


def test_swing_019_epsilon_uses_atr_of_the_newer_pivot() -> None:
    older = pivot(100.0, atr=100.0, sequence=0)  # 0.02 * 100 = 2.0 would call 101 equal
    newer = pivot(101.0, atr=2.0, sequence=2)
    cmp = compare_pivots(older, newer, 0.01, SETTINGS)
    assert cmp.epsilon == pytest.approx(0.04) and cmp.relation is PivotRelation.ABOVE


@pytest.mark.parametrize(
    ("newer_price", "relation"),
    [
        (100.5, PivotRelation.EQUAL),  # exactly epsilon above -> within epsilon
        (100.75, PivotRelation.ABOVE),
        (99.5, PivotRelation.EQUAL),
        (99.25, PivotRelation.BELOW),
        (100.0, PivotRelation.EQUAL),
    ],
)
def test_swing_009_equal_boundary_with_quarter_tick(newer_price: float, relation) -> None:  # noqa: ANN001
    older = pivot(100.0, atr=2.0, sequence=0)
    newer = pivot(newer_price, atr=2.0, sequence=2)
    cmp = compare_pivots(older, newer, 0.25, SETTINGS)  # epsilon = max(0.5, 0.04) = 0.5
    assert cmp.relation is relation
    assert newer.price == newer_price and older.price == 100.0  # prices never rounded/merged


def test_swing_019_equal_lows_classification_and_no_hh_ll_labels() -> None:
    older = pivot(100.0, atr=3.0, sequence=1, kind=PivotKind.LOW)
    newer = pivot(100.05, atr=3.0, sequence=3, kind=PivotKind.LOW)  # eps = 0.06
    cmp = compare_pivots(older, newer, 0.01, SETTINGS)
    assert cmp.relation is PivotRelation.EQUAL
    assert {r.value for r in PivotRelation} == {"ABOVE", "BELOW", "EQUAL"}  # no HH/LL here


def test_compare_pivots_rejects_mixed_kinds_or_wrong_order() -> None:
    with pytest.raises(ValueError):
        compare_pivots(pivot(1, 1, 0), pivot(1, 1, 1, kind=PivotKind.LOW), 0.01, SETTINGS)
    with pytest.raises(ValueError):
        compare_pivots(pivot(1, 1, 2), pivot(1, 1, 0), 0.01, SETTINGS)
    with pytest.raises(ValueError):
        equal_tolerance(1.0, 0.0, SETTINGS)


# -- configuration (ENG-14, ENG-15) -----------------------------------------------------


def test_strategy_yaml_loads_locked_swing_values() -> None:
    settings = load_swing_settings()
    assert (settings.minor_k, settings.structural_k) == (1.5, 3.0)  # SWING-003
    assert (settings.atr_period, settings.atr_method) == (14, "sma_true_range")  # SWING-016
    assert settings.warmup_bars == 250  # SWING-015 default
    assert (settings.equal_tick_mult, settings.equal_atr_mult) == (2.0, 0.02)
    assert len(settings.params_hash) == 16


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("levels", "minor"), 2.0),
        (("levels", "structural"), 2.5),
        (("atr", "period"), 20),
        (("atr", "method"), "wilder"),
        (("equal_tolerance", "atr_mult"), 0.05),
        (("equal_tolerance", "atr_at"), "older_pivot"),
        (("bootstrap",), "assume_high"),
        (("warmup_position",), "before_anchor"),
        (("algorithm",), "fractal"),
    ],
)
def test_locked_values_cannot_be_changed_in_config(path: tuple, value) -> None:  # noqa: ANN001
    config = copy.deepcopy(load_strategy_config())
    node = config["swing"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(SwingConfigError, match="LOCKED|must be"):
        SwingSettings.from_config(config)


def test_warmup_is_configurable_but_must_be_positive_and_present() -> None:
    config = copy.deepcopy(load_strategy_config())
    config["swing"]["warmup_bars"] = 100
    assert SwingSettings.from_config(config).warmup_bars == 100
    config["swing"]["warmup_bars"] = 0
    with pytest.raises(SwingConfigError):
        SwingSettings.from_config(config)
    del config["swing"]["warmup_bars"]
    with pytest.raises(SwingConfigError, match="required"):
        SwingSettings.from_config(config)
    with pytest.raises(SwingConfigError, match="Missing 'swing'"):
        SwingSettings.from_config({"rule_version": "V1.1", "swing": {}})


def test_params_hash_depends_on_warmup() -> None:
    assert SwingSettings(warmup_bars=250).params_hash != SwingSettings(warmup_bars=100).params_hash
    assert SwingSettings().params_hash == SwingSettings().params_hash
