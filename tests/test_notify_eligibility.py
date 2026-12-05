"""Delivery eligibility (TG-05, TG-09, TG-11; SIGNAL-003, SIGNAL-004 - nothing recomputed).

Decisions come from the real Signal Engine (``notify_fixtures``). The Signal contract has no
PENDING / EXPIRED / INVALIDATED outcome (candidate life cycle lives in the Entry Engine; the
Signal Engine records READY / BLOCKED / REJECTED / SUPPRESSED_DUPLICATE) - only READY can pass.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from gold_forecast.notify import IneligibleReason, assess_eligibility
from notify_fixtures import (
    LIVE_SIM,
    NO_DEADLINE_TG,
    REPO_TG,
    blocked,
    ready,
    rejected,
    suppressed,
)

pytestmark = pytest.mark.usefixtures("no_network")
R = IneligibleReason


def check(decision, *, seconds: float = 1.0, settings=LIVE_SIM, symbol="XAUUSD"):  # noqa: ANN001, ANN201
    now = decision.processed_at + pd.Timedelta(seconds=seconds)
    return assess_eligibility(decision, now=now, settings=settings, symbol=symbol)


@pytest.mark.parametrize("kind", ["buy", "sell"])
def test_tg_11_ready_decision_is_eligible_within_the_deadline(kind):
    d = ready(kind)
    e = check(d)
    assert e.eligible and e.reasons == ()
    assert e.deadline_at == d.processed_at + pd.Timedelta(seconds=60)


@pytest.mark.parametrize(
    "make", [blocked, rejected, suppressed], ids=["blocked", "rejected", "duplicate"]
)
def test_signal_004_non_ready_decisions_are_never_eligible(make):
    e = check(make())
    assert not e.eligible and R.NOT_READY in e.reasons


def test_signal_004_blocked_live_gates_stay_blocked_even_with_its_trade_signal():
    d = blocked()
    assert d.signal is not None  # kept for audit by the Signal Engine
    assert {"quote_freshness_unresolved", "atr_parity_unverified"} <= set(d.gate_reasons)
    assert R.NOT_READY in check(d).reasons


@pytest.mark.parametrize("bad", [None, {}, "READY", 42])
def test_non_decision_inputs_are_invalid_events(bad):
    now = pd.Timestamp("2026-01-14T07:05:03Z")
    result = assess_eligibility(bad, now=now, settings=LIVE_SIM, symbol="XAUUSD")
    assert result.reasons == (R.INVALID_EVENT,)


def test_a_trade_signal_alone_is_not_an_event():
    now = pd.Timestamp("2026-01-14T07:05:03Z")
    result = assess_eligibility(ready().signal, now=now, settings=LIVE_SIM, symbol="XAUUSD")
    assert result.reasons == (R.INVALID_EVENT,)


def test_tg_11_repository_config_sends_nothing():
    e = check(ready(), settings=REPO_TG)
    assert e.reasons == (R.NOTIFICATIONS_DISABLED,)  # TG-11 deadline 120 s, still disabled
    e = check(ready(), settings=NO_DEADLINE_TG)
    assert R.NOTIFICATIONS_DISABLED in e.reasons and R.DEADLINE_UNRESOLVED in e.reasons
    enabled_no_deadline = dataclasses.replace(NO_DEADLINE_TG, enabled=True)
    assert check(ready(), settings=enabled_no_deadline).reasons == (R.DEADLINE_UNRESOLVED,)


def test_disabled_switch_blocks_a_ready_decision():
    off = dataclasses.replace(LIVE_SIM, enabled=False)
    assert check(ready(), settings=off).reasons == (R.NOTIFICATIONS_DISABLED,)


def test_tg_11_deadline_is_inclusive():
    assert check(ready(), seconds=60).eligible
    late = check(ready(), seconds=60.000001)
    assert late.reasons == (R.DEADLINE_PASSED,) and late.expired_only


def test_clock_earlier_than_processing_is_refused():
    assert check(ready(), seconds=-0.5).reasons == (R.CLOCK_BEFORE_PROCESSING,)


def test_symbol_without_a_trusted_specification_is_refused():
    assert check(ready(), symbol="XAUUSDm").reasons == (R.SYMBOL_NOT_CONFIGURED,)


def test_signal_001_tampered_identity_is_refused():
    d = ready()
    forged = dataclasses.replace(d.signal, signal_id="sig_000000000000000000000000")
    tampered = dataclasses.replace(d)  # copy, then bypass the frozen contract (corruption)
    object.__setattr__(tampered, "signal", forged)
    assert R.IDENTITY_MISMATCH in check(tampered).reasons


def test_signal_004_tampered_observation_kind_is_refused():
    d = dataclasses.replace(ready())
    object.__setattr__(d, "observation_kind", "CLOSED_BAR")
    assert R.NOT_LIVE_QUOTE in check(d).reasons


def test_tampered_missing_signal_is_refused():
    d = dataclasses.replace(ready())
    object.__setattr__(d, "signal", None)
    assert R.SIGNAL_MISSING in check(d).reasons


def test_naive_clock_is_an_error():
    with pytest.raises(ValueError):
        assess_eligibility(
            ready(), now=pd.Timestamp("2026-01-14 07:05:03"), settings=LIVE_SIM, symbol="XAUUSD"
        )


def test_eligibility_never_modifies_the_decision():
    d = ready()
    before = d.to_dict()
    check(d)
    check(d, seconds=1000)
    assert d.to_dict() == before
