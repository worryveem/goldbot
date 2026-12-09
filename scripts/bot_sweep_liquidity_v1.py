"""Signal-only live bot & offline backtest runner for Sweep_Liquidity_v1 (DEC-STRAT-009).

Never connects to trading/order endpoints or places broker orders (ARCH-001...008).
Reads public Binance USD-M H4 klines (read-only, shared ``BinanceIpGuard``) and sends Telegram
alerts only when ``--send`` is passed and ``configs/notify.yaml`` has ``telegram.enabled: true``.

Usage:
    python scripts/bot_sweep_liquidity_v1.py --check-only
    python scripts/bot_sweep_liquidity_v1.py --backtest
    python scripts/bot_sweep_liquidity_v1.py --once
    python scripts/bot_sweep_liquidity_v1.py --send
"""

from __future__ import annotations

import argparse
import json
import math
import signal
import sys
import time

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import archive_files, fetch_archives, read_kline_rows
from gold_forecast.config import get_path, load_config, load_env, load_market_data_config
from gold_forecast.market_data.binance import (
    BINANCE_USDM_SERVER,
    BinanceFuturesMarketDataSource,
)
from gold_forecast.market_data.binance_stream import (
    MARKET_STREAM_URL,
    PUBLIC_STREAM_URL,
    BinanceStreamHub,
)
from gold_forecast.market_data.models import PriceSource, SymbolSpecification, Timeframe
from gold_forecast.market_data.settings import MarketDataSettings
from gold_forecast.notify.settings import TelegramCredentials, load_telegram_settings
from gold_forecast.runtime.control import clear_stop_request, stop_requested
from gold_forecast.runtime.management_settings import load_management_settings
from gold_forecast.runtime.paper import RunnerLock
from gold_forecast.runtime.registry import RegistryStore, SymbolEntry
from gold_forecast.runtime.sweep_v1_live import (
    SweepV1BotRunner,
    SweepV1Notifier,
    SweepV1Store,
    format_sweep_v1_message,
)
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.risk.leverage import compute_futures_leverage
from gold_forecast.strategy.sweep_v1 import (
    SweepV1Signal,
    analyze_sweep_v1,
    load_sweep_v1_settings,
    sweep_signal_id,
)
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.utils.logger import get_logger

_BACKTEST_TICKS = {
    "BTCUSDT": 0.1,
    "ETHUSDT": 0.01,
    "SOLUSDT": 0.01,
    "XRPUSDT": 0.0001,
    "BNBUSDT": 0.01,
    "ADAUSDT": 0.0001,
    "AVAXUSDT": 0.001,
    "DOGEUSDT": 0.00001,
    "LINKUSDT": 0.001,
    "LTCUSDT": 0.01,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sweep_Liquidity_v1 H4 signal-only bot")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Offline verification of config, ledger, credentials and sample message (no network)",
    )
    parser.add_argument(
        "--backtest",
        action="store_true",
        help="Run offline 5-year backtest using the production analyze_sweep_v1 engine",
    )
    parser.add_argument("--once", action="store_true", help="Run a single live H4 cycle")
    parser.add_argument("--max-cycles", type=int, default=None, help="Stop after N cycles")
    parser.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Poll interval in seconds (default: sweep_liquidity_v1.poll_interval_seconds)",
    )
    parser.add_argument(
        "--symbols",
        default=None,
        help="Comma-separated symbol override (disables symbols.json hot-reload)",
    )
    parser.add_argument(
        "--rest-poll",
        action="store_true",
        help="Use pure REST polling instead of WebSocket kline_4h stream",
    )
    parser.add_argument(
        "--send",
        action="store_true",
        help="Allow Telegram delivery (also needs telegram.enabled: true in notify.yaml)",
    )
    parser.add_argument("--start", default="2022-01-01", help="Backtest start date UTC")
    parser.add_argument("--end", default="2026-12-01", help="Backtest end date UTC")
    return parser.parse_args()


def _parse_symbols(raw: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if not raw:
        return default
    return tuple(dict.fromkeys(s.strip().upper() for s in raw.split(",") if s.strip()))


def _run_check_only(base: dict, symbols: tuple[str, ...], allow_send: bool) -> int:
    sw_cfg = load_sweep_v1_settings()
    risk_cfg = load_risk_settings()
    lev_cfg = load_leverage_settings()
    tg_cfg = load_telegram_settings()
    store = SweepV1Store(get_path(base, "signals_dir") / "sweep_v1")
    state = store.load()

    now = pd.Timestamp("2026-12-08T12:00:00Z")
    sample_lev = compute_futures_leverage(
        Side.BUY, 100000.0, 95000.0, settings=lev_cfg, computed_at=now
    )
    sample = SweepV1Signal(
        signal_id=sweep_signal_id("BTCUSDT", now, Side.BUY),
        symbol="BTCUSDT",
        timeframe=Timeframe.H4,
        side=Side.BUY,
        sweep_bar_time=now - pd.Timedelta(hours=8),
        confirm_bar_time=now - pd.Timedelta(hours=4),
        confirm_close_time=now,
        sweep_level=96000.0,
        extreme_wick=95200.0,
        entry_price=100000.0,
        sl_price=95000.0,
        tp_price=120500.0,
        rr_net=4.0,
        atr14=2000.0,
        ema200=98000.0,
        tick_size=0.1,
        leverage=sample_lev,
        rule_version=sw_cfg.rule_version,
        params_hash=sw_cfg.params_hash,
    )
    sample_msg = format_sweep_v1_message(sample)
    creds_status = "not_checked (telegram.enabled=false)"
    if tg_cfg.enabled:
        try:
            load_env()
            creds = TelegramCredentials.from_env(tg_cfg)
            creds_status = f"OK ({len(creds.chat_ids)} chat(s))"
        except Exception as exc:
            creds_status = f"MISSING/INVALID ({exc})"

    print("=== Sweep_Liquidity_v1 Offline Check ===")
    print(f"Rule version   : {sw_cfg.rule_version} (hash={sw_cfg.params_hash})")
    print(
        f"Timeframe      : {sw_cfg.timeframe.value} "
        f"(lookback={sw_cfg.lookback_bars}, RR=1:{sw_cfg.target_net_rr})"
    )
    print(f"Symbols ({len(symbols):>2})   : {', '.join(symbols)}")
    print(f"Fees (taker)   : {risk_cfg.fees}")
    print(
        f"Ledger         : {store.ledger_path} "
        f"(decided={len(state['decided'])}, active={len(state['active'])})"
    )
    print(f"Telegram       : enabled={tg_cfg.enabled}, --send={allow_send}, creds={creds_status}")
    print("\n--- Sample Telegram Message ---")
    print(sample_msg)
    return 0


def _load_offline_h4(
    base: dict, symbol: str, start: pd.Timestamp, end: pd.Timestamp
) -> pd.DataFrame:
    warmup = start - pd.Timedelta(days=120)
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "1h"
    files = archive_files(symbol, Timeframe.H1, warmup, end)
    paths = fetch_archives(files, cache)
    rows = read_kline_rows(paths)
    arr = np.array([[float(x) for x in r[:6]] for r in rows], dtype=np.float64)
    idx = pd.to_datetime(arr[:, 0].astype("int64"), unit="ms", utc=True)
    h1 = pd.DataFrame(arr[:, 1:6], index=idx, columns=["open", "high", "low", "close", "volume"])
    h1 = h1[(h1.index >= warmup) & (h1.index < end)]
    g = h1.resample("4h", label="left", closed="left")
    cnt = g.close.count()
    h4 = pd.DataFrame(
        {
            "open": g.open.first(),
            "high": g.high.max(),
            "low": g.low.min(),
            "close": g.close.last(),
            "volume": g.volume.sum(),
        }
    )
    return h4[cnt >= 4].dropna()


def _run_backtest(base: dict, symbols: tuple[str, ...], start_str: str, end_str: str) -> int:
    sw_cfg = load_sweep_v1_settings()
    risk_cfg = load_risk_settings()
    lev_cfg = load_leverage_settings()
    start = pd.Timestamp(start_str, tz="UTC")
    end = pd.Timestamp(end_str, tz="UTC")

    all_trades = []
    per_sym = {}
    pos_syms = 0
    for sym in symbols:
        h4 = _load_offline_h4(base, sym, start, end)
        tick = _BACKTEST_TICKS.get(sym, 0.01)
        spec = SymbolSpecification(
            symbol=sym,
            broker_server=BINANCE_USDM_SERVER,
            digits=max(0, round(-math.log10(tick))),
            point=tick,
            trade_tick_size=tick,
            price_source=PriceSource.LAST,
            retrieved_at=end,
            quantity_step=0.001,
            contract_type="PERPETUAL",
        )
        run = analyze_sweep_v1(
            h4,
            spec,
            settings=sw_cfg,
            risk_settings=risk_cfg,
            leverage_settings=lev_cfg,
            eval_start=start,
        )
        sym_r = round(sum(t.r_net for t in run.trades), 1)
        if sym_r > 0:
            pos_syms += 1
        per_sym[sym] = {"trades": len(run.trades), "net_r": sym_r}
        all_trades.extend(run.trades)

    ordered = sorted(all_trades, key=lambda t: t.exit_time)
    rs = np.array([t.r_net for t in ordered], dtype=np.float64)
    pcts = np.array([t.pct_net for t in ordered], dtype=np.float64)
    n = len(rs)
    wr = round(100.0 * float((rs > 0).mean()), 1) if n else 0.0
    gw = float(rs[rs > 0].sum())
    gl = float(-rs[rs < 0].sum())
    pf = round(gw / gl, 2) if gl > 0 else 0.0
    mr = float(rs.mean()) if n else 0.0
    tr = mr / (float(rs.std(ddof=1)) / math.sqrt(n)) if n > 1 and rs.std(ddof=1) > 0 else 0.0
    mp = float(pcts.mean()) if n else 0.0
    tp_s = mp / (float(pcts.std(ddof=1)) / math.sqrt(n)) if n > 1 and pcts.std(ddof=1) > 0 else 0.0
    eq = np.cumsum(rs)
    dd = (
        float(np.max(np.maximum(0.0, np.maximum.accumulate(np.r_[0.0, eq])[:-1] - eq)))
        if n
        else 0.0
    )
    weeks = max(1.0, (end - start).days / 7.0)

    print(f"=== Sweep_Liquidity_v1 Production Engine Backtest ({start_str} -> {end_str}) ===")
    print(
        f"Trades: {n} | WR: {wr:.1f}% | PF: {pf:.2f} | NetR: {rs.sum():+.1f}R | "
        f"MeanR: {mr:+.3f}R (t={tr:+.2f}) | Mean%: {mp:+.2f}% (t={tp_s:+.2f}) | "
        f"DD: {dd:.1f}R | Trd/wk: {n / weeks:.2f} | Pos: {pos_syms}/{len(symbols)}"
    )
    print("Per symbol:", json.dumps(per_sym))
    return 0


def _ensure_registry_seeded(
    registry_store: RegistryStore, default_symbols: tuple[str, ...]
) -> tuple[str, ...]:
    """Seed ``symbols.json`` with the locked default Top-10 symbols on first launch if absent."""
    if not registry_store.exists:
        now = pd.Timestamp.now(tz="UTC")
        entries = tuple(SymbolEntry(symbol=s) for s in default_symbols)
        registry_store.mutate(lambda _cur: entries, expected_revision=None, now=now)
    return registry_store.read().active_symbols


def _run_live(base: dict, args: argparse.Namespace, symbols: tuple[str, ...]) -> int:
    log = get_logger("sweep_liquidity_v1")
    sw_cfg = load_sweep_v1_settings()
    risk_cfg = load_risk_settings()
    lev_cfg = load_leverage_settings()
    market_cfg = load_market_data_config()
    md_cfg = MarketDataSettings.from_config(base, market_cfg)
    stream_cfg = (market_cfg.get("binance") or {}).get("stream") or {}
    mgmt_cfg = load_management_settings()
    tg_cfg = load_telegram_settings()

    notifier: SweepV1Notifier | None = None
    if args.send:
        if not tg_cfg.enabled:
            log.error("Refused --send because configs/notify.yaml has telegram.enabled: false")
            return 2
        load_env()
        creds = TelegramCredentials.from_env(tg_cfg)
        notifier = SweepV1Notifier(settings=tg_cfg, credentials=creds)

    signals_dir = get_path(base, "signals_dir") / "sweep_v1"
    runtime_root = get_path(base, "runtime_dir")
    runtime_dir = runtime_root / "sweep_v1"
    cache_dir = runtime_dir / "cache"
    store = SweepV1Store(signals_dir)
    interval = (
        float(args.interval) if args.interval is not None else float(sw_cfg.poll_interval_seconds)
    )

    registry_store: RegistryStore | None = None
    initial_symbols = symbols
    if not args.symbols:
        registry_store = RegistryStore(
            runtime_root,
            default_symbol=md_cfg.symbol,
            max_symbols=mgmt_cfg.max_symbols,
            note_max_length=mgmt_cfg.note_max_length,
        )
        initial_symbols = _ensure_registry_seeded(registry_store, sw_cfg.symbols)

    source = BinanceFuturesMarketDataSource(
        base_url=md_cfg.binance_base_url,
        timeout_seconds=md_cfg.binance_timeout_seconds,
        contract_type=md_cfg.binance_contract_type,
        max_clock_skew_seconds=md_cfg.max_clock_skew_seconds,
        weight_budget_per_minute=int(stream_cfg.get("rest_weight_budget_per_minute", 900)),
        exchange_info_ttl_seconds=float(stream_cfg.get("exchange_info_ttl_seconds", 3600.0)),
        ip_guard=md_cfg.binance_ip_guard_path,
    )

    hub: BinanceStreamHub | None = None
    if not args.rest_poll:
        hub = BinanceStreamHub(
            initial_symbols,
            Timeframe.H4,
            include_book_ticker=False,
            allow_empty=True,
            market_url=str(stream_cfg.get("market_url", MARKET_STREAM_URL)),
            public_url=str(stream_cfg.get("public_url", PUBLIC_STREAM_URL)),
        )

    stop_flag = False

    def _handle_stop(signum, _frame) -> None:  # noqa: ANN001
        nonlocal stop_flag
        stop_flag = True
        log.info("Received signal %s; stopping cleanly after current cycle", signum)

    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)

    with RunnerLock(signals_dir / "bot.lock"):
        clear_stop_request(runtime_dir)
        log.info(
            "Starting Sweep_Liquidity_v1 (%s, hash=%s) | symbols=%d | feed=%s | "
            "hot_reload=%s | interval=%.0fs | telegram=%s",
            sw_cfg.rule_version,
            sw_cfg.params_hash,
            len(initial_symbols),
            "websocket(kline_4h)" if hub is not None else "rest",
            "ON" if registry_store is not None else "OFF",
            interval,
            "ENABLED" if notifier is not None else "DRY_RUN",
        )
        source.connect()
        if hub is not None:
            hub.start()
            if initial_symbols and not hub.wait_live(timeout=15.0):
                log.warning("WebSocket kline_4h stream still connecting; REST backfill ready")
        runner: SweepV1BotRunner | None = None
        try:
            clock_sym = initial_symbols[0] if initial_symbols else sw_cfg.symbols[0]
            source.verify_clock(clock_sym, pd.Timestamp.now(tz="UTC"))
            runner = SweepV1BotRunner(
                source=source,
                settings=sw_cfg,
                risk_settings=risk_cfg,
                leverage_settings=lev_cfg,
                store=store,
                notifier=notifier,
                heartbeat_path=runtime_dir / "bot_status.json",
                hub=hub,
                registry_store=registry_store,
                cache_dir=cache_dir if hub is not None else None,
            )
            cycles = 0
            while not stop_flag and not stop_requested(runtime_dir):
                cycles += 1
                reports = runner.run_cycle(symbols=symbols if registry_store is None else None)
                if len(reports) <= 20:
                    summary = ", ".join(f"{r.symbol}:{r.status}" for r in reports)
                else:
                    counts: dict[str, int] = {}
                    for r in reports:
                        counts[r.status] = counts.get(r.status, 0) + 1
                    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
                log.info(
                    "Cycle %d complete (%d symbols, rest_fetches=%d): %s",
                    cycles,
                    len(reports),
                    runner.rest_fetches,
                    summary,
                )
                if args.once or (args.max_cycles is not None and cycles >= args.max_cycles):
                    break
                slept = 0.0
                while not stop_flag and not stop_requested(runtime_dir) and slept < interval:
                    step = min(1.0, interval - slept)
                    if hub is not None:
                        if hub.wait_closed_event(step):
                            log.info("Closed H4 bar received via WebSocket; running cycle now")
                            break
                    else:
                        time.sleep(step)
                    slept += step
                    if runner.registry_changed_on_disk():
                        log.info("Registry symbols.json changed; applying immediately")
                        break
            if stop_requested(runtime_dir):
                log.info("Stop requested by dashboard; exiting cleanly")
                clear_stop_request(runtime_dir)
        finally:
            if runner is not None:
                runner.mark_stopped()
            if hub is not None:
                hub.stop()
            source.disconnect()
    return 0


def main() -> int:
    args = parse_args()
    base = load_config()
    sw_cfg = load_sweep_v1_settings()
    symbols = _parse_symbols(args.symbols, sw_cfg.symbols)
    if args.check_only:
        return _run_check_only(base, symbols, args.send)
    if args.backtest:
        return _run_backtest(base, symbols, args.start, args.end)
    return _run_live(base, args, symbols)


if __name__ == "__main__":
    sys.exit(main())
