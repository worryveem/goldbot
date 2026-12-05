"""Signal bot - paper run (Context 11): the live pipeline on Binance BTCUSDT, signal-only.

Flow per cycle: quote -> closed H1 / H4 bars from the fixed manifests -> Swing (LIVE) -> Dow ->
Trendline -> Entry -> first touch -> Risk -> Signal (stored under paths.signals_dir) -> optional
Telegram. Data = Binance USDⓈ-M public market data (Q-108): read-only, no API key, no order /
account endpoint exists (ARCH-001...008). MetaTrader 5 is not used.

Telegram is **never** used unless both ``--send`` is given and ``telegram.enabled`` is true in
configs/notify.yaml (default false); otherwise decisions are only recorded. Cadence (owner
decision Q-074): one cycle every ``quote.poll_interval_seconds`` (30 s) of
configs/market_data.yaml until stopped; ``--interval`` overrides it, ``--once`` runs one cycle.

Usage:
    python scripts/12_paper_run.py --check-only            # offline: configs, manifests, store
    python scripts/12_paper_run.py --provision-h1 2026-10-01T00:00Z --provision-h4 2026-06-01T00:00Z
    python scripts/12_paper_run.py --once                  # one cycle (record only)
    python scripts/12_paper_run.py --max-cycles 120        # every 30 s, 120 cycles
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

from gold_forecast.config import (
    get_path,
    load_config,
    load_env,
    load_market_data_config,
)
from gold_forecast.market_data import (
    BinanceError,
    MarketDataError,
    MarketDataService,
    MarketDataSettings,
    SymbolSpecificationError,
    build_market_data_source,
)
from gold_forecast.market_data.manifest import load_manifest
from gold_forecast.market_data.models import Timeframe
from gold_forecast.market_data.settings import SOURCE_BINANCE_USDM
from gold_forecast.notify import (
    DeliveryStore,
    TelegramConfigError,
    build_notification_service,
    load_telegram_settings,
)
from gold_forecast.runtime import (
    LivePipelineConfig,
    PaperRunner,
    RunnerLock,
    RunnerLockError,
    analyze_live,
    market_data_fetchers,
    missing_hours_checker,
)
from gold_forecast.signals import SignalStore, SignalStoreError, load_signal_settings
from gold_forecast.strategy.dow import load_dow_settings
from gold_forecast.strategy.entry import load_entry_settings
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.swing import GapPolicy, load_swing_settings, provision_swing_manifest
from gold_forecast.strategy.trendline import load_trendline_settings
from gold_forecast.utils.logger import get_logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--symbol", default=None, help="Broker symbol (default: config)")
    parser.add_argument("--check-only", action="store_true", help="Offline checks, no network")
    parser.add_argument("--provision-h1", default=None, help="H1 manifest anchor (UTC ISO)")
    parser.add_argument("--provision-h4", default=None, help="H4 manifest anchor (UTC ISO)")
    parser.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Seconds between cycles (default: quote.poll_interval_seconds, Q-074)",
    )
    parser.add_argument("--once", action="store_true", help="Run a single cycle")
    parser.add_argument("--max-cycles", type=int, default=None, help="Stop after N cycles")
    parser.add_argument("--send", action="store_true", help="Allow Telegram if enabled")
    return parser.parse_args()


def manifest_path(base: dict, symbol: str, tf: Timeframe) -> Path:
    return get_path(base, "paper_dir") / "manifests" / f"{symbol.lower()}_{tf.value.lower()}.json"


def utc(text: str) -> pd.Timestamp:
    ts = pd.Timestamp(text)
    if ts.tzinfo is None:
        raise ValueError(f"{text!r} must carry a UTC offset")
    return ts.tz_convert("UTC")


def check_only(base: dict, settings: MarketDataSettings, log) -> int:  # noqa: ANN001
    """Offline readiness report (never connects, never sends)."""
    risk = load_risk_settings()
    signal = load_signal_settings()
    telegram = load_telegram_settings()
    symbol = settings.symbol
    blockers: list[str] = []
    for tf in (Timeframe.H1, Timeframe.H4):
        manifest = load_manifest(manifest_path(base, symbol, tf))
        if manifest is None:
            blockers.append(f"manifest {tf.value} missing (--provision-{tf.value.lower()})")
        elif not manifest.live_alerts_allowed:
            blockers.append(f"ATR validation {tf.value} {manifest.atr_parity_status} (Q-108)")
    if not risk.cost_model_complete:
        blockers.append("risk.fees null (RISK-014)")
    if not signal.freshness_resolved:
        blockers.append("quote.max_age_seconds null (Q-074)")
    if not telegram.enabled:
        blockers.append("telegram.enabled false (record only)")
    if not telegram.deadline_resolved:
        blockers.append("telegram.delivery.max_delay_seconds null (TG-11)")
    try:
        ledger = SignalStore(get_path(base, "signals_dir")).load(symbol, signal.ledger_hash)
        log.info(
            "Signal ledger: %d decision(s), %d READY", len(ledger.decisions), len(ledger.ready())
        )
    except (SignalStoreError, ValueError, OSError) as exc:
        blockers.append(f"signal store unreadable ({type(exc).__name__})")
    for b in blockers:
        log.warning("Not ready: %s", b)
    log.info("Paper run %s", "would record decisions only" if blockers else "ready")
    return 0


def provision(
    service: MarketDataService, base: dict, settings: MarketDataSettings, args, log
) -> int:  # noqa: ANN001
    swing = load_swing_settings()
    spec = service.get_symbol_info()
    now = pd.Timestamp.now(tz="UTC")
    spec_path = manifest_path(base, settings.symbol, Timeframe.H1).with_name(
        f"{settings.symbol.lower()}.symbol.json"
    )
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(json.dumps(spec.to_dict(), indent=2), encoding="utf-8")
    log.info("Symbol specification written: %s", spec_path)  # read by 11_telegram --preview
    for tf, text in ((Timeframe.H1, args.provision_h1), (Timeframe.H4, args.provision_h4)):
        if text is None:
            continue
        anchor = utc(text)
        series = service.get_historical_candles(tf, anchor, now=now)
        path = manifest_path(base, settings.symbol, tf)
        path.parent.mkdir(parents=True, exist_ok=True)
        provision_swing_manifest(
            series,
            analysis_start_utc=anchor,
            settings=swing,
            spec=spec,
            broker_timezone=str(settings.broker_timezone),
            broker_time_offset_hours=settings.broker_time_offset_hours,
            created_at=now,
            path=path,  # never overwritten (DOW-20)
        )
        log.info("Manifest %s written: %s", tf.value, path)
    return 0


def run(service: MarketDataService, base: dict, settings: MarketDataSettings, args, log) -> int:  # noqa: ANN001
    symbol = settings.symbol
    manifests = {tf: load_manifest(manifest_path(base, symbol, tf)) for tf in Timeframe}
    if manifests.get(Timeframe.H1) is None or manifests.get(Timeframe.H4) is None:
        log.error("Manifests missing: run --provision-h1 / --provision-h4 first (DOW-20)")
        return 1
    spec = service.get_symbol_info()
    swing = load_swing_settings()
    config = LivePipelineConfig(
        spec=spec,
        h1_manifest=manifests[Timeframe.H1],
        h4_manifest=manifests[Timeframe.H4],
        swing_settings=swing,
        gap_policy=GapPolicy.from_market_data_settings(settings),
        dow_settings=load_dow_settings(),
        trendline_settings=load_trendline_settings(),
        entry_settings=load_entry_settings(),
    )
    fetch_series, fetch_quote = market_data_fetchers(
        service,
        h1_start=config.h1_manifest.analysis_start_utc,
        h4_start=config.h4_manifest.analysis_start_utc,
    )
    signals_dir = get_path(base, "signals_dir")
    telegram = load_telegram_settings()
    notifier = None
    if args.send and telegram.enabled:
        notifier = build_notification_service(
            settings=telegram, spec=spec, store=DeliveryStore(signals_dir)
        )
    elif args.send:
        log.warning("--send ignored: telegram.enabled is false (record only)")
    with RunnerLock(signals_dir):
        runner = PaperRunner(
            symbol=symbol,
            fetch_series=fetch_series,
            fetch_quote=fetch_quote,
            analyze=lambda h1, h4: analyze_live(h1, h4, config),
            missing_hours=missing_hours_checker(settings),
            risk_settings=load_risk_settings(),
            signal_settings=load_signal_settings(),
            leverage_settings=load_leverage_settings(),
            signal_store=SignalStore(signals_dir),
            notifier=notifier,
            # venue clock vs edge clock, bounded by the skew checked at connect
            quote_clock_tolerance_seconds=(
                settings.max_clock_skew_seconds if settings.source == SOURCE_BINANCE_USDM else 0.0
            ),
        )
        log.info("Paper run %s; Telegram %s", symbol, "ON" if runner.sending_enabled else "OFF")
        runner.recover()
        cycles = 0
        while True:
            report = runner.run_cycle()
            log.info("Cycle %s", json.dumps(report.to_dict(), sort_keys=True))
            cycles += 1
            if args.once or (args.max_cycles and cycles >= args.max_cycles):
                return 0
            time.sleep(args.interval)


def main() -> int:
    args = parse_args()
    load_env()
    base = load_config()
    level = base.get("logging", {}).get("level", "INFO")
    get_logger("gold_forecast", level)
    log = get_logger("paper_run", level)
    if args.interval is None:
        args.interval = load_market_data_config().get("quote", {}).get("poll_interval_seconds")
    if not args.once and (
        isinstance(args.interval, bool)
        or not isinstance(args.interval, int | float)
        or not args.interval > 0
    ):
        log.error("--interval / quote.poll_interval_seconds must be > 0 (Q-074)")
        return 1
    try:
        settings = MarketDataSettings.from_config(
            base, load_market_data_config(), symbol=args.symbol
        )
        if args.check_only:
            return check_only(base, settings, log)
        source = build_market_data_source(settings)
    except (ValueError, MarketDataError, TelegramConfigError) as exc:
        log.error("Configuration error: %s", exc)
        return 1
    service = MarketDataService(source, settings)
    try:
        service.connect()
        if args.provision_h1 or args.provision_h4:
            return provision(service, base, settings, args, log)
        return run(service, base, settings, args, log)
    except (
        BinanceError,
        SymbolSpecificationError,
        MarketDataError,
        RunnerLockError,
        SignalStoreError,
        TelegramConfigError,
    ) as exc:
        log.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        log.info("Stopped by operator")
        return 0
    finally:
        service.disconnect()


if __name__ == "__main__":
    sys.exit(main())
