"""Safety, configuration and traceability checks of the Risk Engine package.

- Signal-only (ARCH-001...008, ENG-56, LEV-001): no MT5 client, no Telegram, no exchange
  (Binance / ccxt), no network, no later layer (signals / notify), no file writes inside
  ``strategy/risk``. MT5 order functions: repository-wide scan of ``test_trading_safety.py``.
- Dependency direction (ENG-13): earlier layers never import the risk package.
- ENG-14 / ENG-15 / ENG-52: LOCKED config values are checked on load; a different or
  missing value is refused; only slippage and fees are configurable (RISK-007, RISK-014).
- ENG-16: functions implementing a rule name it in their docstring.
"""

from __future__ import annotations

import ast
import copy
from pathlib import Path

import pytest

import gold_forecast.strategy as strategy_pkg
import gold_forecast.strategy.risk as risk
from gold_forecast.config import load_strategy_config
from gold_forecast.strategy.risk import FeeModel, RiskConfigError, RiskSettings, load_risk_settings

RISK_DIR = Path(risk.__file__).parent
FORBIDDEN_MODULES = (
    "MetaTrader5",
    "gold_forecast.data.mt5_client",
    "gold_forecast.market_data.adapters",
    "gold_forecast.market_data.service",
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
FORBIDDEN_NAMES = {"sendMessage", "send_message", "TradeSignal", "Bot", "create_order", "new_order"}
WRITE_CALLS = {"to_parquet", "to_csv", "write_text", "write_bytes", "open", "save_candles"}


def sources(directory: Path = RISK_DIR) -> dict[str, ast.Module]:
    files = sorted(directory.glob("*.py"))
    return {f.name: ast.parse(f.read_text(encoding="utf-8")) for f in files}


def imported_modules(tree: ast.Module) -> list[str]:
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.append(node.module)
    return out


def test_arch_risk_imports_no_mt5_network_exchange_or_later_layers():
    assert len(sources()) >= 8
    for name, tree in sources().items():
        for module in imported_modules(tree):
            assert not any(
                module == bad or module.startswith(bad + ".") for bad in FORBIDDEN_MODULES
            ), f"{name} imports {module}"


def test_arch_risk_has_no_order_or_telegram_names():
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


def test_eng_12_risk_writes_no_file():
    for name, tree in sources().items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                assert called not in WRITE_CALLS, f"{name} calls {called}"


def test_eng_13_earlier_layers_never_import_risk():
    root = Path(strategy_pkg.__file__).parent
    for layer in ("swing", "dow", "trendline", "entry"):
        for name, tree in sources(root / layer).items():
            for module in imported_modules(tree):
                assert not module.startswith("gold_forecast.strategy.risk"), f"{layer}/{name}"
    market = Path(strategy_pkg.__file__).parents[1] / "market_data"
    for tree in sources(market).values():
        assert not any(m.startswith("gold_forecast.strategy") for m in imported_modules(tree))


# -- configuration -------------------------------------------------------------------------------


def test_eng_14_repository_config_loads_with_locked_values_and_q108_fee():
    settings = load_risk_settings()
    # Q-108: Binance USDⓈ-M taker fee 0.05 % per side, configured (not in the logic)
    assert settings.fees == FeeModel(0.0005, 0.0005) and settings.cost_model_complete
    assert settings.slippage_ticks_per_side == 1  # RISK-007 default
    assert settings.max_sl_atr == 4.0 and settings.max_spread_atr == 0.15  # RISK-008
    assert settings.sr_lookback_h1_bars == 300  # RISK-009
    assert settings.sl_buffer == {"atr_mult": 0.25, "spread_mult": 1, "tick_mult": 2}
    assert settings.tp_extension == {"max_r": 4.0, "min_net_r": 2.5, "offset_atr_mult": 0.10}


@pytest.mark.parametrize(
    ("key", "value", "rule"),
    [
        ("max_sl_atr", 5.0, "RISK-008"),
        ("max_spread_atr", 0.2, "RISK-008"),
        ("min_net_rr", 1.5, "RISK-004"),
        ("sr_lookback_h1_bars", 200, "RISK-009"),
        ("sl_buffer", {"atr_mult": 0.2, "spread_mult": 1, "tick_mult": 2}, "RISK-001"),
        ("tp_extension", {"max_r": 5.0, "min_net_r": 2.5, "offset_atr_mult": 0.1}, "RISK-006"),
        ("rounding", "nearest", "RISK-016"),
        ("sl_pivot_selection", "nearest_price", "RISK-015"),
        ("pre_entry_check", "none", "RISK-017"),
        ("confluence_reference", "earliest_created_member", "RISK-018"),
        ("worst_entry", "midpoint", "RISK-003"),
    ],
)
def test_eng_52_non_locked_values_are_refused(key, value, rule):
    config = copy.deepcopy(load_strategy_config())
    config["risk"][key] = value
    with pytest.raises(RiskConfigError, match=rule):
        RiskSettings.from_config(config)


@pytest.mark.parametrize("key", ["fees", "slippage_ticks_per_side", "max_sl_atr", "rounding"])
def test_eng_15_missing_key_is_refused(key):
    config = copy.deepcopy(load_strategy_config())
    del config["risk"][key]
    with pytest.raises(RiskConfigError, match="ENG-15"):
        RiskSettings.from_config(config)


def test_risk_007_slippage_is_configurable_but_whole_ticks_only():
    config = copy.deepcopy(load_strategy_config())
    config["risk"]["slippage_ticks_per_side"] = 2
    assert RiskSettings.from_config(config).slippage_ticks_per_side == 2
    for bad in (-1, 0.5, "1", True):
        config["risk"]["slippage_ticks_per_side"] = bad
        with pytest.raises(RiskConfigError):
            RiskSettings.from_config(config)


def test_risk_014_fee_section_shape():
    config = copy.deepcopy(load_strategy_config())
    config["risk"]["fees"] = {"model": "rate_of_price", "entry_rate": 0.0004, "exit_rate": 0.0004}
    settings = RiskSettings.from_config(config)
    assert settings.fees == FeeModel(0.0004, 0.0004) and settings.cost_model_complete
    assert settings.params_hash != load_risk_settings().params_hash
    config["risk"]["fees"] = None
    absent = RiskSettings.from_config(config)
    assert absent.fees is None and not absent.cost_model_complete  # RISK-014 still holds
    for bad in (
        {"model": "price_per_unit", "entry_rate": 0.1, "exit_rate": 0.1},
        {"model": "rate_of_price", "entry_rate": 0.1},
        {"model": "rate_of_price", "entry_rate": -0.1, "exit_rate": 0.1},
        {"model": "rate_of_price", "entry_rate": 1.0, "exit_rate": 0.1},
        0.001,
    ):
        config["risk"]["fees"] = bad
        with pytest.raises(RiskConfigError):
            RiskSettings.from_config(config)


def test_risk_algorithm_and_section_are_required():
    config = copy.deepcopy(load_strategy_config())
    config["risk"]["algorithm"] = "other"
    with pytest.raises(RiskConfigError):
        RiskSettings.from_config(config)
    with pytest.raises(RiskConfigError):
        RiskSettings.from_config({"rule_version": "V1.1", "risk": {}})


# -- ENG-16 rule ids in docstrings ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("func", "rule"),
    [
        (risk.sl_buffer, "RISK-001"),
        (risk.worst_entry, "RISK-003"),
        (risk.round_to_tick, "RISK-010"),
        (risk.rounding_direction, "RISK-016"),
        (risk.meets_ratio, "RISK-004"),
        (risk.CostModel, "RISK-014"),
        (risk.resolve_stop_reference, "RISK-015"),
        (risk.resolve_stop_reference, "SL-04"),
        (risk.opposing_levels, "RISK-009"),
        (risk.find_obstacles, "RISK-011"),
        (risk.extension_level, "RISK-012"),
        (risk.plan_targets, "RISK-006"),
        (risk.reached_before_entry, "ENTRY-005"),
        (risk.reached_before_entry, "RISK-017"),
        (risk.RiskEngine.assess, "RISK-001"),
        (risk.compute_futures_leverage, "LEV-002"),
    ],
)
def test_eng_16_rule_ids_in_docstrings(func, rule):
    assert rule in (func.__doc__ or "")


def test_risk_018_reference_member_rule_id():
    from gold_forecast.strategy.risk.engine import _reference_member

    assert "RISK-018" in (_reference_member.__doc__ or "")
