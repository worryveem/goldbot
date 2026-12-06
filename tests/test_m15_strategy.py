"""M15 as a second, independent execution timeframe (owner decision DEC-M15-001).

The same LOCKED Swing / Dow / Trendline / Entry / Risk / Signal rules and bar counts run on M15
bars, with no H1 / H4 state: the "direction" Dow of an M15 run is the M15 Dow itself. The hand
scenario E (``entry_fixtures``) is replayed on an M15 grid: with H4 UP over the whole H1 case,
the M15 run must give exactly the same candidates (bar indexes, zones) as the H1 run - the
methodology is unchanged, only the bar length differs. H1 / H4 behaviour stays as it was (the
H1 settings hashes are pinned). Telegram shows ``SYMBOL | TF | SIDE`` (TG-03 amended). The
Telegram transport is a fake (``no_network``); nothing is sent anywhere.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from dow_fixtures import UPDATED
from entry_fixtures import SETTINGS as H1_ENTRY
from entry_fixtures import SPREAD_POINTS, entry_run, h4_case, scenario_e, series_with_spread
from gold_forecast.market_data import binance as binance_module
from gold_forecast.market_data.models import (
    EXECUTION_TIMEFRAMES,
    MarketQuote,
    QuoteStatus,
    Timeframe,
    direction_timeframe_for,
)
from gold_forecast.notify import DeliveryStore, NotificationService, format_signal_message
from gold_forecast.runtime import (
    AnalysisLayers,
    CycleStatus,
    PaperRunner,
    analyze_live,
    market_data_fetchers,
    missing_hours_checker,
)
from gold_forecast.signals import SignalEngine, SignalOutcome, SignalSettings, SignalStore
from gold_forecast.signals.models import signal_id
from gold_forecast.strategy.dow import analyze_dow
from gold_forecast.strategy.entry import EntrySettings, analyze_entries
from gold_forecast.strategy.entry.settings import EntryConfigError
from gold_forecast.strategy.trendline import analyze_trendlines
from gold_forecast.strategy.trendline.filters import timeframe_context
from md_fixtures import make_settings
from notify_fixtures import CHAT_A, FAKE_TOKEN, LIVE_SIM, FakeTelegramTransport
from risk_fixtures import ZERO_FEES, buy_confluence, engine
from signal_fixtures import LEVERAGE, SIM_SIGNAL, parity_passed, soon
from swing_fixtures import make_series, make_spec
from trendline_fixtures import SETTINGS as TL_SETTINGS

pytestmark = pytest.mark.usefixtures("no_network")

M15_ENTRY = H1_ENTRY.for_timeframe(Timeframe.M15)
M15_SIGNAL = SIM_SIGNAL.for_timeframe(Timeframe.M15)
# H1 / H4 unchanged: identity hashes of the repository defaults before DEC-M15-001
H1_ENTRY_HASH = EntrySettings().params_hash
H1_SIGNAL_LEDGER = SIM_SIGNAL.ledger_hash


def m15_run(case=None):  # noqa: ANN001, ANN201
    """Scenario E on M15 bars, its own Dow as the direction run (no H1 / H4 input)."""
    case = case or scenario_e(timeframe="M15")
    series = series_with_spread(case, SPREAD_POINTS)
    swing = case.swing(series)
    dow = analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)
    tl = analyze_trendlines(series, swing, dow, settings=TL_SETTINGS)
    spec = make_spec(tick_size=case.tick, symbol=case.symbol)
    res = analyze_entries(series, swing, dow, tl, dow, spec, settings=M15_ENTRY)
    return case, series, swing, dow, tl, spec, res


def shape(res) -> list[tuple]:  # noqa: ANN001
    """Timeframe-free view of the candidates (what the methodology decides)."""
    return sorted(
        (
            c.side.value,
            c.source.value,
            c.created_bar_index,
            round(c.zone_low, 9),
            round(c.zone_high, 9),
            c.status.value,
        )
        for c in res.candidates
    )


# -- timeframes and settings ------------------------------------------------------------------


def test_m15_is_an_execution_timeframe_with_no_higher_timeframe_filter():
    assert Timeframe.M15.duration == pd.Timedelta(minutes=15)
    assert EXECUTION_TIMEFRAMES == {
        Timeframe.H1: Timeframe.H4,
        Timeframe.M15: Timeframe.M15,
        Timeframe.M30: Timeframe.H1,  # Trendline V1 (DEC-STRAT-008)
    }
    assert direction_timeframe_for("m15") is Timeframe.M15
    assert direction_timeframe_for("H1") is Timeframe.H4
    with pytest.raises(ValueError, match="not an execution timeframe"):
        direction_timeframe_for("H4")
    assert binance_module.INTERVALS[Timeframe.M15] == "15m"


def test_h1_h4_settings_are_unchanged_and_m15_has_its_own_identity():
    assert EntrySettings().timeframe is Timeframe.H1
    assert EntrySettings().direction_timeframe is Timeframe.H4
    assert EntrySettings().for_timeframe("H1") == EntrySettings()
    assert EntrySettings(timeframe="H1", direction_timeframe="H4").params_hash == H1_ENTRY_HASH
    assert M15_ENTRY.timeframe is Timeframe.M15 and M15_ENTRY.direction_timeframe is Timeframe.M15
    assert M15_ENTRY.params_hash != H1_ENTRY_HASH
    # same LOCKED bar counts (DEC-M15-001: bars of the execution timeframe, not converted)
    assert M15_ENTRY.expiry_h1_bars == 12 and M15_ENTRY.atr_period == 14
    assert M15_SIGNAL.ledger_hash != H1_SIGNAL_LEDGER  # one ledger per timeframe
    assert SignalSettings(quote_max_age_seconds=30).for_timeframe("H1") == SIM_SIGNAL


@pytest.mark.parametrize(
    ("timeframe", "direction"),
    [("M15", "H4"), ("M15", "H1"), ("H1", "H1"), ("H1", "M15"), ("H4", "H4"), ("H4", "H1")],
)
def test_only_the_decided_timeframe_pairs_are_accepted(timeframe, direction):
    with pytest.raises(EntryConfigError):
        EntrySettings(timeframe=timeframe, direction_timeframe=direction)
    with pytest.raises(ValueError):
        SignalSettings(quote_max_age_seconds=30, timeframe=timeframe, direction_timeframe=direction)


# -- same methodology on M15, no H1 / H4 state ------------------------------------------------


def test_m15_run_gives_the_same_candidates_as_the_h1_run_with_h4_up():
    """Same rules and bar counts: scenario E on M15 bars = scenario E on H1 bars (H4 UP)."""
    h1 = entry_run(scenario_e(), h4_case())
    _, _, _, _, _, _, m15 = m15_run()
    assert not m15.is_blocked and m15.timeframe is Timeframe.M15
    assert m15.bars_processed == h1.res.bars_processed
    assert shape(m15) == shape(h1.res) and len(m15.candidates) > 0
    assert all(c.timeframe is Timeframe.M15 for c in m15.candidates)
    h1_ids = {c.candidate_id for c in h1.res.candidates}
    assert not h1_ids & {c.candidate_id for c in m15.candidates}  # keyed by timeframe
    # bar counts are M15 bars: the 12-bar expiry lasts 3 hours on M15
    case = scenario_e(timeframe="M15")
    assert case.close_time(12) - case.close_time(0) == pd.Timedelta(hours=3)


def test_m15_does_not_use_the_h1_h4_trend():
    """An H4 DOWN filter removes every H1 BUY candidate; the M15 run never reads H4."""
    h1_against = entry_run(scenario_e(), h4_case(mirrored=True))
    assert h1_against.res.candidates == ()
    _, _, _, dow, tl, _, m15 = m15_run()
    assert len(m15.candidates) > 0
    ctx = timeframe_context(tl, dow, m15.observed_until)
    assert ctx.h4_trend is ctx.h1.dow_trend  # the "direction" Dow is the M15 Dow itself


def test_m15_entry_refuses_any_other_direction_run():
    case, series, swing, dow, tl, spec, _ = m15_run()
    h4 = h4_case().run()
    res = analyze_entries(series, swing, dow, tl, h4, spec, settings=M15_ENTRY)
    assert res.is_blocked and "h4_dow_not_m15:H4" in res.reasons
    other = analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)
    res = analyze_entries(series, swing, dow, tl, other, spec, settings=M15_ENTRY)
    assert res.is_blocked and "direction_dow_not_execution_dow" in res.reasons
    # H1 settings on M15 inputs (or the reverse) block: timeframe states never mix
    res = analyze_entries(series, swing, dow, tl, dow, spec, settings=H1_ENTRY)
    assert res.is_blocked and "series_not_h1:M15" in res.reasons
    h1 = entry_run(scenario_e(), h4_case())
    res = analyze_entries(h1.series, h1.swing, h1.dow, h1.tl, h1.h4, h1.spec, settings=M15_ENTRY)
    assert res.is_blocked and "series_not_m15:H1" in res.reasons


# -- Risk -> Signal -> Telegram on M15 --------------------------------------------------------


def m15_entry_run():  # noqa: ANN201
    """``EntryRun``-like layers of the M15 scenario for the risk / signal fixtures."""
    from entry_fixtures import EntryRun

    case, series, swing, dow, tl, spec, res = m15_run()
    return EntryRun(case, series, swing, dow, tl, dow, spec, res)


def m15_signal_engine(run, ledger=None) -> SignalEngine:  # noqa: ANN001
    res = parity_passed(run)
    return SignalEngine(
        risk_engine=engine(run, ZERO_FEES, entry_run=res),
        entry_run=res,
        settings=M15_SIGNAL,
        leverage_settings=LEVERAGE,
        ledger=ledger,
    )


def test_m15_touch_gives_a_ready_signal_with_the_timeframe_in_telegram():
    run, touch = buy_confluence(m15_entry_run())
    assert touch.timeframe is Timeframe.M15
    processing = m15_signal_engine(run).process(touch, processed_at=soon(touch))
    d = processing.decision
    assert processing.is_new and d.outcome is SignalOutcome.READY and d.deliverable
    assert d.timeframe is Timeframe.M15 and d.signal.timeframe is Timeframe.M15
    assert d.decision_id == signal_id(touch.symbol, Timeframe.M15, touch.zone_id)
    text = format_signal_message(d.signal, tick_size=run.spec.trade_tick_size, settings=LIVE_SIM)
    assert text.splitlines()[0] == f"{touch.symbol} | M15 | BUY"
    assert "H1" not in text and "H4" not in text


def test_h1_and_m15_setups_touched_together_are_two_signals():
    """De-duplication per symbol + timeframe + setup identity (DEC-M15-001)."""
    h1_run, h1_touch = buy_confluence()
    m15_run_, m15_touch = buy_confluence(m15_entry_run())
    h1_engine = SignalEngine(
        risk_engine=engine(h1_run, ZERO_FEES, entry_run=parity_passed(h1_run)),
        entry_run=parity_passed(h1_run),
        settings=SIM_SIGNAL,
        leverage_settings=LEVERAGE,
    )
    m15_engine = m15_signal_engine(m15_run_)
    a = h1_engine.process(h1_touch, processed_at=soon(h1_touch))
    b = m15_engine.process(m15_touch, processed_at=soon(m15_touch))
    assert a.is_new and b.is_new and a.decision.deliverable and b.decision.deliverable
    assert a.decision.decision_id != b.decision.decision_id
    assert a.decision.timeframe is Timeframe.H1 and b.decision.timeframe is Timeframe.M15
    # the same M15 touch again: the stored decision, no second signal
    again = m15_engine.process(m15_touch, processed_at=soon(m15_touch, 5))
    assert not again.is_new and again.decision == b.decision
    # an engine refuses runs of another timeframe (no shared state)
    with pytest.raises(ValueError, match="one engine per execution timeframe"):
        SignalEngine(
            risk_engine=engine(h1_run, ZERO_FEES),
            entry_run=h1_run.res,
            settings=M15_SIGNAL,
            leverage_settings=LEVERAGE,
        )


# -- paper run on M15 -------------------------------------------------------------------------

CASE = scenario_e(timeframe="M15")
SPEC = make_spec(tick_size=CASE.tick, symbol=CASE.symbol)
FULL = series_with_spread(CASE, SPREAD_POINTS).frame
BAR51 = CASE.close_time(51)
QUOTE_AT = BAR51 + pd.Timedelta(minutes=5)
MISSING_M15 = missing_hours_checker(make_settings(), Timeframe.M15)


class Clock:
    def __init__(self, t: pd.Timestamp) -> None:
        self.t = t

    def __call__(self) -> pd.Timestamp:
        return self.t


def fetch_series(now: pd.Timestamp):  # noqa: ANN201
    work = FULL[FULL.index + Timeframe.M15.duration <= now]
    series = make_series(work, "M15", as_of=now, symbol=CASE.symbol)
    return series, series


def fetch_quote(now: pd.Timestamp) -> MarketQuote:
    return MarketQuote(
        symbol=CASE.symbol,
        status=QuoteStatus.VALID,
        received_at=QUOTE_AT,
        bid=97.8,
        ask=98.1,
        quote_time=QUOTE_AT,
        point=0.01,
    )


def analyze(m15, direction) -> AnalysisLayers:  # noqa: ANN001
    assert direction is m15  # one M15 series in both slots
    case = CASE.truncated(len(m15.frame))
    swing = case.swing(m15)
    dow = analyze_dow(m15, swing, settings=UPDATED, swing_settings=case.swing_settings)
    tl = analyze_trendlines(m15, swing, dow, settings=TL_SETTINGS)
    res = analyze_entries(m15, swing, dow, tl, dow, SPEC, settings=M15_ENTRY)
    res = dataclasses.replace(res, atr_parity_status="PASSED")  # simulation (TEST ONLY)
    return AnalysisLayers(m15, direction, dow, res, SPEC)


def test_m15_paper_cycle_records_and_sends_one_signal_with_the_timeframe(tmp_path):
    clock = Clock(QUOTE_AT + pd.Timedelta(seconds=2))
    fake = FakeTelegramTransport()
    store_dir = tmp_path / "signals" / "m15"
    notifier = NotificationService(
        settings=LIVE_SIM,
        spec=SPEC,
        transport=fake,
        destinations=(CHAT_A,),
        store=DeliveryStore(store_dir),
        clock=clock,
        secrets=(FAKE_TOKEN,),
    )
    r = PaperRunner(
        symbol=CASE.symbol,
        fetch_series=fetch_series,
        fetch_quote=fetch_quote,
        analyze=analyze,
        missing_hours=MISSING_M15,
        risk_settings=ZERO_FEES,
        signal_settings=M15_SIGNAL,
        leverage_settings=LEVERAGE,
        signal_store=SignalStore(store_dir),
        notifier=notifier,
        clock=clock,
    )
    report = r.run_cycle()
    assert report.status is CycleStatus.OK and report.state_as_of == BAR51
    assert report.last_h1_close == BAR51  # field = close of the latest execution bar
    (d,) = report.decisions
    assert d.is_new and d.outcome == SignalOutcome.READY.value
    assert len(fake.calls) == 1 and fake.calls[0].text.startswith(f"{CASE.symbol} | M15 | BUY\n")
    again = r.run_cycle()
    assert again.decisions == () and len(fake.calls) == 1
    # a missing M15 bar (quote one bar later, bar 52 not served) skips the cycle
    late = Clock(BAR51 + pd.Timedelta(minutes=20))
    assert MISSING_M15(BAR51, late()) > 0
    assert MISSING_M15(BAR51, BAR51 + pd.Timedelta(minutes=14)) == 0


def test_m15_fetchers_read_only_the_m15_series():
    calls: list[tuple] = []
    series_m15 = make_series(FULL, "M15", as_of=CASE.close_time(len(FULL) - 1), symbol="X")

    class Service:
        def get_latest_closed_candles(self, tf, count, *, now):  # noqa: ANN001, ANN201
            calls.append(("latest", tf, count))

        def get_historical_candles(self, tf, start, *, now):  # noqa: ANN001, ANN201
            calls.append(("history", tf, start))
            return series_m15

        def get_current_quote(self, *, now):  # noqa: ANN001, ANN201
            return None

    start = FULL.index[0]
    fetch, _ = market_data_fetchers(
        Service(), h1_start=start, h4_start=start, timeframe=Timeframe.M15
    )
    a, b = fetch(pd.Timestamp("2026-12-05", tz="UTC"))
    assert a is b is series_m15
    assert calls == [("latest", Timeframe.M15, 1), ("history", Timeframe.M15, start)]


def test_analyze_live_refuses_mixed_timeframes_for_m15():
    m15, _ = fetch_series(QUOTE_AT)
    h4 = make_series(h4_case().series().frame, "H4", symbol=CASE.symbol)
    config = type("Config", (), {"entry_settings": M15_ENTRY})()
    with pytest.raises(ValueError, match="M15 series twice"):
        analyze_live(m15, h4, config)  # type: ignore[arg-type]
