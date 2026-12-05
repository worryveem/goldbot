"""Safety, configuration and traceability checks of the Telegram notification package.

- Signal-only (ARCH-001...008, TG-01, TG-06, ENG-56): no MT5 client, no exchange client, no
  third-party HTTP / Telegram library, no command reception (no getUpdates / webhook), no order.
- No recomputation (ENG-13, ARC-07): ``notify`` never imports a strategy engine, the Risk
  leverage calculator, the Signal engine or store; strategy layers / signals never import it.
- Only ``transport.py`` touches the network modules; only ``store.py`` writes files (ENG-12).
- ENG-14 / ENG-15 / ENG-52: LOCKED values (DEC-TG-001) checked on load; missing keys refused;
  the repository sends nothing (``enabled: false``, ``max_delay_seconds: null``).
- ENG-40 / ENG-41: secrets only as empty placeholders in ``.env.example``, hidden in ``repr``.
- ENG-16: functions implementing a rule name it in their docstring.
"""

from __future__ import annotations

import ast
import copy
import re
from pathlib import Path

import pytest

import gold_forecast.notify as notify
import gold_forecast.signals as signals_pkg
import gold_forecast.strategy as strategy_pkg
from gold_forecast.config import PROJECT_ROOT, load_notify_config
from gold_forecast.notify import TelegramConfigError, TelegramCredentials, TelegramSettings
from gold_forecast.notify.settings import load_telegram_settings
from notify_fixtures import CHAT_A, CHAT_B, FAKE_TOKEN

pytestmark = pytest.mark.usefixtures("no_network")

NOTIFY_DIR = Path(notify.__file__).parent
FORBIDDEN_MODULES = (
    "MetaTrader5",
    "gold_forecast.data.mt5_client",
    "gold_forecast.market_data.adapters",
    "gold_forecast.market_data.service",
    "gold_forecast.signals.engine",
    "gold_forecast.signals.store",
    "gold_forecast.strategy.swing",
    "gold_forecast.strategy.dow",
    "gold_forecast.strategy.entry",
    "gold_forecast.strategy.risk.engine",
    "gold_forecast.strategy.risk.leverage",
    "gold_forecast.strategy.risk.levels",
    "gold_forecast.strategy.trendline.engine",
    "telegram",
    "telebot",
    "aiogram",
    "requests",
    "httpx",
    "aiohttp",
    "binance",
    "ccxt",
    "smtplib",
)
NETWORK_MODULES = ("urllib.request", "urllib.error", "http", "socket", "ssl")
FORBIDDEN_NAMES = {
    "create_order",
    "new_order",
    "place_order",
    "cancel_order",
    "getUpdates",
    "setWebhook",
    "get_updates",
    "set_webhook",
    "change_leverage",
}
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


def _matches(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == p or module.startswith(p + ".") for p in prefixes)


def test_arch_notify_imports_no_trading_exchange_or_strategy_engine():
    trees = sources(NOTIFY_DIR)
    assert len(trees) >= 7
    for name, tree in trees.items():
        for module in imported(tree):
            assert not _matches(module, FORBIDDEN_MODULES), f"{name} imports {module}"


def test_only_the_transport_uses_the_network():
    for name, tree in sources(NOTIFY_DIR).items():
        net = [m for m in imported(tree) if _matches(m, NETWORK_MODULES)]
        assert name == "transport.py" or not net, f"{name} imports {net}"


def test_tg_01_no_order_or_command_reception_names():
    for name, tree in sources(NOTIFY_DIR).items():
        for node in ast.walk(tree):
            ident = None
            if isinstance(node, ast.Name):
                ident = node.id
            elif isinstance(node, ast.Attribute):
                ident = node.attr
            elif isinstance(node, ast.FunctionDef | ast.ClassDef):
                ident = node.name
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                ident = node.value
            assert ident not in FORBIDDEN_NAMES, f"{name} uses {ident}"
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert "getUpdates" not in node.value and "setWebhook" not in node.value


def test_tg_12_only_send_message_endpoint():
    text = (NOTIFY_DIR / "transport.py").read_text(encoding="utf-8")
    endpoints = set(re.findall(r"/bot\{self\._token\}/(\w+)", text))
    assert endpoints == {"sendMessage"}


def test_eng_12_only_the_store_writes_files():
    for name, tree in sources(NOTIFY_DIR).items():
        if name == "store.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                opener = (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "opener"
                )  # urllib OpenerDirector.open = the HTTP request, not a file
                assert called not in WRITE_CALLS or opener, f"{name} calls {called}"


def test_eng_13_lower_layers_never_import_notify():
    roots = [Path(signals_pkg.__file__).parent]
    strategy_root = Path(strategy_pkg.__file__).parent
    roots += [p for p in strategy_root.iterdir() if p.is_dir() and p.name != "__pycache__"]
    roots.append(strategy_root)
    for root in roots:
        for name, tree in sources(root).items():
            assert not any(m.startswith("gold_forecast.notify") for m in imported(tree)), name


def test_eng_14_repository_config_sends_nothing():
    s = load_telegram_settings()
    assert s.enabled is False  # owner switch, default off: nothing is ever sent
    assert s.max_delay_seconds == 120.0 and s.deadline_resolved  # TG-11 (owner, 2026-12-03)
    assert (s.max_attempts, s.backoff_base_seconds, s.backoff_factor) == (3, 5.0, 2.0)
    assert [s.backoff_seconds(n) for n in (1, 2, 3)] == [5.0, 10.0, 20.0]  # TG-17
    assert s.api_base_url == "https://api.telegram.org" and s.parse_mode == "plain_text"


@pytest.mark.parametrize(
    ("path", "value", "rule"),
    [
        (("transport",), "python_telegram_bot", "TG-12"),
        (("channel",), "email", "TG-12"),
        (("parse_mode",), "MarkdownV2", "D-020"),
        (("delivery", "semantics"), "at_most_once", "TG-11"),
        (("delivery", "max_attempts"), 5, "TG-17"),
        (("delivery", "backoff_base_seconds"), 2, "TG-17"),
        (("delivery", "backoff_factor"), 3, "TG-17"),
        (("delivery", "honor_retry_after"), False, "TG-17"),
        (("format", "extra_lines"), ["signal_id"], "TG-13"),
        (("format", "entry_band_rounding"), "inward", "TG-14"),
        (("format", "price_decimals"), 2, "TG-14"),
        (("format", "rr_decimals"), 1, "TG-15"),
        (("format", "leverage_rounding"), "nearest", "TG-15"),
        (("format", "leverage_below_one"), "show", "TG-15"),
        (("format", "price_conversion"), "binance", "TG-16"),
    ],
)
def test_eng_52_non_locked_values_are_refused(path, value, rule):
    config = copy.deepcopy(load_notify_config())
    target = config["telegram"]
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(TelegramConfigError, match=rule):
        TelegramSettings.from_config(config)


@pytest.mark.parametrize(
    "path",
    [("enabled",), ("delivery", "max_delay_seconds"), ("secrets", "token_env"), ("format",)],
)
def test_eng_15_missing_keys_are_refused(path):
    config = copy.deepcopy(load_notify_config())
    target = config["telegram"]
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    with pytest.raises(TelegramConfigError, match="ENG-15"):
        TelegramSettings.from_config(config)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_delay_seconds", 0),
        ("max_delay_seconds", -1),
        ("max_delay_seconds", float("nan")),
        ("max_delay_seconds", "60"),
        ("request_timeout_seconds", 0),
        ("enabled", "yes"),
        ("api_base_url", "http://api.telegram.org"),
        ("api_base_url", "https://api.telegram.org/bot123/"),
        ("api_base_url", "https://user:pw@api.telegram.org"),
        ("price_source_label", "MT5\nSPOOF"),
        ("leverage_exchange_label", ""),
        ("token_env", "lower_case"),
    ],
)
def test_invalid_technical_values_are_refused(field, value):
    import dataclasses

    with pytest.raises(TelegramConfigError):
        dataclasses.replace(load_telegram_settings(), **{field: value})


def test_eng_41_credentials_are_validated_and_hidden():
    creds = TelegramCredentials(token=FAKE_TOKEN, chat_ids=(CHAT_A, "@my_channel"))
    assert FAKE_TOKEN not in repr(creds) and CHAT_A not in repr(creds)
    for token in ("", "abc", "123:short", f"{FAKE_TOKEN}\n"):
        with pytest.raises(TelegramConfigError) as err:
            TelegramCredentials(token=token, chat_ids=(CHAT_A,))
        assert token.strip() == "" or token.strip() not in str(err.value)
    for chats in ((), ("12a",), ("https://t.me/x",), (CHAT_A, CHAT_A)):
        with pytest.raises(TelegramConfigError) as err:
            TelegramCredentials(token=FAKE_TOKEN, chat_ids=chats)
        assert FAKE_TOKEN not in str(err.value)


def test_tg_12_chat_ids_come_from_the_configured_variable():
    s = load_telegram_settings()
    env = {"TELEGRAM_BOT_TOKEN": FAKE_TOKEN, "TELEGRAM_CHAT_IDS": f" {CHAT_A} ,{CHAT_B}"}
    creds = TelegramCredentials.from_env(s, env)
    assert creds.chat_ids == (CHAT_A, CHAT_B)
    with pytest.raises(TelegramConfigError, match="empty entry"):
        TelegramCredentials.from_env(s, {**env, "TELEGRAM_CHAT_IDS": f"{CHAT_A},,"})


def test_eng_40_env_example_has_empty_placeholders_only():
    text = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^TELEGRAM_BOT_TOKEN=$", text, re.M)
    assert re.search(r"^TELEGRAM_CHAT_IDS=$", text, re.M)
    token_like = re.compile(r"\b\d{5,20}:[A-Za-z0-9_-]{30,64}\b")
    for rel in (".env.example", "configs/notify.yaml"):
        assert not token_like.search((PROJECT_ROOT / rel).read_text(encoding="utf-8")), rel


def test_eng_16_rule_functions_name_their_rule():
    expected = {
        "eligibility.py": ["assess_eligibility"],
        "formatter.py": ["format_signal_message", "format_price", "format_rr", "format_leverage"],
        "transport.py": ["classify_response"],
        "settings.py": ["backoff_seconds"],
        "service.py": ["handle", "_after_send", "build_notification_service"],
    }
    trees = sources(NOTIFY_DIR)
    for file, names in expected.items():
        docs = {
            n.name: ast.get_docstring(n) or ""
            for n in ast.walk(trees[file])
            if isinstance(n, ast.FunctionDef)
        }
        for name in names:
            assert re.search(r"TG-\d+|ENG-\d+", docs[name]), f"{file}:{name}"


def test_importing_notify_sends_nothing():
    """No module-level statement calls anything (an import can never send a message)."""
    for name, tree in sources(NOTIFY_DIR).items():
        for node in tree.body:
            assert not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)), name
            if isinstance(node, ast.Assign | ast.AnnAssign) and isinstance(node.value, ast.Call):
                func = node.value.func
                called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                assert called in {"getLogger", "compile", "frozenset", "replace"}, (name, called)
