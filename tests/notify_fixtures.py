"""Hand-built fixtures for the Telegram Notification Engine tests (TEST DATA ONLY).

Signal decisions come from the real Signal Engine on ``signal_fixtures`` (scenario E BUY
confluence and its SELL mirror; ``READY`` needs the explicit simulation switches of
``signal_fixtures``: fees 0, quote age 30 s, ATR parity PASSED). Two more **simulation**
switches, never the repository values, are needed to send anything offline:

- ``LIVE_SIM``: ``telegram.enabled = true`` and ``delivery.max_delay_seconds = 60`` (the
  repository has ``false`` / ``null`` - TG-11, fail closed);
- ``FakeTelegramTransport``: scripted Bot API outcomes, no network (ENG-63).

The token and chat ids below are syntactically valid fakes, not real credentials. Nothing here
is a live quote, a real market price or a real Telegram destination.
"""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Callable
from functools import cache

import pandas as pd

from gold_forecast.notify import (
    NotificationService,
    SendOutcome,
    SendResult,
    TelegramSettings,
    load_telegram_settings,
)
from gold_forecast.signals import SignalDecision, TradeSignal, signal_id
from risk_fixtures import CONFIG, buy_confluence, sell_confluence
from signal_fixtures import UNRESOLVED_SIGNAL, signal_engine, soon

REPO_TG = load_telegram_settings()  # enabled false -> nothing is ever sent (deadline 120 s)
NO_DEADLINE_TG = dataclasses.replace(REPO_TG, max_delay_seconds=None)  # TG-11 null (TEST ONLY)
LIVE_SIM = dataclasses.replace(REPO_TG, enabled=True, max_delay_seconds=60.0)  # TEST ONLY
FAKE_TOKEN = "123456789:AAFakeTokenForTestsOnly_abcdefghijk"  # not a real bot token
CHAT_A = "-1001234567890"  # fake destinations (never contacted)
CHAT_B = "-1009876543210"
TICK = 0.01


@dataclasses.dataclass
class Call:
    chat_id: str
    text: str


class FakeTelegramTransport:
    """Scripted transport: each call pops the next item of ``script`` (a ``SendResult``, an
    exception instance to raise, or a callable ``(chat_id, text) -> SendResult``); an empty
    script answers DELIVERED with increasing message ids. Thread-safe; ``delay`` simulates a
    slow API (concurrency tests)."""

    def __init__(self, *script: object, delay: float = 0.0) -> None:
        self.script = list(script)
        self.calls: list[Call] = []
        self.delay = delay
        self._next_id = 100
        self._lock = threading.Lock()

    def send_message(self, chat_id: str, text: str) -> SendResult:
        with self._lock:
            self.calls.append(Call(chat_id, text))
            item = self.script.pop(0) if self.script else None
            self._next_id += 1
            mid = self._next_id
        if self.delay:
            time.sleep(self.delay)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return item(chat_id, text)
        if item is None:
            return SendResult(SendOutcome.DELIVERED, message_id=mid, http_status=200)
        return item  # type: ignore[return-value]


def ok(mid: int = 777) -> SendResult:
    return SendResult(SendOutcome.DELIVERED, message_id=mid, http_status=200)


def transient(code: int = 500) -> SendResult:
    return SendResult(SendOutcome.TRANSIENT, http_status=code, error_code=code, error=f"{code}")


def rate_limited(retry_after: float | None) -> SendResult:
    return SendResult(
        SendOutcome.RATE_LIMITED,
        http_status=429,
        error_code=429,
        retry_after_seconds=retry_after,
        error="429: Too Many Requests",
    )


def permanent(code: int = 403, text: str = "Forbidden: bot was blocked by the user") -> SendResult:
    return SendResult(
        SendOutcome.PERMANENT, http_status=code, error_code=code, error=f"{code}: {text}"
    )


def unknown(error: str = "network: TimeoutError") -> SendResult:
    return SendResult(SendOutcome.UNKNOWN, error=error)


class FakeClock:
    """Edge clock controlled by the test (UTC)."""

    def __init__(self, start: pd.Timestamp) -> None:
        self.t = start

    def __call__(self) -> pd.Timestamp:
        return self.t

    def advance(self, seconds: float) -> pd.Timestamp:
        self.t = self.t + pd.Timedelta(seconds=seconds)
        return self.t


@cache
def _ready(kind: str):  # noqa: ANN202
    run, touch = (buy_confluence if kind == "buy" else sell_confluence)()
    processing = signal_engine(run).process(touch, processed_at=soon(touch))
    assert processing.decision.deliverable, processing.decision.to_dict()
    return run, processing.decision


def ready(kind: str = "buy") -> SignalDecision:
    """Simulated READY decision (scenario E BUY / SELL mirror)."""
    return _ready(kind)[1]


def spec(kind: str = "buy"):  # noqa: ANN201
    """Trusted SymbolSpecification of the fixture symbol (tick 0.01)."""
    return _ready(kind)[0].spec


@cache
def blocked() -> SignalDecision:
    """BUY with the repository Signal gates: BLOCKED (quote age null, ATR parity UNVERIFIED)."""
    run, touch = buy_confluence()
    d = signal_engine(run, signal=UNRESOLVED_SIGNAL, parity=False).process(
        touch, processed_at=soon(touch)
    )
    assert d.decision.outcome.value == "BLOCKED" and d.decision.signal is not None
    return d.decision


@cache
def rejected() -> SignalDecision:
    """BUY with the repository Risk config: REJECTED (fees null -> cost model incomplete)."""
    run, touch = buy_confluence()
    d = signal_engine(run, risk=CONFIG).process(touch, processed_at=soon(touch))
    assert d.decision.outcome.value == "REJECTED"
    return d.decision


def suppressed() -> SignalDecision:
    """Transient SUPPRESSED_DUPLICATE answer (never stored by the Signal Engine)."""
    run, touch = buy_confluence()
    engine = signal_engine(run)
    return engine._transient(touch, soon(touch), None)  # noqa: SLF001


def with_zone(decision: SignalDecision, zone: str) -> SignalDecision:
    """Same prices, another setup identity (another signal id) - a distinct event."""
    sid = signal_id(decision.symbol, decision.timeframe, zone)
    sig = dataclasses.replace(decision.signal, signal_id=sid, setup_identity=zone)
    return dataclasses.replace(decision, decision_id=sid, setup_identity=zone, signal=sig)


def signal_variant(decision: SignalDecision, **changes: object) -> TradeSignal:
    """The decision's TradeSignal with display fields replaced (TradeSignal checks run again;
    the leverage entry / SL follow SIGNAL-006). ``leverage_changes`` edits the leverage."""
    sig: TradeSignal = decision.signal  # type: ignore[assignment]
    lev_changes = changes.pop("leverage_changes", {})
    values = {**sig.__dict__, **changes}
    worst = values["entry_high"] if sig.side.value == "BUY" else values["entry_low"]
    lev = dataclasses.replace(
        sig.leverage, entry_price=worst, sl_price=values["sl_price"], **lev_changes
    )
    return dataclasses.replace(sig, leverage=lev, **changes)


def with_signal(decision: SignalDecision, **changes: object) -> SignalDecision:
    """READY decision whose TradeSignal display fields are replaced (identity fields kept)."""
    return dataclasses.replace(decision, signal=signal_variant(decision, **changes))


def start(decision: SignalDecision, seconds: float = 1.0) -> FakeClock:
    """Clock ``seconds`` after the decision was processed."""
    return FakeClock(decision.processed_at + pd.Timedelta(seconds=seconds))


def service(
    decision: SignalDecision | None = None,
    *,
    transport: FakeTelegramTransport | None = None,
    clock: Callable[[], pd.Timestamp] | None = None,
    settings: TelegramSettings = LIVE_SIM,
    destinations: tuple[str, ...] = (CHAT_A,),
    store=None,  # noqa: ANN001
    kind: str = "buy",
) -> NotificationService:
    """Service on the fixture symbol with a fake transport (simulation switches on)."""
    d = decision or ready(kind)
    return NotificationService(
        settings=settings,
        spec=spec(kind),
        transport=transport if transport is not None else FakeTelegramTransport(),
        destinations=destinations if settings.enabled else (),
        store=store,
        clock=clock or start(d),
        secrets=(FAKE_TOKEN,),
    )
