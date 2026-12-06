"""Backtest of the M15 Trendline Strategy V2 on Binance USDⓈ-M history (DEC-STRAT-002).

Same engines as the live M15 bot (body swings -> Dow -> A-B-C-D trendline -> entry -> the
unchanged Risk Engine -> Signal, ENG-33), replayed on closed M15 bars with the conservative
bar model: a bar touches when its range reaches the band at the line price hardest to reach
inside the bar; the touch is known at the bar close and its intrabar instant is unknown. This
is **not** a test of the realtime entry (BT-001...BT-008, ENTRY-007).

Candles come from the public archive data.binance.vision (cached under data/raw/binance_vision):
**no Binance API request** is made, so a running bot's IP weight is untouched. The symbol
specification is the one the paper run stored (data/paper/manifests/<symbol>.symbol.json).
Nothing is stored in the signal ledger, nothing is sent to Telegram, no order exists
(ARCH-007). Report: artifacts/reports/backtest/.

Usage:
    python scripts/15_backtest.py --start 2026-09-05 --end 2026-12-05
    python scripts/15_backtest.py --start 2025-12-05 --end 2026-12-05 --symbols BTCUSDT
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter

import pandas as pd

from gold_forecast.backtest import load_backtest_settings
from gold_forecast.backtest.trendline import run_tl_backtest
from gold_forecast.backtest.vision import (
    LocalBinanceHttp,
    archive_files,
    fetch_archives,
    read_kline_rows,
)
from gold_forecast.config import get_path, load_config, load_market_data_config
from gold_forecast.market_data import MarketDataService, MarketDataSettings
from gold_forecast.market_data.binance import BinanceFuturesMarketDataSource
from gold_forecast.market_data.models import Timeframe
from gold_forecast.signals import load_signal_settings
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.tl import load_tl_settings
from gold_forecast.utils.logger import get_logger

TIMEFRAME = Timeframe.M15


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, help="Analysis anchor, UTC date")
    parser.add_argument("--end", required=True, help="End, UTC date (exclusive)")
    parser.add_argument("--symbols", default=None, help="Comma separated (default: config)")
    return parser.parse_args()


def utc_day(text: str) -> pd.Timestamp:
    ts = pd.Timestamp(text)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return ts.floor("15min")


def load_series(base: dict, settings: MarketDataSettings, symbol: str, start, end):  # noqa: ANN001, ANN201
    spec_path = get_path(base, "paper_dir") / "manifests" / f"{symbol.lower()}.symbol.json"
    if not spec_path.is_file():
        raise FileNotFoundError(f"{spec_path} missing: provision the paper run once")
    spec_dict = json.loads(spec_path.read_text(encoding="utf-8"))
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "15m"
    rows = read_kline_rows(fetch_archives(archive_files(symbol, TIMEFRAME, start, end), cache))
    http = LocalBinanceHttp(rows, spec_dict, server_time=end)
    source = BinanceFuturesMarketDataSource(
        http_get=http, contract_type=settings.binance_contract_type
    )
    service = MarketDataService(source, settings, now=lambda: end)
    service.connect()
    try:
        spec = service.get_symbol_info()
        series = service.get_historical_candles(TIMEFRAME, start, end, now=end)
    finally:
        service.disconnect()
    paths = {"/fapi/v1/ping", "/fapi/v1/time", "/fapi/v1/exchangeInfo", "/fapi/v1/klines"}
    assert set(http.calls) <= paths  # answered locally: no API request
    return spec, series


def statistics(result, replay, start, end) -> dict:  # noqa: ANN001
    run = replay.run
    trades = list(result.trades)
    closed = [t for t in trades if t.status.value == "CLOSED"]
    days = (end - start) / pd.Timedelta(days=1)
    all_m = result.metrics["ALL"]
    return {
        "bars": run.bars_processed,
        "lines": dict(Counter(ln.direction.value for ln in run.trendlines)),
        "line_status": dict(Counter(ln.status.value for ln in run.trendlines)),
        "dow_share_pct": {
            k: round(100 * v / max(run.bars_processed, 1), 1)
            for k, v in Counter(s.trend.value for s in run.states).items()
        },
        "touches": len(replay.events),
        "touches_by_side": dict(Counter(e.side.value for e in replay.events)),
        "decisions": result.decisions,
        "risk_reasons": dict(Counter(result.risk_reasons).most_common())
        if isinstance(result.risk_reasons, list)
        else result.risk_reasons,
        "signals": len(trades),
        "signals_by_side": dict(Counter(t.side.value for t in trades)),
        "signals_per_week": round(len(trades) / days * 7, 2) if days else None,
        "signals_per_month": dict(
            sorted(Counter(t.touched_at.strftime("%Y-%m") for t in trades).items())
        ),
        "closed_trades": len(closed),
        "open_trades": len(trades) - len(closed),
        "win_rate": all_m.win_rate,
        "wins_losses": [all_m.wins, all_m.losses],
        "profit_factor": all_m.profit_factor,
        "expectancy_r": all_m.expectancy_r,
        "net_r": all_m.net_r,
        "net_usdt": all_m.net_usdt,
        "max_drawdown_r": all_m.max_drawdown_r,
        "max_drawdown_usdt": all_m.max_drawdown_usdt,
        "in_sample": result.metrics["IN_SAMPLE"].to_dict(),
        "out_of_sample": result.metrics["OUT_OF_SAMPLE"].to_dict(),
    }


def main() -> int:
    args = parse_args()
    base = load_config()
    get_logger("gold_forecast", "WARNING")
    log = get_logger("backtest", base.get("logging", {}).get("level", "INFO"))
    start, end = utc_day(args.start), utc_day(args.end)
    if start >= end:
        log.error("--start must be before --end")
        return 1
    md = load_market_data_config()
    default = MarketDataSettings.from_config(base, md).symbol
    symbols = [s.strip().upper() for s in (args.symbols or default).split(",") if s.strip()]
    out_dir = get_path(base, "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict = {"timeframe": TIMEFRAME.value, "period_utc": [str(start), str(end)]}
    for symbol in symbols:
        settings = MarketDataSettings.from_config(base, md, symbol=symbol)
        t0 = time.perf_counter()
        try:
            spec, series = load_series(base, settings, symbol, start, end)
        except FileNotFoundError as exc:
            log.error("%s", exc)
            summary[symbol] = {"error": str(exc)}
            continue
        t_data = time.perf_counter() - t0
        result, replay = run_tl_backtest(
            series,
            spec=spec,
            analysis_start_utc=start,
            strategy_settings=load_tl_settings().for_timeframe(TIMEFRAME),
            risk_settings=load_risk_settings(),
            signal_settings=load_signal_settings().for_timeframe(TIMEFRAME),
            leverage_settings=load_leverage_settings(),
            settings=load_backtest_settings(),
        )
        stats = statistics(result, replay, start, end)
        stats["seconds"] = {
            "data": round(t_data, 1),
            "pipeline": round(time.perf_counter() - t0 - t_data, 1),
        }
        stem = f"{symbol.lower()}_m15_tl2_{start:%Y%m%d}_{end:%Y%m%d}"
        report = {"statistics": stats, "result": result.to_dict(), "strategy": replay.run.to_view()}
        (out_dir / f"{stem}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        stats["report"] = str(out_dir / f"{stem}.json")
        summary[symbol] = stats
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
