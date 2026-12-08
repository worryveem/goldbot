"""Signal bot - paper run (Context 11): the live pipeline on Binance BTCUSDT, signal-only.

Flow per cycle: quote -> closed H1 / H4 bars from the fixed manifests -> Swing (LIVE) -> Dow ->
Trendline -> Entry -> first touch -> Risk -> Signal (stored under paths.signals_dir) -> optional
Telegram. Data = Binance USDⓈ-M public market data (Q-108): read-only, no API key, no order /
account endpoint exists (ARCH-001...008). MetaTrader 5 is not used.

Telegram is **never** used unless both ``--send`` is given and ``telegram.enabled`` is true in
configs/notify.yaml (default false); otherwise decisions are only recorded. Cadence (owner
decision Q-074): one cycle every ``quote.poll_interval_seconds`` (30 s) of
configs/market_data.yaml until stopped; ``--interval`` overrides it, ``--once`` runs one cycle.

Symbol registry (DEC-OPS-002): with ``management.bot.apply_registry: true`` in
configs/management.yaml the run follows ``<paths.runtime_dir>/symbols.json`` (managed by
scripts/14_management_dashboard.py) and adds / pauses / resumes / removes symbols between
cycles without a restart; with ``false`` (default) it runs the single configured symbol as
before. Both modes write the heartbeat ``<paths.runtime_dir>/bot_status.json`` (no secrets).

M15 (DEC-M15-001): ``--timeframe M15`` runs the same pipeline on M15 alone (no H1 / H4 state,
no higher-timeframe filter), in its own process with its own manifest
(``--provision-m15``), store ``<paths.signals_dir>/m15`` and heartbeat
``<paths.runtime_dir>/m15``; the H1 run is unchanged (default ``--timeframe H1``).

M30 (DEC-STRAT-008): ``--timeframe M30`` runs Trendline V1 (TL2 structure on M30, H1 Dow
built from the same closed M30 bars, ATR14 >= 30-day median, SL 2.5 ATR, TP net 4R) for every
symbol of ``trendline_v1.symbols`` (configs/strategy.yaml) in **one** process (one Binance
IP, one lock ``<paths.signals_dir>/m30``); each symbol has its own manifest
(``--provision-m30``), store ``<paths.signals_dir>/m30/<symbol>`` and trendline snapshot
``<paths.runtime_dir>/m30/<symbol>``; the heartbeat ``<paths.runtime_dir>/m30`` lists them.

Stop (DEC-OPS-003): Ctrl+C, SIGTERM (container stop) or a stop request written by the
management dashboard (``<runtime dir>/stop_request.json``, polled between cycles) end the run
cleanly with a final heartbeat; a request left over from an earlier run is cleared at start.

Usage:
    python scripts/12_paper_run.py --check-only            # offline: configs, manifests, store
    python scripts/12_paper_run.py --provision-h1 2026-10-01T00:00Z --provision-h4 2026-06-01T00:00Z
    python scripts/12_paper_run.py --once                  # one cycle (record only)
    python scripts/12_paper_run.py --max-cycles 120        # every 30 s, 120 cycles
    python scripts/12_paper_run.py --provision-m15 2026-11-21T00:00Z   # M15 manifest
    python scripts/12_paper_run.py --timeframe M15         # M15 run (separate process)
    python scripts/12_paper_run.py --provision-m30 2026-11-01T00:00Z   # M30 manifests (V1)
    python scripts/12_paper_run.py --timeframe M30 --check-only        # Trendline V1 check
    python scripts/12_paper_run.py --timeframe M30         # Trendline V1 run (BTC + SOL)
    python scripts/12_paper_run.py --timeframe M30 --send --stop-after-sent 1   # until 1st message
"""

from __future__ import annotations

import argparse
import json
import signal as os_signal
import sys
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
from gold_forecast.market_data.binance import (
    BinanceFuturesMarketDataSource,
    BinanceRateLimitError,
)
from gold_forecast.market_data.binance_stream import (
    MARKET_STREAM_URL,
    PUBLIC_STREAM_URL,
    BinanceStreamHub,
    BinanceStreamSource,
)
from gold_forecast.market_data.manifest import load_manifest
from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES, Timeframe, run_manifests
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
from gold_forecast.runtime.control import (
    STOPPED_BY_DASHBOARD,
    clear_stop_request,
    stop_requested,
    timeframe_dir,
    wait_or_stop,
)
from gold_forecast.runtime.heartbeat import BotStatusWriter, SymbolRuntime, describe_error
from gold_forecast.runtime.management_settings import (
    ManagementSettings,
    load_management_settings,
)
from gold_forecast.runtime.provisioning import manifests_ready, symbol_signals_dir
from gold_forecast.runtime.registry import RegistryStore
from gold_forecast.runtime.supervisor import SymbolSupervisor, SymbolWorker
from gold_forecast.runtime.tl_live import TlLiveAnalyzer
from gold_forecast.runtime.tlv1_live import TlV1LiveAnalyzer, TlV1TrendlineStore
from gold_forecast.runtime.trendline_store import TrendlineStore
from gold_forecast.signals import SignalStore, SignalStoreError, load_signal_settings
from gold_forecast.strategy.dow import load_dow_settings
from gold_forecast.strategy.entry import load_entry_settings
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.swing import GapPolicy, load_swing_settings, provision_swing_manifest
from gold_forecast.strategy.tl import load_tl_settings
from gold_forecast.strategy.tlv1 import TlV1ConfigError, load_tlv1_settings
from gold_forecast.strategy.trendline import load_trendline_settings
from gold_forecast.utils.logger import get_logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--symbol", default=None, help="Broker symbol (default: config)")
    parser.add_argument("--check-only", action="store_true", help="Offline checks, no network")
    parser.add_argument("--provision-h1", default=None, help="H1 manifest anchor (UTC ISO)")
    parser.add_argument("--provision-h4", default=None, help="H4 manifest anchor (UTC ISO)")
    parser.add_argument("--provision-m15", default=None, help="M15 manifest anchor (UTC ISO)")
    parser.add_argument(
        "--provision-m30",
        default=None,
        help="M30 manifest anchor (UTC ISO) of every Trendline V1 symbol (or --symbol)",
    )
    parser.add_argument(
        "--timeframe",
        type=Timeframe.parse,
        choices=list(EXECUTION_TIMEFRAMES),
        default=Timeframe.H1,
        help="Execution timeframe: H1 (H4 filter, default), M15 (independent, DEC-M15-001) "
        "or M30 (Trendline V1, DEC-STRAT-008)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Seconds between cycles (default: quote.poll_interval_seconds, Q-074)",
    )
    parser.add_argument("--once", action="store_true", help="Run a single cycle")
    parser.add_argument("--max-cycles", type=int, default=None, help="Stop after N cycles")
    parser.add_argument("--send", action="store_true", help="Allow Telegram if enabled")
    parser.add_argument(
        "--stop-after-sent",
        type=int,
        default=None,
        help="M30 run: stop after the cycle in which this many Telegram messages were sent",
    )
    parser.add_argument(
        "--symbols-file",
        default=None,
        help="M30: one symbol per line (# comments), instead of trendline_v1.symbols",
    )
    parser.add_argument(
        "--skip-missing",
        action="store_true",
        help="M30 run: leave out the symbols without a manifest instead of refusing to start",
    )
    parser.add_argument(
        "--rest-poll",
        action="store_true",
        help="M30 run: poll REST every cycle (before 2026-12-07) instead of the WebSocket streams",
    )
    return parser.parse_args()


def manifest_path(base: dict, symbol: str, tf: Timeframe) -> Path:
    return get_path(base, "paper_dir") / "manifests" / f"{symbol.lower()}_{tf.value.lower()}.json"


def run_timeframes(timeframe: Timeframe) -> tuple[Timeframe, ...]:
    """Manifests a run needs: (H1, H4) for H1, (M15,) for M15 (DEC-M15-001), (M30,) for M30
    (DEC-STRAT-008: the H1 filter is built from the M30 bars)."""
    return run_manifests(timeframe)


def m30_symbols(args) -> tuple[str, ...]:  # noqa: ANN001
    """Symbols of the M30 run: ``--symbol``, ``--symbols-file`` or ``trendline_v1.symbols``
    (TLV1-010)."""
    if args.symbol:
        return (args.symbol.upper(),)
    if getattr(args, "symbols_file", None):
        return read_symbols_file(Path(args.symbols_file))
    return load_tlv1_settings().symbols


def read_symbols_file(path: Path) -> tuple[str, ...]:
    """Upper-case symbols of ``path``, one per line, ``#`` comments, duplicates dropped."""
    symbols: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.split("#", 1)[0].strip().upper()
        if text and text not in symbols:
            if not text.isalnum():
                raise ValueError(f"{path}: not a symbol: {text!r}")
            symbols.append(text)
    if not symbols:
        raise ValueError(f"{path}: no symbol")
    return tuple(symbols)


def stream_config(market_config: dict) -> dict:
    """``binance.stream`` of ``configs/market_data.yaml`` with the defaults."""
    raw = (market_config.get("binance") or {}).get("stream") or {}
    return {
        "public_url": raw.get("public_url", PUBLIC_STREAM_URL),
        "market_url": raw.get("market_url", MARKET_STREAM_URL),
        "rest_weight_budget_per_minute": int(raw.get("rest_weight_budget_per_minute", 900)),
        "exchange_info_ttl_seconds": float(raw.get("exchange_info_ttl_seconds", 3600)),
    }


def shared_rest_source(
    settings: MarketDataSettings, market_config: dict
) -> BinanceFuturesMarketDataSource:
    """One paced REST client for many symbols (budget per minute, ``exchangeInfo`` reused)."""
    cfg = stream_config(market_config)
    return BinanceFuturesMarketDataSource(
        base_url=settings.binance_base_url,
        timeout_seconds=settings.binance_timeout_seconds,
        contract_type=settings.binance_contract_type,
        max_clock_skew_seconds=settings.max_clock_skew_seconds,
        weight_budget_per_minute=cfg["rest_weight_budget_per_minute"],
        exchange_info_ttl_seconds=cfg["exchange_info_ttl_seconds"],
        ip_guard=settings.binance_ip_guard_path,
    )


def m30_symbol_dir(root: Path, symbol: str) -> Path:
    """Per-symbol directory of the M30 run under its timeframe directory."""
    return root / symbol.lower()


def per_timeframe_dir(base: dict, key: str, timeframe: Timeframe) -> Path:
    """``paths.<key>`` for H1 (unchanged); ``paths.<key>/m15`` for M15 (own ledger, lock,
    deliveries and heartbeat - DEC-M15-001)."""
    return timeframe_dir(get_path(base, key), timeframe)


def stop_by_dashboard(runtime_dir: Path, log) -> bool:  # noqa: ANN001
    """True (request consumed, logged) when the dashboard asked this run to stop."""
    if not stop_requested(runtime_dir):
        return False
    clear_stop_request(runtime_dir)
    log.info("Stopped by dashboard request")
    return True


def _terminate(signum, frame) -> None:  # noqa: ANN001, ARG001
    """SIGTERM (``docker stop``) -> the same clean path as Ctrl+C."""
    raise KeyboardInterrupt


def utc(text: str) -> pd.Timestamp:
    ts = pd.Timestamp(text)
    if ts.tzinfo is None:
        raise ValueError(f"{text!r} must carry a UTC offset")
    return ts.tz_convert("UTC")


def check_only(
    base: dict,
    settings: MarketDataSettings,
    management: ManagementSettings,
    log,  # noqa: ANN001
    timeframe: Timeframe = Timeframe.H1,
) -> int:
    """Offline readiness report (never connects, never sends)."""
    log.info(
        "Symbol registry %s (management.bot.apply_registry)",
        "applied live" if management.apply_registry else "ignored: single symbol",
    )
    risk = load_risk_settings()
    signal = load_signal_settings().for_timeframe(timeframe)
    telegram = load_telegram_settings()
    symbol = settings.symbol
    blockers: list[str] = []
    log.info("Execution timeframe %s", timeframe.value)
    for tf in run_timeframes(timeframe):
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
        store_dir = per_timeframe_dir(base, "signals_dir", timeframe)
        ledger = SignalStore(store_dir).load(symbol, signal.ledger_hash)
        log.info(
            "Signal ledger: %d decision(s), %d READY", len(ledger.decisions), len(ledger.ready())
        )
    except (SignalStoreError, ValueError, OSError) as exc:
        blockers.append(f"signal store unreadable ({type(exc).__name__})")
    for b in blockers:
        log.warning("Not ready: %s", b)
    log.info("Paper run %s", "would record decisions only" if blockers else "ready")
    return 0


def check_only_m30(base: dict, args, log) -> int:  # noqa: ANN001
    """Offline readiness report of the M30 Trendline V1 run (never connects, never sends)."""
    v1 = load_tlv1_settings()
    risk = load_risk_settings()
    signal = load_signal_settings().for_timeframe(Timeframe.M30)
    telegram = load_telegram_settings()
    symbols = m30_symbols(args)
    log.info(
        "Execution timeframe M30 (Trendline V1 %s, config %s): %s",
        v1.rule_version,
        v1.params_hash,
        ", ".join(symbols),
    )
    blockers: list[str] = []
    signals_root = per_timeframe_dir(base, "signals_dir", Timeframe.M30)
    for symbol in symbols:
        manifest = load_manifest(manifest_path(base, symbol, Timeframe.M30))
        if manifest is None:
            blockers.append(f"{symbol}: manifest M30 missing (--provision-m30)")
        elif not manifest.live_alerts_allowed:
            blockers.append(f"{symbol}: ATR validation M30 {manifest.atr_parity_status} (Q-108)")
        try:
            ledger = SignalStore(m30_symbol_dir(signals_root, symbol)).load(
                symbol, signal.ledger_hash
            )
            log.info(
                "%s signal ledger: %d decision(s), %d READY",
                symbol,
                len(ledger.decisions),
                len(ledger.ready()),
            )
        except (SignalStoreError, ValueError, OSError) as exc:
            blockers.append(f"{symbol}: signal store unreadable ({type(exc).__name__})")
    if not risk.cost_model_complete:
        blockers.append("risk.fees null (RISK-014)")
    if not signal.freshness_resolved:
        blockers.append("quote.max_age_seconds null (Q-074)")
    if not telegram.enabled:
        blockers.append("telegram.enabled false (record only)")
    if not telegram.deadline_resolved:
        blockers.append("telegram.delivery.max_delay_seconds null (TG-11)")
    for b in blockers:
        log.warning("Not ready: %s", b)
    log.info("M30 run %s", "would record decisions only" if blockers else "ready")
    return 0


def provision_m30(base: dict, args, log) -> int:  # noqa: ANN001
    """Write the symbol specification and the M30 manifest of every M30 symbol (DOW-20:
    an existing manifest is never overwritten). Read-only Binance public endpoints."""
    swing = load_swing_settings()
    anchor = utc(args.provision_m30)
    market_config = load_market_data_config()
    rest: BinanceFuturesMarketDataSource | None = None
    failed: list[str] = []
    for symbol in m30_symbols(args):
        path = manifest_path(base, symbol, Timeframe.M30)
        if path.exists():
            log.info("Manifest M30 %s exists, kept: %s", symbol, path)
            continue
        settings = MarketDataSettings.from_config(base, market_config, symbol=symbol)
        if rest is None:
            rest = shared_rest_source(settings, market_config)
        service = MarketDataService(rest, settings)
        try:
            service.connect()
        except BinanceRateLimitError:
            raise  # 429 / 418: stop at once, never continue with other symbols
        except (BinanceError, SymbolSpecificationError, MarketDataError) as exc:
            log.error("Manifest M30 %s not written: %s", symbol, exc)
            failed.append(symbol)
            continue
        try:
            spec = service.get_symbol_info()
            now = pd.Timestamp.now(tz="UTC")
            spec_path = path.with_name(f"{symbol.lower()}.symbol.json")
            spec_path.parent.mkdir(parents=True, exist_ok=True)
            spec_path.write_text(json.dumps(spec.to_dict(), indent=2), encoding="utf-8")
            series = service.get_historical_candles(Timeframe.M30, anchor, now=now)
            provision_swing_manifest(
                series,
                analysis_start_utc=anchor,
                settings=swing,
                spec=spec,
                broker_timezone=str(settings.broker_timezone),
                broker_time_offset_hours=settings.broker_time_offset_hours,
                created_at=now,
                path=path,
            )
        except BinanceRateLimitError:
            raise
        except (BinanceError, SymbolSpecificationError, MarketDataError, ValueError) as exc:
            log.error("Manifest M30 %s not written: %s", symbol, exc)
            failed.append(symbol)
            continue
        finally:
            service.disconnect()
        log.info("Manifest M30 %s written: %s", symbol, path)
    if rest is not None:
        log.info("Provisioning REST weight sent: %d", rest.weight_sent)
    if failed:
        log.error("Manifests M30 not written for %d symbol(s): %s", len(failed), ", ".join(failed))
        return 1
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
    for tf, text in (
        (Timeframe.H1, args.provision_h1),
        (Timeframe.H4, args.provision_h4),
        (Timeframe.M15, args.provision_m15),
    ):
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


def build_runner(
    service: MarketDataService,
    base: dict,
    settings: MarketDataSettings,
    *,
    signals_dir: Path,
    notifier_factory,  # noqa: ANN001 - (spec, store dir) -> NotificationService | None
    timeframe: Timeframe = Timeframe.H1,
) -> PaperRunner:
    """The live engines of one symbol on a connected service (manifests must exist).

    ``timeframe`` M15 (DEC-M15-001): the same engines on the M15 series alone."""
    symbol = settings.symbol
    exe, direction = timeframe, EXECUTION_TIMEFRAMES[timeframe]
    needed = run_timeframes(exe)
    manifests = {tf: load_manifest(manifest_path(base, symbol, tf)) for tf in needed}
    if any(m is None for m in manifests.values()):
        flags = " / ".join(f"--provision-{tf.value.lower()}" for tf in needed)
        raise MarketDataError(f"{symbol}: manifests missing: run {flags} first (DOW-20)")
    spec = service.get_symbol_info()
    if exe is Timeframe.M15:
        return build_tl_runner(
            service,
            settings,
            manifests[exe],
            spec,
            signals_dir=signals_dir,
            runtime_dir=per_timeframe_dir(base, "runtime_dir", exe),
            notifier_factory=notifier_factory,
        )
    if exe is Timeframe.H1:
        return build_tl_runner(
            service,
            settings,
            manifests[exe],
            spec,
            signals_dir=signals_dir,
            runtime_dir=per_timeframe_dir(base, "runtime_dir", exe),
            notifier_factory=notifier_factory,
            timeframe=Timeframe.H1,
            direction_manifest=manifests[direction],
        )
    swing = load_swing_settings()
    config = LivePipelineConfig(
        spec=spec,
        h1_manifest=manifests[exe],
        h4_manifest=manifests[direction],
        swing_settings=swing,
        gap_policy=GapPolicy.from_market_data_settings(settings),
        dow_settings=load_dow_settings(),
        trendline_settings=load_trendline_settings(),
        entry_settings=load_entry_settings().for_timeframe(exe),
    )
    fetch_series, fetch_quote = market_data_fetchers(
        service,
        h1_start=config.h1_manifest.analysis_start_utc,
        h4_start=config.h4_manifest.analysis_start_utc,
        timeframe=exe,
    )
    return PaperRunner(
        symbol=symbol,
        fetch_series=fetch_series,
        fetch_quote=fetch_quote,
        analyze=lambda h1, h4: analyze_live(h1, h4, config),
        missing_hours=missing_hours_checker(settings, exe),
        risk_settings=load_risk_settings(),
        signal_settings=load_signal_settings().for_timeframe(exe),
        leverage_settings=load_leverage_settings(),
        signal_store=SignalStore(signals_dir),
        notifier=notifier_factory(spec, signals_dir),
        # venue clock vs edge clock, bounded by the skew checked at connect
        quote_clock_tolerance_seconds=(
            settings.max_clock_skew_seconds if settings.source == SOURCE_BINANCE_USDM else 0.0
        ),
    )


def build_tl_runner(
    service: MarketDataService,
    settings: MarketDataSettings,
    manifest,  # noqa: ANN001 - AnalysisManifest of execution timeframe
    spec,  # noqa: ANN001 - SymbolSpecification
    *,
    signals_dir: Path,
    runtime_dir: Path,
    notifier_factory,  # noqa: ANN001
    timeframe: Timeframe = Timeframe.M15,
    direction_manifest=None,  # noqa: ANN001 - optional H4 manifest for H1 MTF filter
) -> PaperRunner:
    """M15 or H1/H4 run of the unified Protected/Candidate Dow + Trendline engine."""
    exe = timeframe
    analyzer = TlLiveAnalyzer(
        spec=spec,
        manifest=manifest,
        direction_manifest=direction_manifest,
        settings=load_tl_settings().for_timeframe(exe),
        store=TrendlineStore(runtime_dir),
    )
    fetch_series, fetch_quote = market_data_fetchers(
        service,
        h1_start=manifest.analysis_start_utc,
        h4_start=(
            direction_manifest.analysis_start_utc
            if direction_manifest is not None
            else manifest.analysis_start_utc
        ),
        timeframe=exe,
    )
    runner = PaperRunner(
        symbol=settings.symbol,
        fetch_series=fetch_series,
        fetch_quote=fetch_quote,
        analyze=analyzer,
        missing_hours=missing_hours_checker(settings, exe),
        risk_settings=load_risk_settings(),
        signal_settings=load_signal_settings().for_timeframe(exe),
        leverage_settings=load_leverage_settings(),
        signal_store=SignalStore(signals_dir),
        notifier=notifier_factory(spec, signals_dir),
        quote_clock_tolerance_seconds=(
            settings.max_clock_skew_seconds if settings.source == SOURCE_BINANCE_USDM else 0.0
        ),
    )
    analyzer.ledger_source = lambda: runner.ledger  # touches already decided (SIGNAL-002)
    return runner


def build_tlv1_runner(
    service: MarketDataService,
    base: dict,
    settings: MarketDataSettings,
    *,
    signals_dir: Path,
    runtime_dir: Path,
    notifier_factory,  # noqa: ANN001
) -> PaperRunner:
    """One symbol of the M30 Trendline V1 run (DEC-STRAT-008): closed M30 bars for the TL2
    structure and the H1 filter, realtime quote for the entry, ``TlV1RiskEngine``, unchanged
    Signal / Telegram."""
    exe = Timeframe.M30
    symbol = settings.symbol
    manifest = load_manifest(manifest_path(base, symbol, exe))
    if manifest is None:
        raise MarketDataError(f"{symbol}: manifest M30 missing: run --provision-m30 first")
    spec = service.get_symbol_info()
    analyzer = TlV1LiveAnalyzer(
        spec=spec,
        manifest=manifest,
        settings=load_tlv1_settings(),
        store=TlV1TrendlineStore(runtime_dir),
    )
    fetch_series, fetch_quote = market_data_fetchers(
        service,
        h1_start=manifest.analysis_start_utc,
        h4_start=manifest.analysis_start_utc,
        timeframe=exe,
    )
    runner = PaperRunner(
        symbol=symbol,
        fetch_series=fetch_series,
        fetch_quote=fetch_quote,
        analyze=analyzer,
        missing_hours=missing_hours_checker(settings, exe),
        risk_settings=load_risk_settings(),
        signal_settings=load_signal_settings().for_timeframe(exe),
        leverage_settings=load_leverage_settings(),
        signal_store=SignalStore(signals_dir),
        notifier=notifier_factory(spec, signals_dir),
        quote_clock_tolerance_seconds=(
            settings.max_clock_skew_seconds if settings.source == SOURCE_BINANCE_USDM else 0.0
        ),
    )
    analyzer.ledger_source = lambda: runner.ledger  # touches already decided (SIGNAL-002)
    return runner


def notifier_factory_for(args, log):  # noqa: ANN001, ANN201
    """Telegram only with ``--send`` and ``telegram.enabled`` (TG-12); otherwise None."""
    telegram = load_telegram_settings()
    if args.send and not telegram.enabled:
        log.warning("--send ignored: telegram.enabled is false (record only)")
    enabled = bool(args.send and telegram.enabled)

    def factory(spec, store_dir: Path):  # noqa: ANN001, ANN202
        if not enabled:
            return None
        return build_notification_service(
            settings=telegram, spec=spec, store=DeliveryStore(store_dir)
        )

    return factory, enabled


def run(
    service: MarketDataService,
    base: dict,
    settings: MarketDataSettings,
    management: ManagementSettings,
    args,  # noqa: ANN001
    log,  # noqa: ANN001
) -> int:
    timeframe = getattr(args, "timeframe", Timeframe.H1)
    if management.apply_registry and timeframe is Timeframe.H1:
        return run_supervised(base, settings, management, args, log)
    if management.apply_registry:
        log.warning("Symbol registry not applied to the %s run (single symbol)", timeframe.value)
    symbol = settings.symbol
    needed = run_timeframes(timeframe)
    if any(load_manifest(manifest_path(base, symbol, tf)) is None for tf in needed):
        flags = " / ".join(f"--provision-{tf.value.lower()}" for tf in needed)
        log.error("Manifests missing: run %s first (DOW-20)", flags)
        return 1
    signals_dir = per_timeframe_dir(base, "signals_dir", timeframe)
    runtime_dir = per_timeframe_dir(base, "runtime_dir", timeframe)
    notifier_factory, _ = notifier_factory_for(args, log)
    with RunnerLock(signals_dir):
        clear_stop_request(runtime_dir)  # an old request never stops a new run
        runner = build_runner(
            service,
            base,
            settings,
            signals_dir=signals_dir,
            notifier_factory=notifier_factory,
            timeframe=timeframe,
        )
        heartbeat = BotStatusWriter(
            runtime_dir,
            mode="single",
            interval_seconds=None if args.once else args.interval,
            sending_enabled=runner.sending_enabled,
            timeframe=timeframe.value,
        )
        runtime = SymbolRuntime(symbol, state="RUNNING")
        log.info(
            "Paper run %s %s; Telegram %s",
            symbol,
            timeframe.value,
            "ON" if runner.sending_enabled else "OFF",
        )
        runner.recover()
        heartbeat.write({symbol: runtime.to_dict()})
        stop_reason = "stopped by operator"
        cycles = 0
        try:
            while True:
                if stop_by_dashboard(runtime_dir, log):
                    stop_reason = STOPPED_BY_DASHBOARD
                    return 0
                report = runner.run_cycle()
                log.info("Cycle %s", json.dumps(report.to_dict(), sort_keys=True))
                runtime.observe(report)
                heartbeat.write({symbol: runtime.to_dict()})
                cycles += 1
                if args.once or (args.max_cycles and cycles >= args.max_cycles):
                    stop_reason = "completed"
                    return 0
                if wait_or_stop(args.interval, runtime_dir) and stop_by_dashboard(runtime_dir, log):
                    stop_reason = STOPPED_BY_DASHBOARD
                    return 0
        except KeyboardInterrupt:
            raise
        except BaseException as exc:
            stop_reason = f"error: {describe_error(exc)}"
            raise
        finally:
            heartbeat.write({symbol: runtime.to_dict()}, stopped=True, stop_reason=stop_reason)


def run_m30(base: dict, args, log) -> int:  # noqa: ANN001
    """Trendline V1 on every M30 symbol, one process, one cycle per symbol per interval."""
    exe = Timeframe.M30
    symbols = m30_symbols(args)
    missing = [s for s in symbols if load_manifest(manifest_path(base, s, exe)) is None]
    if missing and args.skip_missing:
        log.warning("No manifest M30, left out (%d): %s", len(missing), ", ".join(missing))
        symbols = tuple(s for s in symbols if s not in missing)
        if not symbols:
            log.error("No M30 symbol with a manifest")
            return 1
    elif missing:
        log.error("Manifests M30 missing for %s: run --provision-m30 first", ", ".join(missing))
        return 1
    market_config = load_market_data_config()
    hub: BinanceStreamHub | None = None
    rest: BinanceFuturesMarketDataSource | None = None
    signals_root = per_timeframe_dir(base, "signals_dir", exe)
    runtime_root = per_timeframe_dir(base, "runtime_dir", exe)
    notifier_factory, sending = notifier_factory_for(args, log)
    services: list[MarketDataService] = []
    with RunnerLock(signals_root):  # one M30 process for every symbol
        clear_stop_request(runtime_root)  # an old request never stops a new run
        heartbeat = BotStatusWriter(
            runtime_root,
            mode="multi",
            interval_seconds=None if args.once else args.interval,
            sending_enabled=sending,
            timeframe=exe.value,
        )
        runners: dict[str, PaperRunner] = {}
        runtimes = {s: SymbolRuntime(s, state="RUNNING") for s in symbols}
        stop_reason = "stopped by operator"
        try:
            if not args.rest_poll:
                cfg = stream_config(market_config)
                hub = BinanceStreamHub(
                    symbols, exe, public_url=cfg["public_url"], market_url=cfg["market_url"]
                )
                hub.start()
                if not hub.wait_live(60.0):
                    log.warning("Binance streams not live after 60 s: %s", hub.stats())
            for symbol in symbols:
                sym_settings = MarketDataSettings.from_config(base, market_config, symbol=symbol)
                if hub is None:
                    source = build_market_data_source(sym_settings)
                else:
                    if rest is None:
                        rest = shared_rest_source(sym_settings, market_config)
                    source = BinanceStreamSource(hub, rest)
                service = MarketDataService(source, sym_settings)
                service.connect()
                services.append(service)
                runner = build_tlv1_runner(
                    service,
                    base,
                    sym_settings,
                    signals_dir=m30_symbol_dir(signals_root, symbol),
                    runtime_dir=m30_symbol_dir(runtime_root, symbol),
                    notifier_factory=notifier_factory,
                )
                runner.recover()
                runners[symbol] = runner
            log.info(
                "Paper run M30 Trendline V1 %d symbol(s) %s; data %s; Telegram %s",
                len(symbols),
                ", ".join(symbols),
                "REST poll" if hub is None else "WebSocket streams",
                "ON" if sending else "OFF",
            )
            heartbeat.write({s: r.to_dict() for s, r in runtimes.items()})
            cycles = sent = 0
            while True:
                if stop_by_dashboard(runtime_root, log):
                    stop_reason = STOPPED_BY_DASHBOARD
                    return 0
                for symbol, runner in runners.items():
                    report = runner.run_cycle()
                    log.info("Cycle %s %s", symbol, json.dumps(report.to_dict(), sort_keys=True))
                    runtimes[symbol].observe(report)
                    sent += report.notifications_sent
                heartbeat.write({s: r.to_dict() for s, r in runtimes.items()})
                cycles += 1
                if hub is not None and (cycles == 1 or cycles % 20 == 0):
                    log.info(
                        "Feed: streams %s; REST weight sent %d, IP weight last minute %s",
                        json.dumps(hub.stats(), sort_keys=True),
                        0 if rest is None else rest.weight_sent,
                        None if rest is None else rest.last_used_weight,
                    )
                if args.once or (args.max_cycles and cycles >= args.max_cycles):
                    stop_reason = "completed"
                    return 0
                if args.stop_after_sent and sent >= args.stop_after_sent:
                    stop_reason = f"completed: {sent} Telegram message(s) sent"
                    log.info("Stopping: %d Telegram message(s) sent (--stop-after-sent)", sent)
                    return 0
                if wait_or_stop(args.interval, runtime_root) and stop_by_dashboard(
                    runtime_root, log
                ):
                    stop_reason = STOPPED_BY_DASHBOARD
                    return 0
        except KeyboardInterrupt:
            raise
        except BaseException as exc:
            stop_reason = f"error: {describe_error(exc)}"
            raise
        finally:
            for service in services:
                service.disconnect()
            if hub is not None:
                hub.stop()
            heartbeat.write(
                {s: r.to_dict() for s, r in runtimes.items()},
                stopped=True,
                stop_reason=stop_reason,
            )


def run_supervised(
    base: dict,
    settings: MarketDataSettings,
    management: ManagementSettings,
    args,  # noqa: ANN001
    log,  # noqa: ANN001
) -> int:
    """Registry-driven run: symbols are added / paused / removed live (DEC-OPS-002)."""
    primary = settings.symbol
    market_config = load_market_data_config()
    signals_dir = get_path(base, "signals_dir")
    runtime_dir = get_path(base, "runtime_dir")
    notifier_factory, sending = notifier_factory_for(args, log)

    def build_worker(symbol: str) -> SymbolWorker:
        sym_settings = MarketDataSettings.from_config(base, market_config, symbol=symbol)
        sym_service = MarketDataService(build_market_data_source(sym_settings), sym_settings)
        sym_service.connect()
        try:
            runner = build_runner(
                sym_service,
                base,
                sym_settings,
                signals_dir=symbol_signals_dir(base, symbol, primary),
                notifier_factory=notifier_factory,
            )
            runner.recover()
        except BaseException:
            sym_service.disconnect()
            raise
        return SymbolWorker(runner=runner, close=sym_service.disconnect)

    with RunnerLock(signals_dir):  # one bot process for every symbol
        clear_stop_request(runtime_dir)  # an old request never stops a new run
        registry = RegistryStore(
            runtime_dir,
            default_symbol=primary,
            max_symbols=management.max_symbols,
            note_max_length=management.note_max_length,
        )
        supervisor = SymbolSupervisor(
            registry=registry,
            factory=build_worker,
            manifests_ready=lambda symbol: manifests_ready(base, symbol),
            retry_seconds=management.worker_retry_seconds,
        )
        heartbeat = BotStatusWriter(
            runtime_dir,
            mode="supervisor",
            interval_seconds=None if args.once else args.interval,
            sending_enabled=sending,
            timeframe=Timeframe.H1.value,
        )
        log.info(
            "Paper run supervisor (%s); Telegram %s", registry.path, "ON" if sending else "OFF"
        )
        stop_reason = "stopped by operator"
        iterations = 0
        try:
            while True:
                if stop_by_dashboard(runtime_dir, log):
                    stop_reason = STOPPED_BY_DASHBOARD
                    return 0
                supervisor.sync()
                for symbol, report in supervisor.run_iteration().items():
                    log.info("Cycle %s %s", symbol, json.dumps(report.to_dict(), sort_keys=True))
                heartbeat.write(
                    supervisor.runtime(),
                    registry_revision=supervisor.registry_revision,
                    registry_error=supervisor.registry_error,
                )
                iterations += 1
                if args.once or (args.max_cycles and iterations >= args.max_cycles):
                    stop_reason = "completed"
                    return 0
                if wait_or_stop(args.interval, runtime_dir) and stop_by_dashboard(runtime_dir, log):
                    stop_reason = STOPPED_BY_DASHBOARD
                    return 0
        except KeyboardInterrupt:
            raise
        except BaseException as exc:
            stop_reason = f"error: {describe_error(exc)}"
            raise
        finally:
            supervisor.close()
            heartbeat.write(
                supervisor.runtime(),
                registry_revision=supervisor.registry_revision,
                registry_error=supervisor.registry_error,
                stopped=True,
                stop_reason=stop_reason,
            )


def main_m30(base: dict, args, log) -> int:  # noqa: ANN001
    """M30 Trendline V1: check, provisioning or run (one stream hub for every symbol)."""
    if args.provision_m30 and (args.provision_h1 or args.provision_h4 or args.provision_m15):
        log.error("--provision-m30 is given alone (one M30 manifest per symbol)")
        return 1
    if args.check_only:
        return check_only_m30(base, args, log)
    try:
        if args.provision_m30:
            return provision_m30(base, args, log)
        return run_m30(base, args, log)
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


def main() -> int:
    args = parse_args()
    os_signal.signal(os_signal.SIGTERM, _terminate)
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
        management = load_management_settings()
        if args.timeframe is Timeframe.M30 or args.provision_m30:
            return main_m30(base, args, log)
        if args.check_only:
            return check_only(base, settings, management, log, args.timeframe)
        source = build_market_data_source(settings)
    except (ValueError, MarketDataError, TelegramConfigError, TlV1ConfigError) as exc:
        log.error("Configuration error: %s", exc)
        return 1
    service = MarketDataService(source, settings)
    try:
        service.connect()
        if args.provision_h1 or args.provision_h4 or args.provision_m15:
            return provision(service, base, settings, args, log)
        return run(service, base, settings, management, args, log)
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
