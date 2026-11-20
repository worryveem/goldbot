"""Safety, configuration and traceability checks of the Signal Engine package.

- Signal-only (ARCH-001...008, ENG-56, TG-01, TG-06): no MT5 client, no Telegram, no exchange,
  no network inside ``signals/``; only ``store.py`` writes files (SIGNAL-005, ENG-12).
- Dependency direction (ENG-13): strategy layers never import ``signals``.
- ENG-14 / ENG-15 / ENG-52: LOCKED config values are checked on load; the quote age limit
  comes from ``market_data.yaml`` and is ``null`` in the repository (Q-074, fail closed).
- ENG-16: functions implementing a rule name it in their docstring.
"""

from __future__ import annotations

import ast
import copy
from pathlib import Path

import pytest

import gold_forecast.signals as signals
import gold_forecast.strategy as strategy_pkg
from gold_forecast.config import load_market_data_config, load_strategy_config
from gold_forecast.signals import SignalConfigError, SignalSettings, load_signal_settings

SIGNALS_DIR = Path(signals.__file__).parent
FORBIDDEN_MODULES = (
    "MetaTrader5",
    "gold_forecast.data.mt5_client",
    "gold_forecast.market_data.adapters",
    "gold_forecast.market_data.service",
    "gold_forecast.notify",
    "telegram",
    "requests",
    "urllib",
    "http",
    "socket",
    "smtplib",
    "binance",
    "ccxt",
)
FORBIDDEN_NAMES = {"sendMessage", "send_message", "Bot", "create_order", "new_order"}
WRITE_CALLS = {"to_parquet", "to_csv", "write_text", "write_bytes", "open", "mkstemp", "fdopen"}


def sources(directory: Path) -> dict[str, ast.Module]:
    return {
        f.name: ast.parse(f.read_text(encoding="utf-8")) for f in sorted(directory.glob("*.py"))
    }


def imported(tree: ast.Module) -> list[str]:
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.append(node.module)
    return out


def test_arch_signals_import_no_mt5_network_exchange_or_telegram():
    assert len(sources(SIGNALS_DIR)) >= 5
    for name, tree in sources(SIGNALS_DIR).items():
        for module in imported(tree):
            assert not any(
                module == bad or module.startswith(bad + ".") for bad in FORBIDDEN_MODULES
            ), f"{name} imports {module}"


def test_arch_signals_have_no_send_or_order_names():
    for name, tree in sources(SIGNALS_DIR).items():
        for node in ast.walk(tree):
            ident = None
            if isinstance(node, ast.Name):
                ident = node.id
            elif isinstance(node, ast.Attribute):
                ident = node.attr
            elif isinstance(node, ast.FunctionDef | ast.ClassDef):
                ident = node.name
            assert ident not in FORBIDDEN_NAMES, f"{name} uses {ident}"


def test_eng_12_only_the_store_writes_files():
    for name, tree in sources(SIGNALS_DIR).items():
        if name == "store.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                assert called not in WRITE_CALLS, f"{name} calls {called}"


def test_eng_13_strategy_layers_never_import_signals():
    root = Path(strategy_pkg.__file__).parent
    for layer in ("swing", "dow", "trendline", "entry", "risk"):
        for name, tree in sources(root / layer).items():
            assert not any(m.startswith("gold_forecast.signals") for m in imported(tree)), name


def test_eng_14_repository_config_loads_and_quote_limit_is_unresolved():
    settings = load_signal_settings()
    assert settings.quote_max_age_seconds is None and not settings.freshness_resolved  # Q-074
    assert (settings.timeframe.value, settings.direction_timeframe.value) == ("H1", "H4")


@pytest.mark.parametrize(
    ("key", "value", "rule"),
    [
        ("setup_identity", "leg", "SIGNAL-001"),
        ("first_touch", "retry_transient", "SIGNAL-002"),
        ("lifecycle", "updates", "SIGNAL-003"),
        ("late_signals", "if_still_valid", "SIGNAL-004"),
        ("live_observation", "any", "SIGNAL-004"),
        ("store", "sqlite", "SIGNAL-005"),
        ("leverage_entry", "midpoint", "SIGNAL-006"),
        ("timeframe", "H4", "TG-08"),
    ],
)
def test_eng_52_non_locked_values_are_refused(key, value, rule):
    config = copy.deepcopy(load_strategy_config())
    config["signal"][key] = value
    with pytest.raises(SignalConfigError, match=rule):
        SignalSettings.from_config(config, load_market_data_config())


def test_eng_15_missing_keys_are_refused():
    config = copy.deepcopy(load_strategy_config())
    del config["signal"]["late_signals"]
    with pytest.raises(SignalConfigError, match="ENG-15"):
        SignalSettings.from_config(config, load_market_data_config())
    market = copy.deepcopy(load_market_data_config())
    del market["quote"]["max_age_seconds"]
    with pytest.raises(SignalConfigError, match="ENG-15"):
        SignalSettings.from_config(load_strategy_config(), market)


@pytest.mark.parametrize("bad", [0, -5, float("nan"), "30", True])
def test_q_074_age_limit_must_be_a_positive_number_when_set(bad):
    with pytest.raises(SignalConfigError):
        SignalSettings(quote_max_age_seconds=bad)


@pytest.mark.parametrize(
    ("func", "rule"),
    [
        (signals.signal_id, "SIGNAL-001"),
        (signals.live_gate_reasons, "SIGNAL-004"),
        (signals.live_gate_reasons, "TREND-006"),
        (signals.decide, "SIGNAL-006"),
        (signals.decide, "TG-08"),
        (signals.SignalEngine.process, "SIGNAL-001"),
        (signals.SignalStore, "SIGNAL-005"),
    ],
)
def test_eng_16_rule_ids_in_docstrings(func, rule):
    assert rule in (func.__doc__ or "")
