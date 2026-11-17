"""Repository-wide static checks: MT5 is read-only, no trading EA/script (ENG-50, ENG-53, ENG-54).

ARCH-001…008 (DEC-ARCH-002): the project never sends, modifies or closes orders. Python
code is parsed (AST), so comments and docstrings that *mention* a forbidden function do
not count; any attribute access, name or exact string equal to one does. MQL files are
allowed only as read-only tools under ``tools/mql5/`` (Q-091, DEC-AGENT-001) and must not
contain trading calls.
"""

from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCANNED_DIRS = ("src", "scripts", "app", "tests", "notebooks", "tools")
THIS_FILE = Path(__file__).resolve()

# ENG-53: every order / position function of the MetaTrader5 package.
FORBIDDEN_EXACT = frozenset(
    {
        "order_send",
        "order_check",
        "orders_get",
        "orders_total",
        "positions_get",
        "positions_total",
        "history_orders_get",
        "history_orders_total",
        "history_deals_get",
        "history_deals_total",
    }
)
FORBIDDEN_PREFIXES = ("order_calc_", "TRADE_ACTION_")
MQL_SUFFIXES = (".mq4", ".mq5", ".ex4", ".ex5", ".mqh")
MQL_FORBIDDEN = re.compile(
    r"\bOrderSend(Async)?\b|\bCTrade\b|#include\s*<Trade\\|\bPositionClose\b|"
    r"\bPositionOpen\b|\bOrderModify\b|\bOrderClose\b|\bOrderDelete\b"
)


def _is_forbidden(name: str) -> bool:
    return name in FORBIDDEN_EXACT or name.startswith(FORBIDDEN_PREFIXES)


def forbidden_uses(source: str) -> list[str]:
    """Forbidden MT5 identifiers used in Python ``source`` (not in comments / docstrings)."""
    hits: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and _is_forbidden(node.attr):
            hits.append(node.attr)
        elif isinstance(node, ast.Name) and _is_forbidden(node.id):
            hits.append(node.id)
        elif isinstance(node, ast.alias) and _is_forbidden(node.name.split(".")[-1]):
            hits.append(node.name)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _is_forbidden(node.value.strip())
        ):
            hits.append(node.value)
    return hits


def python_sources() -> list[tuple[str, str]]:
    """(label, code) of every Python file and notebook code cell in the scanned folders."""
    out: list[tuple[str, str]] = []
    for folder in SCANNED_DIRS:
        base = ROOT / folder
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if path.resolve() == THIS_FILE or ".ipynb_checkpoints" in path.parts:
                continue
            out.append((str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")))
        for path in base.rglob("*.ipynb"):
            if ".ipynb_checkpoints" in path.parts:
                continue
            cells = json.loads(path.read_text(encoding="utf-8")).get("cells", [])
            for i, cell in enumerate(cells):
                if cell.get("cell_type") == "code":
                    code = "".join(cell.get("source", []))
                    # IPython magics / shell lines are not Python
                    code = "\n".join(
                        "" if line.lstrip().startswith(("%", "!")) else line
                        for line in code.splitlines()
                    )
                    out.append((f"{path.relative_to(ROOT)}#cell{i}", code))
    return out


def test_scanner_detects_forbidden_calls() -> None:
    """The scanner itself must catch violations (otherwise the repo test proves nothing)."""
    assert forbidden_uses("import MetaTrader5 as mt5\nmt5.order_send(request)") == ["order_send"]
    assert forbidden_uses("getattr(api, 'positions_get')()") == ["positions_get"]
    assert forbidden_uses("x = api.order_calc_margin(1)") == ["order_calc_margin"]
    assert forbidden_uses("req = {'action': mt5.TRADE_ACTION_DEAL}") == ["TRADE_ACTION_DEAL"]
    assert forbidden_uses("from MetaTrader5 import order_send") == ["order_send"]
    assert forbidden_uses('"""This module never calls ``order_send``."""\n# order_send') == []
    assert MQL_FORBIDDEN.search("CTrade trade; trade.Buy(0.1);")
    assert MQL_FORBIDDEN.search("#include <Trade\\Trade.mqh>")
    assert not MQL_FORBIDDEN.search("double atr = iATR(_Symbol, PERIOD_H1, 14);")


def test_no_mt5_trading_function_anywhere_in_repository() -> None:
    """GEN-04, ARCH-004, ENG-50: no order / position call anywhere in the repository."""
    sources = python_sources()
    assert len(sources) > 50  # the scan really covers the repository
    hits = {label: found for label, code in sources if (found := forbidden_uses(code))}
    assert not hits, f"Trading functions are forbidden (ENG-50, ENG-53): {hits}"


def test_mt5_client_only_uses_read_only_api() -> None:
    """ARCH-001, ENG-53: every ``api.<name>`` call of the MT5 wrappers is read-only."""
    allowed = {
        "initialize", "shutdown", "last_error", "account_info", "terminal_info",
        "symbol_info", "symbol_info_tick", "symbol_select", "symbols_get",
        "copy_rates_range", "copy_rates_from_pos", "copy_rates_from",
        "copy_ticks_range", "copy_ticks_from",
    }  # fmt: skip
    used: set[str] = set()
    for rel in ("src/gold_forecast/data/mt5_client.py", "src/gold_forecast/market_data"):
        paths = [ROOT / rel] if rel.endswith(".py") else list((ROOT / rel).rglob("*.py"))
        for path in paths:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "api"
                ):
                    used.add(node.func.attr)
    assert used, "no MT5 API call found - scan is broken"
    assert used <= allowed, used - allowed


def test_no_trading_expert_advisor_or_script() -> None:
    """ARCH-003, ENG-54: MQL files only as read-only tools under tools/mql5/, no trading."""
    skip = {".venv", ".git", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}
    mql: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".venv")]
        mql += [Path(dirpath, f) for f in filenames if Path(f).suffix.lower() in MQL_SUFFIXES]
    outside = [str(p.relative_to(ROOT)) for p in mql if "tools/mql5" not in p.as_posix()]
    assert not outside, f"MQL files outside tools/mql5/: {outside}"
    for path in mql:
        if path.suffix.lower() in (".ex4", ".ex5"):
            pytest.fail(f"Compiled MQL binary cannot be reviewed: {path}")
        text = path.read_text(encoding="utf-8", errors="replace")
        assert not MQL_FORBIDDEN.search(text), f"Trading call in {path}"
