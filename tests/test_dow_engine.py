"""Dow Engine input checks, data status, config and boundaries (DOW-06, DOW-20, SWING-020,
ARCH-001...008, ENG-12, ENG-13, ENG-15).

Fail closed: anything that cannot be verified gives ``BLOCKED`` with trend
``UNDETERMINED`` and no structure - and is never reported as a reversal. ``PAUSED`` /
``WARMING_UP`` keep the computed structure but no direction is usable.
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

import pandas as pd
import pytest

from dow_fixtures import UPDATED, Case, rows_from_closes, up_case
from gold_forecast.config import load_strategy_config
from gold_forecast.strategy.dow import (
    DowConfigError,
    DowEngine,
    DowSettings,
    DowStatus,
    SameBarOrder,
    StructureEventKind,
    TrendState,
    analyze_dow,
    load_dow_settings,
)
from gold_forecast.strategy.swing import SwingSettings, SwingStatus, detect_swings
from swing_fixtures import GAP_POLICY, frame_from_rows, make_series, make_spec

DOW_DIR = Path(__file__).resolve().parents[1] / "src" / "gold_forecast" / "strategy" / "dow"


def run_with(case: Case, swing, series=None):  # noqa: ANN001, ANN201
    series = series or case.series()
    return analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)


# -- fail closed on unverifiable input ----------------------------------------------------


def test_dow_20_missing_manifest_blocks_with_undetermined() -> None:
    case = up_case()
    series = case.series()
    swing = detect_swings(
        series,
        manifest=None,
        settings=case.swing_settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode="HISTORICAL",
    )
    result = run_with(case, swing, series)
    assert result.is_blocked and result.status is DowStatus.BLOCKED
    assert result.reasons == ("swing_blocked", "swing:manifest_missing")
    assert result.trend_state is TrendState.UNDETERMINED  # data problem, not a reversal
    assert result.structure.events == () and result.structure.active_protection is None
    assert not result.direction_available and not result.live_alerts_allowed


def test_swing_series_must_cover_exactly_the_same_bars() -> None:
    case = up_case()
    full, short = case.series(), case.truncated(10).series()
    stale = run_with(case, case.truncated(10).swing(short), full)  # pivots not yet updated
    assert stale.reasons == ("swing_series_mismatch",)
    future = run_with(case, case.swing(full), short)  # pivots from a longer series
    assert future.reasons == ("swing_series_mismatch",)


def test_timeframes_are_never_mixed() -> None:
    h4 = up_case(timeframe="H4")
    h1 = up_case()
    result = run_with(h1, h4.swing(), h1.series())
    assert result.is_blocked and "swing_series_identity_mismatch" in result.reasons


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda p: dataclasses.replace(p, price=p.price + 0.5), "real High/Low"),
        (lambda p: dataclasses.replace(p, params_hash="other"), "swing params"),
        (lambda p: dataclasses.replace(p, sequence=p.sequence + 7), "sequence"),
    ],
)
def test_pivots_breaking_the_swing_contract_block(mutate, fragment) -> None:  # noqa: ANN001
    case = up_case()
    series = case.series()
    swing = case.swing(series)
    pivots = list(swing.structural.pivots)
    pivots[3] = mutate(pivots[3])
    bad = dataclasses.replace(
        swing, structural=dataclasses.replace(swing.structural, pivots=tuple(pivots))
    )
    result = run_with(case, bad, series)
    assert result.reasons == ("swing_contract_violation",)
    assert any(fragment in note for note in result.notes)


def test_two_consecutive_highs_block() -> None:
    case = Case(up_case().rows, [("L", 1, 2), ("H", 3, 4), ("H", 7, 8)])
    result = case.run()
    assert result.reasons == ("swing_contract_violation",)
    assert any("SWING-006" in n for n in result.notes)


def test_swing_settings_mismatch_blocks() -> None:
    case = up_case()
    series = case.series()
    result = analyze_dow(
        series,
        case.swing(series),
        settings=UPDATED,
        swing_settings=SwingSettings(warmup_bars=250),  # pivots were made with warm-up 1
    )
    assert result.reasons == ("swing_contract_violation",)


# -- data status ----------------------------------------------------------------------------


def test_swing_022_warming_up_keeps_structure_but_no_direction() -> None:
    result = up_case(warmup=100).run()
    assert result.status is DowStatus.WARMING_UP
    assert result.trend_state is TrendState.UP  # structure is computed and kept
    assert not result.direction_available


def test_swing_020_paused_is_not_a_reversal_and_not_usable() -> None:
    result = up_case(status=SwingStatus.PAUSED).run()
    assert result.status is DowStatus.PAUSED and result.trend_state is TrendState.UP
    assert not result.direction_available


def test_swing_017_live_alerts_need_atr_parity() -> None:
    case = up_case()
    series = case.series()
    ready = run_with(case, case.swing(series), series)
    assert ready.direction_available and not ready.live_alerts_allowed  # UNVERIFIED
    passed = dataclasses.replace(case.swing(series), atr_parity_status="PASSED")
    assert run_with(case, passed, series).live_alerts_allowed


def test_swing_011_missing_bar_is_not_filled() -> None:
    # Slot 13 of the time grid has no bar: the 15 real bars are processed as they are.
    gap = up_case(skip=(13,))
    plain = up_case()
    a, b = gap.run(), plain.run()
    assert a.bars_processed == b.bars_processed == 15
    assert [e.kind for e in a.events] == [e.kind for e in b.events]
    assert a.trend_state is TrendState.UP
    assert gap.times()[13] - gap.times()[12] == pd.Timedelta(hours=2)


def test_duplicate_or_unordered_bars_never_reach_the_engine() -> None:
    case = up_case()
    frame = frame_from_rows(case.times(), case.rows)
    duplicated = pd.concat([frame.iloc[:5], frame.iloc[4:]])
    with pytest.raises(ValueError):
        make_series(duplicated)
    with pytest.raises(ValueError):
        make_series(frame.iloc[::-1])


def test_same_bar_multiple_events_have_distinct_ordered_ids() -> None:
    case = Case(
        rows_from_closes(
            [100, 96, 100, 104, 101, 98, 103, 108, 96.5, 98],
            {3: 105.0, 7: 109.0},
            {1: 95.0, 5: 97.0},
        ),
        [("L", 1, 2), ("H", 3, 4), ("L", 5, 6), ("H", 7, 8)],
    )
    events = [e for e in case.run().events if e.bar_index == 8]
    assert [e.ordinal for e in events] == [0, 1, 2]
    assert len({e.event_id for e in events}) == 3
    assert events[-1].kind is StructureEventKind.PROTECTED_HL_VIOLATED


def test_blocked_run_keeps_the_previous_checkpoint() -> None:
    case = up_case()
    first = case.truncated(13).run()
    dow = DowEngine(settings=UPDATED, swing_settings=case.swing_settings, snapshot=first.snapshot)
    series = case.series()
    result = dow.update(series, case.truncated(13).swing(case.truncated(13).series()))
    assert result.is_blocked and dow.snapshot == first.snapshot


# -- configuration (ENG-14, ENG-15) ---------------------------------------------------------


def test_repository_config_loads() -> None:
    settings = load_dow_settings()
    assert settings.same_bar_order is SameBarOrder.UPDATED_PROTECTION
    assert settings.rule_version == "V1.1"


def test_eng_15_same_bar_order_has_no_default() -> None:
    section = dict(load_strategy_config()["dow"])
    del section["same_bar_order"]
    with pytest.raises(DowConfigError, match="required"):
        DowSettings.from_config({"dow": section})
    with pytest.raises(TypeError):
        DowSettings()  # type: ignore[call-arg]
    with pytest.raises(DowConfigError, match="same_bar_order"):
        DowSettings(same_bar_order="pivot_last")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("pivot_level", "MINOR"),  # SWING-013
        ("close_break", "wick"),  # DOW-02
        ("break_buffer_atr", 0.1),  # DOW-17 / DOW-06
        ("equal_classification", "none"),  # DOW-11
        ("reaction_reference", ["0.382", "1/2", "0.618"]),  # DOW-04 / DOW-19
        ("algorithm", "other"),
    ],
)
def test_dow_06_locked_values_are_verified_not_tuned(key, value) -> None:  # noqa: ANN001
    section = {**load_strategy_config()["dow"], key: value}
    with pytest.raises(DowConfigError, match="LOCKED|swing level"):
        DowSettings.from_config({"dow": section})


def test_config_hash_depends_on_the_proposed_order() -> None:
    a = DowSettings(same_bar_order=SameBarOrder.UPDATED_PROTECTION)
    b = DowSettings(same_bar_order=SameBarOrder.PRIOR_PROTECTION)
    assert a.params_hash != b.params_hash
    assert up_case().run().structure.config_hash == a.params_hash


# -- boundaries (ARCH-001...008, ENG-12, ENG-13) --------------------------------------------

FORBIDDEN_MODULE_PREFIXES = (
    "MetaTrader5",
    "gold_forecast.data.mt5_client",
    "gold_forecast.data.collect",
    "gold_forecast.market_data.adapters",
    "gold_forecast.market_data.service",
    "gold_forecast.strategy.trendline",
    "gold_forecast.strategy.levels",
    "gold_forecast.strategy.entry",
    "gold_forecast.strategy.risk",
    "gold_forecast.signals",
    "gold_forecast.notify",
    "gold_forecast.features",
    "gold_forecast.models",
    "telegram",
    "requests",
    "urllib",
    "http",
    "socket",
    "smtplib",
    "binance",
    "ccxt",
)
FORBIDDEN_NAMES = {"sendMessage", "send_message", "Order", "TradeSignal", "Bot", "leverage"}
WRITE_CALLS = {"to_parquet", "to_csv", "write_text", "write_bytes", "open", "save_candles"}


def dow_sources() -> dict[str, ast.Module]:
    files = sorted(DOW_DIR.glob("*.py"))
    assert files
    return {f.name: ast.parse(f.read_text(encoding="utf-8")) for f in files}


def test_dow_imports_no_mt5_network_or_later_layers() -> None:
    for name, tree in dow_sources().items():
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert not module.startswith(FORBIDDEN_MODULE_PREFIXES), f"{name}: {module}"


def test_dow_has_no_order_telegram_or_leverage_identifiers() -> None:
    for name, tree in dow_sources().items():
        for node in ast.walk(tree):
            ident = node.id if isinstance(node, ast.Name) else getattr(node, "attr", None)
            assert ident not in FORBIDDEN_NAMES, f"{name} uses {ident}"


def test_only_the_snapshot_module_writes_files() -> None:
    for name, tree in dow_sources().items():
        calls = {
            node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
        }
        if name != "snapshot.py":
            assert not calls & WRITE_CALLS, f"{name} writes: {calls & WRITE_CALLS}"


def test_running_the_engine_writes_nothing(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.chdir(tmp_path)
    up_case().run()
    assert list(tmp_path.iterdir()) == []


def test_dow_18_structure_uses_the_broker_candle_close() -> None:
    # The violation is decided by the closed bar's OHLC close (bid-based broker candle),
    # not by a quote: the logged trigger close is exactly the series' close of bar 15.
    case = up_case([98.99])
    series = case.series()
    result = run_with(case, case.swing(series), series)
    event = result.state_history()[-1]
    assert event.trigger_close == series.frame["close"].iloc[15] == 98.99
    assert event.trigger_bar_time == series.frame.index[15]
