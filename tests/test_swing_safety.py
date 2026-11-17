"""Static and runtime boundaries of the Swing Engine (ARCH-001...008, ENG-12, ENG-13, ENG-55).

The swing package may depend only on Market Data's pure parts (models, ATR, manifest,
validation, settings) and the standard data helpers; it must not reach MetaTrader 5, the
Market Data service/adapters, Telegram, the network or later strategy layers, and running
it must not write files (in particular nothing under ``data/raw``).
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pandas as pd

from swing_fixtures import formula_rows, frame_from_rows, h1_weeks, make_series, provision, run

SWING_DIR = Path(__file__).resolve().parents[1] / "src" / "gold_forecast" / "strategy" / "swing"
FORBIDDEN_MODULE_PREFIXES = (
    "MetaTrader5",
    "gold_forecast.data.mt5_client",
    "gold_forecast.data.collect",
    "gold_forecast.market_data.adapters",
    "gold_forecast.market_data.service",
    "gold_forecast.strategy.dow",
    "gold_forecast.strategy.trendline",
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
# MT5 order/position functions are already banned repo-wide by test_trading_safety.py
# (exact-string scan, ENG-50/53); here: Telegram / order-object identifiers.
FORBIDDEN_NAMES = {"sendMessage", "send_message", "Order", "TradeSignal", "Bot"}
WRITE_CALLS = {"to_parquet", "to_csv", "write_text", "write_bytes", "open", "save_candles"}


def swing_sources() -> dict[str, ast.Module]:
    files = sorted(SWING_DIR.glob("*.py"))
    assert files, SWING_DIR
    return {f.name: ast.parse(f.read_text(encoding="utf-8")) for f in files}


def imported_modules(tree: ast.Module) -> list[str]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.append(node.module)
    return out


def test_swing_imports_no_mt5_service_network_or_later_layers() -> None:
    for name, tree in swing_sources().items():
        for module in imported_modules(tree):
            assert not module.startswith(FORBIDDEN_MODULE_PREFIXES), f"{name} imports {module}"


def test_swing_has_no_order_or_telegram_identifiers() -> None:
    for name, tree in swing_sources().items():
        for node in ast.walk(tree):
            ident = (
                node.attr
                if isinstance(node, ast.Attribute)
                else node.id
                if isinstance(node, ast.Name)
                else None
            )
            assert ident not in FORBIDDEN_NAMES, f"{name} uses {ident}"


def test_only_the_snapshot_module_writes_files_and_never_to_data_raw() -> None:
    for name, tree in swing_sources().items():
        calls = {
            (n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None))
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
        }
        writes = calls & WRITE_CALLS
        if name == "snapshot.py":
            assert writes <= {"write_text"}  # atomic snapshot write to a caller-given path
        else:
            assert not writes, f"{name} calls {writes}"
        strings = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        assert not any("data/raw" in s or "raw_dir" in s for s in strings), name


def test_running_the_engine_writes_nothing(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.chdir(tmp_path)
    times = h1_weeks(2)
    series = make_series(frame_from_rows(times, formula_rows(len(times))))
    result = run(series, *provision(series, warmup=50))
    assert result.minor.pivots
    assert list(os.scandir(tmp_path)) == []
    assert isinstance(result.as_of, pd.Timestamp)
