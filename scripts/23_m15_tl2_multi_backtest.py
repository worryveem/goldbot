"""Research backtest: production M15 TL2 (DEC-STRAT-006) on several Binance USDⓈ-M symbols.

Runs exactly the pipeline of ``scripts/15_backtest.py`` (``run_tl_backtest``: body swings ->
Dow -> A-B-C-D trendline -> entry -> unchanged Risk Engine -> Signal, BT-001...008 bar model)
for symbols that have no stored paper-run specification. The production backtest needs
``data/paper/manifests/<symbol>.symbol.json``, which only the paper run writes through the
Binance REST API; research must use data.binance.vision only, so a symbol without a manifest
gets an in-memory specification built from the public Binance contract tick / lot sizes below
(marked ``spec_source: assumed`` in the report). Nothing is written to ``data/paper``; BTCUSDT
uses its stored manifest. No API request, no ledger, no Telegram, no order (ARCH-007).

usage: python scripts/23_m15_tl2_multi_backtest.py --symbol ETHUSDT [--start 2025-12-05]
                                                   [--end 2026-12-05]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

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
from gold_forecast.signals import load_signal_settings
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.tl import load_tl_settings
from gold_forecast.utils.logger import get_logger

_spec = importlib.util.spec_from_file_location(
    "m15_backtest", Path(__file__).with_name("15_backtest.py")
)
bt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bt)

TIMEFRAME = bt.TIMEFRAME
# Public Binance USDⓈ-M PERPETUAL filters (PRICE_FILTER tickSize, LOT_SIZE stepSize).
ASSUMED = {
    "ETHUSDT": {"tick": 0.01, "step": 0.001, "digits": 2, "base": "ETH"},
    "SOLUSDT": {"tick": 0.01, "step": 1.0, "digits": 2, "base": "SOL"},
    "XRPUSDT": {"tick": 0.0001, "step": 0.1, "digits": 4, "base": "XRP"},
    "BNBUSDT": {"tick": 0.01, "step": 0.01, "digits": 2, "base": "BNB"},
}


def spec_dict(base: dict, symbol: str) -> tuple[dict, str]:
    path = get_path(base, "paper_dir") / "manifests" / f"{symbol.lower()}.symbol.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8")), "paper_manifest"
    a = ASSUMED[symbol]
    return (
        {
            "symbol": symbol,
            "contract_type": "PERPETUAL",
            "currency_base": a["base"],
            "currency_profit": "USDT",
            "digits": a["digits"],
            "trade_tick_size": a["tick"],
            "quantity_step": a["step"],
        },
        "assumed",
    )


def load_series(base, settings, symbol, start, end):  # noqa: ANN001, ANN201
    spec, source = spec_dict(base, symbol)
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "15m"
    rows = read_kline_rows(fetch_archives(archive_files(symbol, TIMEFRAME, start, end), cache))
    http = LocalBinanceHttp(rows, spec, server_time=end)
    source_md = BinanceFuturesMarketDataSource(
        http_get=http, contract_type=settings.binance_contract_type
    )
    service = MarketDataService(source_md, settings, now=lambda: end)
    service.connect()
    try:
        sym_spec = service.get_symbol_info()
        series = service.get_historical_candles(TIMEFRAME, start, end, now=end)
    finally:
        service.disconnect()
    paths = {"/fapi/v1/ping", "/fapi/v1/time", "/fapi/v1/exchangeInfo", "/fapi/v1/klines"}
    assert set(http.calls) <= paths  # answered locally: no API request
    return sym_spec, series, source


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--start", default="2025-12-05")
    ap.add_argument("--end", default="2026-12-05")
    args = ap.parse_args()
    base = load_config()
    get_logger("gold_forecast", "WARNING")
    symbol = args.symbol.upper()
    start, end = bt.utc_day(args.start), bt.utc_day(args.end)
    settings = MarketDataSettings.from_config(base, load_market_data_config(), symbol=symbol)
    t0 = time.perf_counter()
    spec, series, source = load_series(base, settings, symbol, start, end)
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
    stats = bt.statistics(result, replay, start, end)
    stats["spec_source"] = source
    stats["seconds"] = round(time.perf_counter() - t0, 1)
    out_dir = get_path(base, "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{symbol.lower()}_m15_tl2_multi_{start:%Y%m%d}_{end:%Y%m%d}"
    report = {"statistics": stats, "result": result.to_dict(), "strategy": replay.run.to_view()}
    (out_dir / f"{stem}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    keys = (
        "touches",
        "signals",
        "closed_trades",
        "win_rate",
        "wins_losses",
        "profit_factor",
        "expectancy_r",
        "net_r",
        "max_drawdown_r",
        "spec_source",
        "seconds",
    )
    print(symbol, json.dumps({k: stats.get(k) for k in keys}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
