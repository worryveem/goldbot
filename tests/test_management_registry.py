"""Symbol registry, file primitives and management settings (DEC-OPS-002)."""

from __future__ import annotations

import json
import threading

import pandas as pd
import pytest

from gold_forecast.runtime.files import (
    InterProcessLock,
    LockTimeoutError,
    atomic_write_json,
    probe_lock,
    read_json_file,
)
from gold_forecast.runtime.management_settings import (
    ManagementConfigError,
    ManagementSettings,
    load_management_settings,
)
from gold_forecast.runtime.paper import RunnerLock
from gold_forecast.runtime.registry import (
    REGISTRY_SCHEMA,
    RegistryConflictError,
    RegistryError,
    RegistryStore,
    SymbolEntry,
    normalize_symbol,
    parse_anchor,
)

pytestmark = pytest.mark.usefixtures("no_network")

NOW = pd.Timestamp("2026-12-05 04:00", tz="UTC")


@pytest.fixture
def store(tmp_path):
    return RegistryStore(tmp_path, default_symbol="BTCUSDT", max_symbols=3)


def test_repository_config_keeps_the_single_symbol_behaviour_by_default():
    settings = load_management_settings()
    assert settings.apply_registry is False  # owner enables it later (DEC-OPS-002)
    assert settings.host == "127.0.0.1"


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "example.com"])
def test_non_loopback_host_is_refused(host):
    with pytest.raises(ManagementConfigError, match="loopback"):
        ManagementSettings(host=host)


def test_settings_type_errors_are_refused():
    with pytest.raises(ManagementConfigError):
        ManagementSettings.from_config({"management": {"server": {"port": "80"}}})
    with pytest.raises(ManagementConfigError):
        ManagementSettings.from_config(
            {
                "management": {
                    "server": {"port": 8765, "max_body_bytes": 4096},
                    "registry": {"max_symbols": 2, "note_max_length": 10},
                    "bot": {
                        "apply_registry": "yes",
                        "heartbeat_stale_seconds": 60,
                        "error_after_failed_cycles": 3,
                        "worker_retry_seconds": 5,
                        "legacy_log_glob": "logs/*.log",
                    },
                    "ui": {"refresh_seconds": 5},
                }
            }
        )


def test_missing_file_is_the_configured_symbol_alone(store):
    reg = store.read()
    assert not store.exists
    assert reg.revision == 0 and reg.symbols == ("BTCUSDT",) and reg.active_symbols == ("BTCUSDT",)


def test_add_update_remove_persist_with_rising_revision(store, tmp_path):
    reg = store.add(SymbolEntry("SOLUSDT", note="test"), expected_revision=0, now=NOW)
    assert reg.revision == 1 and reg.symbols == ("BTCUSDT", "SOLUSDT")
    reg = store.update("SOLUSDT", {"paused": True}, expected_revision=1, now=NOW)
    assert reg.active_symbols == ("BTCUSDT",)
    # a fresh store (another process / restart) reads the same state
    again = RegistryStore(tmp_path, default_symbol="BTCUSDT").read()
    assert again == reg and again.get("SOLUSDT").paused and again.get("SOLUSDT").note == "test"
    reg = store.remove("SOLUSDT", expected_revision=2, now=NOW)
    assert reg.revision == 3 and reg.symbols == ("BTCUSDT",)
    stored = json.loads(store.path.read_text(encoding="utf-8"))
    assert stored["schema"] == REGISTRY_SCHEMA and stored["revision"] == 3


def test_stale_revision_is_a_conflict_and_changes_nothing(store):
    store.add(SymbolEntry("SOLUSDT"), expected_revision=0, now=NOW)
    with pytest.raises(RegistryConflictError):
        store.update("SOLUSDT", {"paused": True}, expected_revision=0, now=NOW)
    assert store.read().revision == 1 and not store.read().get("SOLUSDT").paused


def test_duplicates_limit_and_unknown_symbols_are_refused(store):
    store.add(SymbolEntry("SOLUSDT"), expected_revision=0, now=NOW)
    with pytest.raises(RegistryError, match="already"):
        store.add(SymbolEntry("SOLUSDT"), expected_revision=1, now=NOW)
    store.add(SymbolEntry("ETHUSDT"), expected_revision=1, now=NOW)
    with pytest.raises(RegistryError, match="at most 3"):
        store.add(SymbolEntry("XRPUSDT"), expected_revision=2, now=NOW)
    with pytest.raises(KeyError):
        store.remove("DOGEUSDT", expected_revision=2, now=NOW)
    with pytest.raises(RegistryError):
        store.update("SOLUSDT", {"symbol": "X"}, expected_revision=2, now=NOW)


@pytest.mark.parametrize("text", ["", "btc usdt", "BTC-USDT", "A", "X" * 31, 5, None])
def test_invalid_symbols_are_refused(text):
    with pytest.raises(RegistryError):
        normalize_symbol(text)


def test_symbol_is_upper_cased():
    assert normalize_symbol(" solusdt ") == "SOLUSDT"
    assert normalize_symbol("1000PEPEUSDT") == "1000PEPEUSDT"


def test_anchors_must_carry_a_utc_offset():
    assert parse_anchor("2026-10-01T07:00+07:00", "a") == "2026-10-01T00:00:00Z"
    assert parse_anchor("", "a") is None
    for bad in ("2026-10-01T00:00", "yesterday", 3):
        with pytest.raises(RegistryError):
            parse_anchor(bad, "a")


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        json.dumps({"schema": "other", "revision": 1, "symbols": []}),
        json.dumps({"schema": REGISTRY_SCHEMA, "revision": -1, "symbols": []}),
        json.dumps({"schema": REGISTRY_SCHEMA, "revision": 1, "symbols": [{"symbol": "x y"}]}),
        json.dumps(
            {
                "schema": REGISTRY_SCHEMA,
                "revision": 1,
                "symbols": [{"symbol": "BTCUSDT"}, {"symbol": "BTCUSDT"}],
            }
        ),
        json.dumps(
            {
                "schema": REGISTRY_SCHEMA,
                "revision": 1,
                "symbols": [{"symbol": "BTCUSDT", "paused": "no"}],
            }
        ),
        json.dumps(
            {
                "schema": REGISTRY_SCHEMA,
                "revision": 1,
                "symbols": [{"symbol": "BTCUSDT", "extra": 1}],
            }
        ),
        '{"schema": "goldbot.symbol_registry/1", "revision": NaN, "symbols": []}',
    ],
)
def test_tampered_registry_file_is_refused_never_replaced(store, content):
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text(content, encoding="utf-8")
    with pytest.raises(RegistryError):
        store.read()
    with pytest.raises(RegistryError):
        store.add(SymbolEntry("SOLUSDT"), expected_revision=None, now=NOW)
    assert store.path.read_text(encoding="utf-8") == content


def test_note_must_be_one_short_line(store):
    with pytest.raises(RegistryError):
        store.clean_note("a\nb")
    with pytest.raises(RegistryError):
        store.clean_note("x" * 201)


def test_concurrent_writers_never_lose_an_update(store):
    errors: list[Exception] = []

    def add(name: str) -> None:
        try:
            store.add(SymbolEntry(name), expected_revision=None, now=NOW)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=add, args=(n,)) for n in ("SOLUSDT", "ETHUSDT")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    reg = store.read()
    assert reg.revision == 2 and set(reg.symbols) == {"BTCUSDT", "SOLUSDT", "ETHUSDT"}


def test_atomic_json_round_trip_and_nan_refused(tmp_path):
    path = tmp_path / "x" / "a.json"
    atomic_write_json(path, {"a": 1})
    assert read_json_file(path) == {"a": 1}
    assert read_json_file(tmp_path / "missing.json") is None
    with pytest.raises(ValueError):
        atomic_write_json(path, {"a": float("nan")})
    assert read_json_file(path) == {"a": 1}
    assert not [p for p in path.parent.iterdir() if p.suffix == ".tmp"]


def test_probe_lock_sees_a_held_runner_lock_without_creating_files(tmp_path):
    lock_file = tmp_path / "paper_run.lock"
    assert probe_lock(lock_file) == "free" and not lock_file.exists()
    with RunnerLock(tmp_path):
        assert probe_lock(lock_file) == "held"
    assert probe_lock(lock_file) == "free"
    # the probe released it: a bot can still take the lock
    with RunnerLock(tmp_path):
        pass


def test_interprocess_lock_times_out_when_held(tmp_path):
    path = tmp_path / "r.lock"
    with InterProcessLock(path, timeout=1.0):
        result: list[str] = []

        def other() -> None:
            try:
                with InterProcessLock(path, timeout=0.2):
                    result.append("got")
            except LockTimeoutError:
                result.append("timeout")

        t = threading.Thread(target=other)
        t.start()
        t.join()
    assert result == ["timeout"]
