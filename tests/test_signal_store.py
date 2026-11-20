"""Signal store: JSON snapshot + JSONL audit log, restart without duplicates (SIGNAL-005, TG-05).

Files go to pytest's ``tmp_path`` only (never ``data/signals``).
"""

from __future__ import annotations

import json

import pytest

from gold_forecast.signals import SignalOutcome, SignalStore, SignalStoreError
from risk_fixtures import buy_confluence, sell_confluence
from signal_fixtures import SIM_SIGNAL, signal_engine, soon


def processed(run_touch, store, ledger=None):  # noqa: ANN001, ANN201
    run, touch = run_touch
    eng = signal_engine(run, ledger=ledger)
    p = eng.process(touch, processed_at=soon(touch))
    store.record(p)
    return eng, p


def test_signal_005_snapshot_and_log_round_trip(tmp_path):
    store = SignalStore(tmp_path)
    _, p = processed(buy_confluence(), store)
    assert store.ledger_path.exists() and store.log_path.exists()
    loaded = store.load(p.ledger.symbol, SIM_SIGNAL.ledger_hash)
    assert loaded == p.ledger
    assert list(store.read_log()) == [p.decision]
    assert not list(tmp_path.glob(".signal_ledger.*.tmp"))  # atomic write left nothing


def test_signal_005_restart_never_creates_a_second_decision(tmp_path):
    store = SignalStore(tmp_path)
    run_touch = buy_confluence()
    _, first = processed(run_touch, store)
    restored = store.load(first.ledger.symbol, SIM_SIGNAL.ledger_hash)
    _, again = processed(run_touch, store, ledger=restored)  # new process, same touch
    assert not again.is_new and again.decision == first.decision
    assert len(list(store.read_log())) == 1  # nothing appended for a known setup
    assert again.ledger.touch_ledger().consumed == frozenset(first.decision.candidate_ids)


def test_signal_005_missing_store_starts_empty(tmp_path):
    ledger = SignalStore(tmp_path / "new").load("XAUUSD", SIM_SIGNAL.ledger_hash)
    assert ledger.decisions == () and ledger.symbol == "XAUUSD"


def test_signal_005_corrupted_snapshot_fails_closed(tmp_path):
    store = SignalStore(tmp_path)
    store.ledger_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SignalStoreError):
        store.load("XAUUSD", SIM_SIGNAL.ledger_hash)


def test_signal_005_tampered_decision_fails_closed(tmp_path):
    store = SignalStore(tmp_path)
    _, p = processed(buy_confluence(), store)
    data = json.loads(store.ledger_path.read_text(encoding="utf-8"))
    data["decisions"][0]["outcome"] = SignalOutcome.READY.value
    data["decisions"][0]["gate_reasons"] = ["quote_freshness_unresolved"]  # READY + reason
    store.ledger_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SignalStoreError):
        store.load(p.ledger.symbol, SIM_SIGNAL.ledger_hash)


def test_signal_005_foreign_symbol_or_parameters_fail_closed(tmp_path):
    store = SignalStore(tmp_path)
    _, p = processed(buy_confluence(), store)
    with pytest.raises(SignalStoreError):
        store.load("OTHER", SIM_SIGNAL.ledger_hash)
    with pytest.raises(SignalStoreError):
        store.load(p.ledger.symbol, "0" * 16)


def test_signal_005_log_keeps_every_new_decision_in_order(tmp_path):
    store = SignalStore(tmp_path)
    _, p1 = processed(buy_confluence(), store)
    run, touch = sell_confluence()
    _, p2 = processed((run, touch), SignalStore(tmp_path / "sell"))
    assert [d.decision_id for d in store.read_log()] == [p1.decision.decision_id]
    assert [d.side.value for d in SignalStore(tmp_path / "sell").read_log()] == ["SELL"]
    store.log_path.write_text(store.log_path.read_text() + "{broken\n", encoding="utf-8")
    with pytest.raises(SignalStoreError):
        list(store.read_log())
