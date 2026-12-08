"""Unit, causality, formatting, and live-runner tests for Sweep_Liquidity_v1 (DEC-STRAT-009)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from gold_forecast.market_data.binance import BINANCE_USDM_SERVER
from gold_forecast.market_data.models import PriceSource, RawTick, SymbolSpecification, Timeframe
from gold_forecast.notify.models import SendOutcome, SendResult
from gold_forecast.notify.settings import TelegramCredentials, load_telegram_settings
from gold_forecast.runtime.sweep_v1_live import (
    SweepV1BotRunner,
    SweepV1Notifier,
    SweepV1Store,
    format_sweep_v1_message,
)
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.sweep_v1 import (
    SweepV1ConfigError,
    SweepV1Settings,
    analyze_sweep_v1,
    load_sweep_v1_settings,
)
from gold_forecast.strategy.trendline.filters import Side


def _spec(symbol: str = "BTCUSDT", tick: float = 0.1) -> SymbolSpecification:
    return SymbolSpecification(
        symbol=symbol,
        broker_server=BINANCE_USDM_SERVER,
        digits=1,
        point=tick,
        trade_tick_size=tick,
        price_source=PriceSource.LAST,
        retrieved_at=pd.Timestamp("2026-12-08T00:00:00Z"),
        quantity_step=0.001,
        contract_type="PERPETUAL",
    )


def _synthetic_h4(n_bars: int = 500, seed: int = 13) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n_bars, freq="4h", tz="UTC")
    t = np.arange(n_bars, dtype=np.float64)
    wave = 1000.0 + 90.0 * np.sin(t / 35.0) + 25.0 * np.sin(t / 9.0) + rng.normal(0.0, 4.0, n_bars)
    opens = np.r_[wave[0], wave[:-1]]
    closes = wave
    highs = np.maximum(opens, closes) + np.abs(rng.normal(6.0, 3.0, n_bars))
    lows = np.minimum(opens, closes) - np.abs(rng.normal(6.0, 3.0, n_bars))
    vols = np.abs(rng.normal(500.0, 150.0, n_bars)) + 100.0
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols},
        index=idx,
    )


def _make_buy_sweep_frame() -> pd.DataFrame:
    """Deterministic H4 series whose very last closed bar confirms a 10-day BUY liquidity sweep."""
    n = 260
    idx = pd.date_range("2026-01-01", periods=n, freq="4h", tz="UTC")
    base = np.full(n, 100.0, dtype=np.float64)
    opens = base.copy()
    closes = base.copy()
    highs = base + 1.0
    lows = base - 1.0
    # Prior 60-bar low sits cleanly at 99.0; bar n-2 sweeps below 99.0 to 97.5
    opens[n - 2], highs[n - 2], lows[n - 2], closes[n - 2] = 99.6, 99.8, 97.5, 98.4
    # Bar n-1 closes strictly above sweep_level (99.0) and sweep bar body_high (99.6) with bull body
    opens[n - 1], highs[n - 1], lows[n - 1], closes[n - 1] = 98.5, 100.6, 98.3, 100.2
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": np.full(n, 100.0)},
        index=idx,
    )


def _make_sell_sweep_frame(*, below_ema200: bool) -> pd.DataFrame:
    """Deterministic H4 series whose last bar confirms a 10-day SELL sweep above or below EMA200."""
    n = 260
    idx = pd.date_range("2026-01-01", periods=n, freq="4h", tz="UTC")
    trend_base = np.linspace(150.0, 100.0, n) if below_ema200 else np.linspace(60.0, 100.0, n)
    # Flatten last 70 bars around 100 so 60-bar high is 101.0 while EMA200 stays far above/below
    trend_base[-70:] = 100.0
    opens = trend_base.copy()
    closes = trend_base.copy()
    highs = trend_base + 1.0
    lows = trend_base - 1.0
    opens[n - 2], highs[n - 2], lows[n - 2], closes[n - 2] = 100.4, 102.5, 100.2, 101.6
    opens[n - 1], highs[n - 1], lows[n - 1], closes[n - 1] = 101.5, 101.7, 99.5, 99.8
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": np.full(n, 100.0)},
        index=idx,
    )


class _FakeSource:
    def __init__(self, frame: pd.DataFrame, spec: SymbolSpecification, tick: RawTick) -> None:
        self.frame = frame
        self.spec = spec
        self.tick = tick

    def symbol_specification(self, symbol: str, now) -> SymbolSpecification:  # noqa: ANN001, ARG002
        return self.spec

    def fetch_latest(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:  # noqa: ARG002
        return self.frame.iloc[-count:]

    def latest_tick(self, symbol: str) -> RawTick:  # noqa: ARG002
        return self.tick


class _FakeTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send_message(self, chat_id: str, text: str) -> SendResult:
        self.sent.append((chat_id, text))
        return SendResult(SendOutcome.DELIVERED, message_id=len(self.sent), http_status=200)


def test_load_locked_sweep_v1_settings_and_reject_tampering() -> None:
    cfg = load_sweep_v1_settings()
    assert cfg.timeframe is Timeframe.H4
    assert cfg.lookback_bars == 60
    assert cfg.target_net_rr == 4.0
    assert len(cfg.symbols) == 10
    assert "BTCUSDT" in cfg.symbols

    with pytest.raises(SweepV1ConfigError):
        SweepV1Settings(timeframe=Timeframe.H1)
    with pytest.raises(SweepV1ConfigError):
        SweepV1Settings(lookback_bars=30)
    with pytest.raises(SweepV1ConfigError):
        SweepV1Settings(short_below_ema_only=False)


def test_sweep_v1_strict_causality_no_lookahead() -> None:
    """Truncating future H4 bars at cutoff T must never change historical signals <= T."""
    full = _synthetic_h4(520, seed=41)
    cutoff = full.index[360]
    trunc = full[full.index < cutoff]
    sw = load_sweep_v1_settings()
    rk = load_risk_settings()
    lv = load_leverage_settings()
    sp = _spec("BTCUSDT", 0.1)

    r_full = analyze_sweep_v1(full, sp, settings=sw, risk_settings=rk, leverage_settings=lv)
    r_trunc = analyze_sweep_v1(trunc, sp, settings=sw, risk_settings=rk, leverage_settings=lv)

    exp = [
        (s.signal_id, s.side, s.entry_price, s.sl_price, s.tp_price)
        for s in r_full.signals
        if s.confirm_close_time < cutoff
    ]
    obs = [
        (s.signal_id, s.side, s.entry_price, s.sl_price, s.tp_price)
        for s in r_trunc.signals
        if s.confirm_close_time < cutoff
    ]
    assert obs == exp


def test_asymmetric_sell_ema200_filter_and_net_4r_bounds() -> None:
    sw = load_sweep_v1_settings()
    rk = load_risk_settings()
    lv = load_leverage_settings()
    sp = _spec("ETHUSDT", 0.01)

    # SELL below EMA200 triggers with exact net RR >= 4.0 and SL <= 5%
    f_bear = _make_sell_sweep_frame(below_ema200=True)
    r_bear = analyze_sweep_v1(f_bear, sp, settings=sw, risk_settings=rk, leverage_settings=lv)
    assert len(r_bear.signals) == 1
    sig = r_bear.signals[0]
    assert sig.side is Side.SELL
    assert sig.rr_net >= 4.0
    assert (sig.sl_price - sig.entry_price) / sig.entry_price <= 0.05 + 0.001
    msg = format_sweep_v1_message(sig)
    assert "#ETHUSDT | H4" in msg
    assert "🔴 SELL ▼" in msg
    assert "⚖️R:R: 1:4" in msg

    # SELL above EMA200 is strictly blocked (SLV1-004)
    f_bull = _make_sell_sweep_frame(below_ema200=False)
    r_bull = analyze_sweep_v1(f_bull, sp, settings=sw, risk_settings=rk, leverage_settings=lv)
    assert len(r_bull.signals) == 0

    # Missing fees fails closed (RISK-014)
    rk_nofee = replace(rk, fees=None)
    r_nofee = analyze_sweep_v1(
        f_bear, sp, settings=sw, risk_settings=rk_nofee, leverage_settings=lv
    )
    assert len(r_nofee.signals) == 0


def test_live_runner_delivers_fresh_dedups_and_blocks_stale(tmp_path: Path) -> None:
    """Live runner sends fresh H4 signal once, blocks stale signals, and persists across restart."""
    frame = _make_buy_sweep_frame()
    # Add a forming bar at the end that must be ignored by closed-candle policy (ENG-22)
    forming_time = frame.index[-1] + pd.Timedelta(hours=4)
    forming_row = pd.DataFrame(
        {"open": [100.2], "high": [101.0], "low": [99.9], "close": [100.5], "volume": [10.0]},
        index=pd.DatetimeIndex([forming_time]),
    )
    frame_with_forming = pd.concat([frame, forming_row])
    confirm_close = frame.index[-1] + pd.Timedelta(hours=4)

    sp = _spec("BTCUSDT", 0.1)
    sw = load_sweep_v1_settings()
    rk = load_risk_settings()
    lv = load_leverage_settings()
    tick = RawTick(bid=100.1, ask=100.2, time_utc=confirm_close + pd.Timedelta(seconds=10))
    src = _FakeSource(frame_with_forming, sp, tick)
    transport = _FakeTransport()
    tg_enabled = replace(load_telegram_settings(), enabled=True)
    fake_token = "123456:fake_token_abcdefghijklmnopqrstuvwxyz1234"
    notifier = SweepV1Notifier(
        settings=tg_enabled,
        credentials=TelegramCredentials(token=fake_token, chat_ids=("999",)),
        transport=transport,
    )
    store = SweepV1Store(tmp_path / "signals")
    hb = tmp_path / "runtime" / "bot_status.json"

    # 1) Fresh clock (30 seconds after H4 close) -> delivered once
    runner = SweepV1BotRunner(
        source=src,  # type: ignore[arg-type]
        settings=sw,
        risk_settings=rk,
        leverage_settings=lv,
        store=store,
        notifier=notifier,
        clock=lambda: confirm_close + pd.Timedelta(seconds=30),
        heartbeat_path=hb,
    )
    rep1 = runner.run_cycle(symbols=("BTCUSDT",))
    assert rep1[0].status == "SIGNAL_SENT"
    assert len(transport.sent) == 1
    assert "#BTCUSDT | H4" in transport.sent[0][1]
    assert "🟢 BUY ▲" in transport.sent[0][1]
    assert hb.is_file()

    # 2) Restart runner with same store -> active open signal prevents duplicate send
    runner2 = SweepV1BotRunner(
        source=src,  # type: ignore[arg-type]
        settings=sw,
        risk_settings=rk,
        leverage_settings=lv,
        store=SweepV1Store(tmp_path / "signals"),
        notifier=notifier,
        clock=lambda: confirm_close + pd.Timedelta(seconds=90),
    )
    rep2 = runner2.run_cycle(symbols=("BTCUSDT",))
    assert rep2[0].status == "ACTIVE_SKIPPED"
    assert len(transport.sent) == 1

    # 3) Fresh store but stale clock (30 minutes after H4 close > 900s limit) -> NEVER sent
    stale_transport = _FakeTransport()
    stale_runner = SweepV1BotRunner(
        source=src,  # type: ignore[arg-type]
        settings=sw,
        risk_settings=rk,
        leverage_settings=lv,
        store=SweepV1Store(tmp_path / "stale_signals"),
        notifier=SweepV1Notifier(
            settings=tg_enabled,
            credentials=TelegramCredentials(token=fake_token, chat_ids=("999",)),
            transport=stale_transport,
        ),
        clock=lambda: confirm_close + pd.Timedelta(minutes=30),
    )
    rep_stale = stale_runner.run_cycle(symbols=("BTCUSDT",))
    assert rep_stale[0].status == "SIGNAL_STALE"
    assert len(stale_transport.sent) == 0
