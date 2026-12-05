"""Paper run runtime (Context 11, Prompt #21): live pipeline cycle, de-duplication, restart.

Hand scenario E (``entry_fixtures``): the BUY confluence touched by Bid 97.8 after the close of
H1 bar 51. The fetchers serve only the bars closed at the clock time (as ``MarketDataService``
does); the analyzer runs the real Dow / Trendline / Entry engines on exactly those bars (hand
Structural pivots confirmed by then, ``Case.truncated``). ``READY`` needs the explicit
simulation switches of ``signal_fixtures`` / ``notify_fixtures``; the repository configuration
records decisions and never delivers. The Telegram transport is a fake (``no_network``).
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from dow_fixtures import UPDATED
from entry_fixtures import SETTINGS as ENTRY_SETTINGS
from entry_fixtures import SPREAD_POINTS, h4_case, scenario_e, series_with_spread
from gold_forecast.market_data import MarketDataError
from gold_forecast.market_data.adapters import ReplayMarketDataSource
from gold_forecast.market_data.models import MarketQuote, QuoteStatus, Timeframe
from gold_forecast.market_data.service import MarketDataService
from gold_forecast.notify import DeliveryStore, NotificationService, build_notification_service
from gold_forecast.runtime import (
    AnalysisLayers,
    CycleStatus,
    PaperRunner,
    RunnerLock,
    RunnerLockError,
    market_data_fetchers,
    missing_hours_checker,
)
from gold_forecast.signals import SignalOutcome, SignalStore, SignalStoreError
from gold_forecast.strategy.dow import analyze_dow
from gold_forecast.strategy.entry import analyze_entries
from gold_forecast.strategy.risk import load_risk_settings
from gold_forecast.strategy.trendline import analyze_trendlines
from md_fixtures import make_settings
from notify_fixtures import CHAT_A, FAKE_TOKEN, LIVE_SIM, REPO_TG, FakeTelegramTransport
from risk_fixtures import REPO_CONFIG, ZERO_FEES
from signal_fixtures import LEVERAGE, REPO_SIGNAL, SIM_SIGNAL
from swing_fixtures import make_series, make_spec
from trendline_fixtures import SETTINGS as TL_SETTINGS

pytestmark = pytest.mark.usefixtures("no_network")

CASE = scenario_e()
H4_CASE = h4_case()
H4_RUN = H4_CASE.run()
SPEC = make_spec(tick_size=CASE.tick, symbol=CASE.symbol)
FULL_H1 = series_with_spread(CASE, SPREAD_POINTS).frame
FULL_H4 = H4_CASE.series().frame
MISSING = missing_hours_checker(make_settings())  # hand broker schedule of the fixtures
BAR51 = CASE.close_time(51)
QUOTE_AT = BAR51 + pd.Timedelta(minutes=5)


class Clock:
    def __init__(self, t: pd.Timestamp) -> None:
        self.t = t

    def __call__(self) -> pd.Timestamp:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t = self.t + pd.Timedelta(seconds=seconds)


def closed(
    frame: pd.DataFrame, tf: Timeframe, now: pd.Timestamp, lag_bars: int = 0
) -> pd.DataFrame:
    work = frame[frame.index + tf.duration <= now]
    return work.iloc[: len(work) - lag_bars] if lag_bars else work


class Feed:
    """Bars closed at ``now`` (optionally lagging) + one hand quote (TEST DATA ONLY)."""

    def __init__(self, bid: float = 97.8, *, lag_bars: int = 0, status=QuoteStatus.VALID) -> None:  # noqa: ANN001
        self.bid, self.lag_bars, self.status = bid, lag_bars, status
        self.quote_time = QUOTE_AT
        self.fail: Exception | None = None

    def series(self, now: pd.Timestamp):  # noqa: ANN201
        if self.fail is not None:
            raise self.fail
        h1 = closed(FULL_H1, Timeframe.H1, now, self.lag_bars)
        h4 = closed(FULL_H4, Timeframe.H4, now)
        return (
            make_series(h1, "H1", as_of=now, symbol=CASE.symbol),
            make_series(h4, "H4", as_of=now, symbol=CASE.symbol),
        )

    def quote(self, now: pd.Timestamp) -> MarketQuote:
        if self.fail is not None:
            raise self.fail
        return MarketQuote(
            symbol=CASE.symbol,
            status=self.status,
            received_at=self.quote_time,
            bid=self.bid,
            ask=self.bid + 0.30,
            quote_time=self.quote_time,
            point=0.01,
        )


def analyzer(parity: bool):  # noqa: ANN201
    def analyze(h1, h4) -> AnalysisLayers:  # noqa: ANN001
        case = CASE.truncated(len(h1.frame))
        swing = case.swing(h1)
        dow = analyze_dow(h1, swing, settings=UPDATED, swing_settings=case.swing_settings)
        tl = analyze_trendlines(h1, swing, dow, settings=TL_SETTINGS)
        res = analyze_entries(h1, swing, dow, tl, H4_RUN, SPEC, settings=ENTRY_SETTINGS)
        if parity:  # simulation of the future SWING-017 gate (TEST ONLY)
            res = dataclasses.replace(res, atr_parity_status="PASSED")
        return AnalysisLayers(h1, h4, dow, res, SPEC)

    return analyze


def runner(
    tmp_path,
    feed: Feed,
    clock: Clock,
    *,
    sim: bool = True,
    notifier=None,
    store=None,
    tolerance: float = 0.0,
):  # noqa: ANN001, ANN201
    return PaperRunner(
        symbol=CASE.symbol,
        fetch_series=feed.series,
        fetch_quote=feed.quote,
        analyze=analyzer(parity=sim),
        missing_hours=MISSING,
        risk_settings=ZERO_FEES if sim else REPO_CONFIG,
        signal_settings=SIM_SIGNAL if sim else REPO_SIGNAL,
        leverage_settings=LEVERAGE,
        signal_store=store or SignalStore(tmp_path / "signals"),
        notifier=notifier,
        clock=clock,
        quote_clock_tolerance_seconds=tolerance,
    )


def notifier(tmp_path, clock: Clock, transport: FakeTelegramTransport) -> NotificationService:  # noqa: ANN001
    return NotificationService(
        settings=LIVE_SIM,
        spec=SPEC,
        transport=transport,
        destinations=(CHAT_A,),
        store=DeliveryStore(tmp_path / "signals"),
        clock=clock,
        secrets=(FAKE_TOKEN,),
    )


def test_ready_signal_is_decided_once_and_sent_once_across_polls_and_restart(tmp_path):
    """SIGNAL-001/002/005, TG-11: polling and a restart give no second decision or message."""
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    feed, fake = Feed(), FakeTelegramTransport()
    r = runner(tmp_path, feed, clock, notifier=notifier(tmp_path, clock, fake))
    assert r.sending_enabled
    first = r.run_cycle()
    assert first.status is CycleStatus.OK and first.reanalysed
    assert first.state_as_of == BAR51 and first.last_h1_close == BAR51
    (d,) = first.decisions
    assert d.is_new and d.outcome == SignalOutcome.READY.value and d.deliverable
    assert first.notifications_sent == 1 and len(fake.calls) == 1
    s = r.ledger.decisions[0].signal  # Entry band, SL / TP, R:R, leverage of the plan
    assert s.side.value == "BUY" and s.entry_low <= 97.8 + 0.30 <= s.entry_high  # Ask in band
    assert s.sl_price < s.entry_low < s.entry_high < s.tp_price and s.rr > 0
    assert s.structure_as_of == BAR51 and s.touched_at == QUOTE_AT
    worst = s.entry_high  # SIGNAL-006 / LEV-002: worst-case BUY entry and the rounded SL
    expected = LEVERAGE.target_loss_usdt / (LEVERAGE.margin_usdt * (worst - s.sl_price) / worst)
    assert s.leverage.entry_price == worst
    assert s.leverage.leverage_theoretical == pytest.approx(expected, rel=1e-9)
    for _ in range(3):  # polling the same quote
        clock.advance(3)
        again = r.run_cycle()
        assert again.status is CycleStatus.OK and not again.reanalysed
        assert again.touches == 0 and again.decisions == () and again.notification_calls == 0
    # restart: both stores reloaded, nothing decided or sent a second time
    fake2 = FakeTelegramTransport()
    r2 = runner(tmp_path, feed, clock, notifier=notifier(tmp_path, clock, fake2))
    assert len(r2.ledger.decisions) == 1
    assert r2.recover() == (0, 0)
    after = r2.run_cycle()
    assert after.touches == 0 and after.decisions == () and fake2.calls == []
    assert len(list(SignalStore(tmp_path / "signals").read_log())) == 1


def test_restart_delivers_a_stored_ready_decision_that_was_not_sent(tmp_path):
    """TG-11 / Q-110: a READY recorded before a crash is delivered once after the restart."""
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    feed = Feed()
    assert runner(tmp_path, feed, clock).run_cycle().decisions[0].deliverable  # record only
    clock.advance(10)
    fake = FakeTelegramTransport()
    r2 = runner(tmp_path, feed, clock, notifier=notifier(tmp_path, clock, fake))
    assert r2.recover() == (1, 1)
    assert r2.run_cycle().notification_calls == 0 and len(fake.calls) == 1


def test_repository_configuration_records_decisions_and_never_delivers(tmp_path):
    """Fail closed: parity UNVERIFIED, telegram disabled (fees Q-108, quote age / deadline set)."""
    assert REPO_TG.enabled is False and REPO_TG.max_delay_seconds == 120.0
    assert load_risk_settings().cost_model_complete
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    disabled = build_notification_service(
        settings=REPO_TG, spec=SPEC, store=DeliveryStore(tmp_path / "signals"), environ={}
    )
    r = runner(tmp_path, Feed(), clock, sim=False, notifier=disabled)
    assert not r.sending_enabled
    report = r.run_cycle()
    (d,) = report.decisions
    assert d.outcome == SignalOutcome.BLOCKED.value and not d.deliverable
    assert "atr_parity_unverified" in d.gate_reasons
    assert "cost_model_incomplete" not in d.risk_reasons
    assert report.notification_calls == 0 and r.ledger.ready() == ()
    assert not (tmp_path / "signals" / "telegram_deliveries.json").exists()


def test_quote_after_an_unreceived_h1_close_consumes_no_zone(tmp_path):
    """ENTRY-007 / RISK-008 / SIGNAL-002: the H1 bar 52 closed but is not delivered yet ->
    nothing is evaluated (no zone consumed on a stale state); once it arrives, the touch is
    decided on the state of bar 52."""
    feed = Feed(lag_bars=1)
    feed.quote_time = CASE.close_time(52) + pd.Timedelta(minutes=5)
    clock = Clock(feed.quote_time + pd.Timedelta(seconds=2))
    r = runner(tmp_path, feed, clock)
    late = r.run_cycle()
    assert late.status is CycleStatus.STATE_NOT_CURRENT
    assert late.reasons == ("h1_bar_not_received",) and late.state_as_of == BAR51
    assert r.ledger.decisions == () and not (tmp_path / "signals" / "signal_ledger.json").exists()
    feed.lag_bars = 0
    clock.advance(2)
    ok = r.run_cycle()
    assert ok.status is CycleStatus.OK and ok.state_as_of == CASE.close_time(52)
    assert len(ok.decisions) == 1 and ok.decisions[0].is_new


def test_quote_within_the_forming_bar_is_evaluated(tmp_path):
    """The quote 5 min after the close of bar 51 is read on the bar 51 state (not stale)."""
    assert MISSING(BAR51, QUOTE_AT) == 0
    assert MISSING(BAR51, CASE.close_time(52) + pd.Timedelta(minutes=5)) > 0


@pytest.mark.parametrize("status", [QuoteStatus.FRESHNESS_UNKNOWN, QuoteStatus.STALE])
def test_unusable_quote_consumes_nothing(tmp_path, status):
    """Q-074: a quote that is not VALID never produces a touch."""
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    r = runner(tmp_path, Feed(status=status), clock)
    report = r.run_cycle()
    assert report.status is CycleStatus.QUOTE_UNUSABLE and report.decisions == ()
    assert r.ledger.decisions == ()


@pytest.mark.parametrize("error", [MarketDataError("terminal lost"), ConnectionError("down")])
def test_market_data_failure_fails_closed(tmp_path, error):
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    feed = Feed()
    feed.fail = error
    r = runner(tmp_path, feed, clock)
    report = r.run_cycle()
    assert report.status is CycleStatus.DATA_UNAVAILABLE and report.decisions == ()
    feed.fail = None
    assert r.run_cycle().decisions[0].is_new  # recovers on the next poll


def test_series_claiming_a_later_close_than_the_read_time_is_refused(tmp_path):
    """ENG-22: only bars closed when they were read; a series ``as_of`` in the future blocks."""
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    feed = Feed()
    future = clock.t + pd.Timedelta(hours=1)
    feed.series = lambda now: Feed.series(feed, future)  # type: ignore[method-assign]
    r = runner(tmp_path, feed, clock)
    report = r.run_cycle()
    assert report.status is CycleStatus.DATA_UNAVAILABLE
    assert report.reasons == ("series_as_of_in_future",) and r.ledger.decisions == ()


class FailingStore(SignalStore):
    def __init__(self, directory, failures: int) -> None:  # noqa: ANN001
        super().__init__(directory)
        self.failures = failures

    def record(self, processing) -> None:  # noqa: ANN001
        if self.failures:
            self.failures -= 1
            raise OSError("disk full")
        super().record(processing)


def test_failed_store_write_decides_nothing_and_the_touch_is_retried(tmp_path):
    """SIGNAL-005 (review R3 of #16): persist before adopt - a failed write consumes nothing."""
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    store = FailingStore(tmp_path / "signals", failures=1)
    r = runner(tmp_path, Feed(), clock, store=store)
    failed = r.run_cycle()
    assert failed.status is CycleStatus.STORE_ERROR and failed.reasons == ("OSError",)
    assert r.ledger.decisions == ()
    clock.advance(2)
    ok = r.run_cycle()
    assert ok.status is CycleStatus.OK and ok.decisions[0].is_new
    assert len(store.load(CASE.symbol, SIM_SIGNAL.ledger_hash).decisions) == 1


def test_tampered_ledger_refuses_to_start(tmp_path):
    store = SignalStore(tmp_path / "signals")
    store.ledger_path.parent.mkdir(parents=True, exist_ok=True)
    store.ledger_path.write_text("[1, 2", encoding="utf-8")
    with pytest.raises(SignalStoreError):
        runner(tmp_path, Feed(), Clock(QUOTE_AT), store=store)


def test_runner_lock_is_exclusive_and_released(tmp_path):
    """One writer process per store directory (SIGNAL-005)."""
    with RunnerLock(tmp_path), pytest.raises(RunnerLockError):
        RunnerLock(tmp_path).acquire()
    with RunnerLock(tmp_path):
        pass


def test_market_data_fetchers_serve_closed_bars_only():
    """ENG-22 through the real ``MarketDataService``: the forming bar is never analysed."""
    from swing_fixtures import formula_rows, frame_from_rows, h1_weeks, h4_weeks

    h1 = frame_from_rows(h1_weeks(2), formula_rows(220))
    h4_times = h4_weeks(2)
    h4 = frame_from_rows(h4_times, formula_rows(len(h4_times), amplitude=25.0, base=1990.0))
    now = h1.index[150] + pd.Timedelta(minutes=30)  # bar 150 is forming
    source = ReplayMarketDataSource("XAUUSD", {"H1": h1, "H4": h4}, now=now, specification=SPEC)
    svc = MarketDataService(source, make_settings(), now=lambda: now, sleep=lambda s: None)
    svc.connect()
    fetch_series, fetch_quote = market_data_fetchers(
        svc, h1_start=h1.index[0], h4_start=h4.index[0]
    )
    s1, s4 = fetch_series(now)
    assert s1.frame.index[-1] == h1.index[149]
    assert (s1.frame.index + Timeframe.H1.duration <= now).all()
    assert (s4.frame.index + Timeframe.H4.duration <= now).all()
    assert fetch_quote(now).symbol == "XAUUSD"


# -- Prompt #22: end-to-end with the real Swing detector (replay feed, no hand pivots) -------


class _TickReplay(ReplayMarketDataSource):
    """Quote = open of the H1 bar forming at ``now``, stamped open + 1 min (TEST DATA ONLY)."""

    def latest_tick(self, symbol):  # noqa: ANN001, ANN201
        from gold_forecast.market_data.models import RawTick

        self.resolve_symbol(symbol)
        frame = self.frames[Timeframe.H1]
        t = self.now.floor("h")
        if t not in frame.index or self.now < t + pd.Timedelta(minutes=1):
            return None
        row = frame.loc[t]
        return RawTick(
            bid=float(row["open"]),
            ask=float(row["open"]) + 0.30,
            time_utc=t + pd.Timedelta(minutes=1),
        )


def _trend_rows(n: int, amplitude: float, drift: float, base: float, period: float) -> list:
    """Deterministic rising waves (sine + drift); valid OHLC by construction (TEST DATA ONLY,
    not market-like): Dow UP on H1 and H4, so Entry zones and touches exist."""
    import numpy as np

    i = np.arange(n)
    close = base + amplitude * np.sin(i / period) + drift * i
    open_ = np.concatenate([[base], close[:-1]])
    high = np.maximum(open_, close) + 0.6 + (i % 4) * 0.2
    low = np.minimum(open_, close) - 0.5 - (i % 3) * 0.25
    return [tuple(map(float, r)) for r in zip(open_, high, low, close, strict=True)]


def _e2e(tmp_path, steps: int, restart_every: int | None):  # noqa: ANN001, ANN202
    from gold_forecast.runtime import LivePipelineConfig, analyze_live
    from swing_fixtures import GAP_POLICY, frame_from_rows, h1_weeks, h4_weeks
    from swing_fixtures import provision as provision_manifest

    t1, t4 = h1_weeks(3), h4_weeks(6)
    h1 = frame_from_rows(t1, _trend_rows(len(t1), 15.0, 0.3, 2000.0, 6.0)).iloc[:270]
    h4 = frame_from_rows(t4, _trend_rows(len(t4), 25.0, 1.0, 1990.0, 4.0))
    spec = make_spec()
    first = len(h1) - steps
    box = {"t": h1.index[first]}
    source = _TickReplay("XAUUSD", {"H1": h1, "H4": h4}, now=box["t"], specification=spec)
    svc = MarketDataService(source, make_settings(), now=lambda: box["t"], sleep=lambda s: None)
    svc.connect()
    s1 = svc.get_historical_candles("H1", h1.index[0], now=box["t"])
    s4 = svc.get_historical_candles("H4", h4.index[0], now=box["t"])
    swing, m1 = provision_manifest(s1, warmup=20, spec=spec)
    _, m4 = provision_manifest(s4, warmup=20, spec=spec)
    config = LivePipelineConfig(
        spec=spec,
        h1_manifest=m1,
        h4_manifest=m4,
        swing_settings=swing,
        gap_policy=GAP_POLICY,
        dow_settings=UPDATED,
        trendline_settings=TL_SETTINGS,
        entry_settings=ENTRY_SETTINGS,
    )
    fetch_series, fetch_quote = market_data_fetchers(
        svc, h1_start=h1.index[0], h4_start=h4.index[0]
    )
    served: list[tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp]] = []

    def series(now):  # noqa: ANN001, ANN202
        a, b = fetch_series(now)
        served.append((now, a.frame.index[-1] + Timeframe.H1.duration, b.frame.index[-1]))
        return a, b

    def make():  # noqa: ANN202
        return PaperRunner(
            symbol="XAUUSD",
            fetch_series=series,
            fetch_quote=fetch_quote,
            analyze=lambda a, b: analyze_live(a, b, config),
            missing_hours=MISSING,
            risk_settings=ZERO_FEES,
            signal_settings=SIM_SIGNAL,
            leverage_settings=LEVERAGE,
            signal_store=SignalStore(tmp_path),
            clock=lambda: box["t"],
        )

    r, reports = make(), []
    for k, t in enumerate(h1.index[first:]):
        if restart_every and k and k % restart_every == 0:
            r = make()
        for sec in (62, 64):  # two polls of the same quote
            box["t"] = t + pd.Timedelta(seconds=sec)
            source.set_now(box["t"])
            reports.append(r.run_cycle())
    return r.ledger, reports, served


def test_e2e_live_engines_closed_bars_restart_and_no_duplicates(tmp_path):
    """Market Data -> Swing (LIVE, real detector) -> Dow -> Trendline -> Entry -> Risk ->
    Signal, polled twice per bar: only closed bars are analysed (ENG-22), every decision is
    read on the latest H1 bar closed before its quote (ENTRY-007), no decision surfaces twice
    (SIGNAL-001/002) and restarting every 7 bars gives the identical ledger (SIGNAL-005)."""
    ledger, reports, served = _e2e(tmp_path / "a", 30, None)
    restarted, _, _ = _e2e(tmp_path / "b", 30, 7)
    assert {r.status for r in reports} == {CycleStatus.OK}
    assert all(
        h1_close <= now and h4_open + pd.Timedelta(hours=4) <= now
        for now, h1_close, h4_open in served
    )
    seen = [d.decision_id for r in reports for d in r.decisions]
    assert len(seen) == len(set(seen)) == len(ledger.decisions) > 0
    assert all(d.is_new for r in reports for d in r.decisions)
    for d in ledger.decisions:
        assert d.structure_as_of == d.observed_at.floor("h")  # bar closed at the quote's hour
        assert d.observed_at <= d.processed_at <= d.observed_at + pd.Timedelta(seconds=30)
    assert [d.to_dict() for d in restarted.decisions] == [d.to_dict() for d in ledger.decisions]


class TickingClock(Clock):
    """Edge clock advancing ``step`` seconds per reading (started, fetched, guard, processed)."""

    def __init__(self, t: pd.Timestamp, step: float) -> None:
        super().__init__(t)
        self.step = pd.Timedelta(seconds=step)

    def __call__(self) -> pd.Timestamp:
        now = self.t
        self.t = self.t + self.step
        return now


def test_venue_clock_slightly_ahead_is_within_the_skew_tolerance(tmp_path):
    """Live run 2026-12-05: the Binance quote time (.311) was later than the edge-clock series
    read (.266) -> every such cycle was skipped. Within the connect skew limit it is compared
    with tolerance; without tolerance the old refusal stays."""
    start = QUOTE_AT - pd.Timedelta(seconds=0.5)  # series read 0.1 s before the quote time
    strict = runner(tmp_path / "strict", Feed(), TickingClock(start, 0.4))
    skipped = strict.run_cycle()
    assert skipped.status is CycleStatus.STATE_NOT_CURRENT
    assert skipped.reasons == ("quote_after_observed_bars",) and strict.ledger.decisions == ()
    r = runner(tmp_path / "tol", Feed(), TickingClock(start, 0.4), tolerance=5.0)
    ok = r.run_cycle()
    assert ok.status is CycleStatus.OK and ok.state_as_of == BAR51
    (d,) = r.ledger.decisions
    assert d.observed_at == QUOTE_AT and d.processed_at >= d.observed_at


def test_skew_tolerance_never_reads_a_state_before_an_unreceived_bar_close(tmp_path):
    """ENTRY-007 / SIGNAL-002: the quote (venue clock) is just after the close of bar 52 but
    the edge-clock read was just before it -> the bar is missing, nothing is consumed."""
    feed = Feed()
    feed.quote_time = CASE.close_time(52) + pd.Timedelta(seconds=0.3)
    clock = TickingClock(CASE.close_time(52) - pd.Timedelta(seconds=0.5), 0.4)
    r = runner(tmp_path, feed, clock, tolerance=5.0)
    late = r.run_cycle()
    assert late.status is CycleStatus.STATE_NOT_CURRENT
    assert late.reasons == ("h1_bar_not_received",) and late.state_as_of == BAR51
    assert r.ledger.decisions == () and not (tmp_path / "signals" / "signal_ledger.json").exists()


def test_skew_beyond_the_tolerance_is_still_refused(tmp_path):
    clock = TickingClock(QUOTE_AT - pd.Timedelta(seconds=0.5), 0.2)  # read 0.3 s before
    r = runner(tmp_path, Feed(), clock, tolerance=0.1)
    report = r.run_cycle()
    assert report.reasons == ("quote_after_observed_bars",) and r.ledger.decisions == ()


def test_quote_after_the_processing_clock_consumes_no_zone(tmp_path):
    """SIGNAL-004 stores a touch observed after ``processed_at`` as BLOCKED
    observation_after_processing, which would consume the zone (SIGNAL-002) on a clock skew:
    the cycle is skipped instead and the same touch is decided once the edge clock is past it."""
    clock = Clock(QUOTE_AT - pd.Timedelta(seconds=1))
    r = runner(tmp_path, Feed(), clock, tolerance=5.0)
    skipped = r.run_cycle()
    assert skipped.status is CycleStatus.STATE_NOT_CURRENT
    assert skipped.reasons == ("quote_after_processing_clock",) and skipped.touches == 0
    assert r.ledger.decisions == () and not (tmp_path / "signals" / "signal_ledger.json").exists()
    clock.advance(2)
    ok = r.run_cycle()
    assert ok.status is CycleStatus.OK
    (d,) = ok.decisions
    assert d.is_new and d.outcome == SignalOutcome.READY.value
    assert "observation_after_processing" not in d.gate_reasons


@pytest.mark.parametrize("bad", [-0.1, 60, float("nan"), True, "5"])
def test_quote_clock_tolerance_is_validated(tmp_path, bad):  # noqa: ANN001
    with pytest.raises(ValueError, match="quote_clock_tolerance_seconds"):
        runner(tmp_path, Feed(), Clock(QUOTE_AT), tolerance=bad)
