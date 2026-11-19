"""Safety, configuration and traceability checks of the Entry Engine package.

- Signal-only (ARCH-001...008, ENG-56): no MT5 client, no Telegram, no exchange (Binance /
  ccxt), no network, no later layer (risk / signals / notify), no file writes inside
  ``strategy/entry``. MT5 order functions: repository-wide scan of ``test_trading_safety.py``.
- ENG-14 / ENG-15 / ENG-52: every config value restates a LOCKED rule and is checked on
  load; a different or missing value is refused.
- ENG-16: functions implementing a rule name it in their docstring.
"""

from __future__ import annotations

import ast
import copy
from pathlib import Path

import pytest

import gold_forecast.strategy.entry as entry
from gold_forecast.config import load_strategy_config
from gold_forecast.strategy.entry import EntryConfigError, EntrySettings, load_entry_settings

ENTRY_DIR = Path(entry.__file__).parent
FORBIDDEN_MODULES = (
    "MetaTrader5",
    "gold_forecast.data.mt5_client",
    "gold_forecast.market_data.adapters",
    "gold_forecast.market_data.service",
    "gold_forecast.strategy.risk",
    "gold_forecast.signals",
    "gold_forecast.notify",
    "gold_forecast.models",
    "gold_forecast.features",
    "telegram",
    "requests",
    "urllib",
    "http",
    "socket",
    "smtplib",
    "binance",
    "ccxt",
)
# MT5 order / position functions (ENG-50, ENG-53) are covered for the whole repository,
# this package included, by ``test_trading_safety.py`` (they must not even be named here).
FORBIDDEN_NAMES = {
    "sendMessage",
    "send_message",
    "TradeSignal",
    "leverage",
    "Bot",
}
WRITE_CALLS = {"to_parquet", "to_csv", "write_text", "write_bytes", "open", "save_candles"}


def sources() -> dict[str, ast.Module]:
    files = sorted(ENTRY_DIR.glob("*.py"))
    assert len(files) >= 8
    return {f.name: ast.parse(f.read_text(encoding="utf-8")) for f in files}


def test_arch_entry_imports_no_mt5_network_exchange_or_later_layers():
    for name, tree in sources().items():
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert not any(
                    module == bad or module.startswith(bad + ".") for bad in FORBIDDEN_MODULES
                ), f"{name} imports {module}"


def test_arch_entry_has_no_order_telegram_or_leverage_names():
    for name, tree in sources().items():
        for node in ast.walk(tree):
            ident = None
            if isinstance(node, ast.Name):
                ident = node.id
            elif isinstance(node, ast.Attribute):
                ident = node.attr
            elif isinstance(node, ast.FunctionDef | ast.ClassDef):
                ident = node.name
            assert ident not in FORBIDDEN_NAMES, f"{name} uses {ident}"


def test_eng_12_entry_writes_no_file():
    for name, tree in sources().items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                assert called not in WRITE_CALLS, f"{name} calls {called}"


@pytest.mark.parametrize(
    ("func", "rule"),
    [
        (entry.half_width, "ENTRY-003"),
        (entry.correction_levels, "ENTRY-001"),
        (entry.correction_subzones, "ENTRY-001"),
        (entry.retest_zone, "ENTRY-002"),
        (entry.trendline_zone, "TREND-011"),
        (entry.executable_band, "ENTRY-008"),
        (entry.intersection, "ENTRY-004"),
        (entry.ranges_meet, "ENTRY-010"),
        (entry.assess_eligibility, "ENTRY-006"),
        (entry.cancellation_reasons, "ENTRY-005"),
        (entry.latest_retest_pivot, "ENTRY-012"),
        (entry.candidate_id, "ENTRY-011"),
        (entry.build_alertable_zones, "ENTRY-004"),
        (entry.evaluate_touch, "ENTRY-010"),
        (entry.detect_touches, "ENTRY-007"),
        (entry.analyze_entries, "ENTRY-001"),
    ],
)
def test_eng_16_rule_ids_in_docstrings(func, rule):
    assert rule in (func.__doc__ or "")


# -- configuration (ENG-14, ENG-15, ENG-52) ------------------------------------------------------


def test_repository_config_loads_with_the_locked_values():
    settings = load_entry_settings()
    assert settings == EntrySettings()
    assert settings.expiry_h1_bars == 12 and settings.atr_mult == 0.10
    assert [str(f) for f in settings.correction_fractions] == ["1/3", "1/2", "2/3"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("timeframe", "H4"),
        ("direction_timeframe", "D1"),
        ("sources", ["CORRECTION_ZONE", "TRENDLINE_INTERACTION", "HL_LH_RETEST"]),
        ("sources", ["CORRECTION_ZONE"]),
        ("correction_fractions", ["0.382", "1/2", "0.618"]),
        ("half_width", {"atr_mult": 0.2, "spread_mult": 2, "tick_mult": 2}),
        ("atr_period", 20),
        ("spread_source", "live_quote"),
        ("expiry_h1_bars", 24),
        ("touch_rule", "reached_or_through"),
        ("recreation", "after_expiry"),
        ("retest_pivot", "protected_only"),
        ("structural_leg", "all_swings"),
        ("confluence", "union"),
        ("algorithm", "other"),
    ],
)
def test_eng_52_non_locked_config_values_are_refused(key, value):
    config = copy.deepcopy(load_strategy_config())
    config["entry"][key] = value
    with pytest.raises((EntryConfigError, ValueError)):
        EntrySettings.from_config(config)


def test_eng_15_missing_keys_and_float_fractions_are_refused():
    config = copy.deepcopy(load_strategy_config())
    del config["entry"]["expiry_h1_bars"]
    with pytest.raises(EntryConfigError, match="ENG-15"):
        EntrySettings.from_config(config)
    config = copy.deepcopy(load_strategy_config())
    config["entry"]["correction_fractions"] = [1 / 3, 0.5, 2 / 3]
    with pytest.raises(EntryConfigError):
        EntrySettings.from_config(config)
    with pytest.raises(EntryConfigError):
        EntrySettings.from_config({"swing": {}})


def test_params_hash_is_stable():
    a, b = EntrySettings(), load_entry_settings()
    assert a.params_hash == b.params_hash and len(a.params_hash) == 16
