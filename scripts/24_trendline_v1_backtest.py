"""Backtest of Trendline V1 with the production code (DEC-STRAT-008) on data.binance.vision.

Runs ``run_tlv1_backtest`` (M30 TL2 bar-model replay -> ``TlV1RiskEngine`` -> Signal Engine ->
BT-001...008 exit simulation) on Binance USDⓈ-M 30m klines from the static archive
data.binance.vision (no API weight: the Market Data Service is answered locally by
``LocalBinanceHttp``). Structure and the 30-day ATR median warm up from ``--start`` minus
``--warmup-days`` (default 34, as the frozen research model); touches of bars opening before
``--start`` are not traded. Trades are reported per period of their touch, so the result can
be compared with the research model (``TRENDLINE_V1`` of ``scripts/18_m15_lab.py``,
DEC-STRAT-007 §2). Symbol specifications: the stored paper manifest when it exists, else the
public Binance tick / lot sizes of ``scripts/23_m15_tl2_multi_backtest.py`` (in memory).

No order, no Telegram, no ledger, nothing written to ``data/paper`` (ARCH-007).

usage: python scripts/24_trendline_v1_backtest.py [--symbols BTCUSDT,ETHUSDT]
                                                  [--start 2025-01-05] [--end 2026-12-05]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from collections import Counter
from pathlib import Path

import pandas as pd

from gold_forecast.backtest import load_backtest_settings
from gold_forecast.backtest.trendline_v1 import run_tlv1_backtest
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
from gold_forecast.strategy.tlv1 import load_tlv1_settings
from gold_forecast.utils.logger import get_logger

_spec = importlib.util.spec_from_file_location(
    "m15_tl2_multi", Path(__file__).with_name("23_m15_tl2_multi_backtest.py")
)
multi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(multi)

TIMEFRAME = Timeframe.M30
PERIODS = {  # the research periods of DEC-STRAT-007 §2
    "2025": ("2025-01-05", "2025-12-05"),
    "2026": ("2025-12-05", "2026-12-05"),
}


def utc(text: str) -> pd.Timestamp:
    ts = pd.Timestamp(text)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def load_series(base, settings, symbol, start, end):  # noqa: ANN001, ANN201
    spec, source = multi.spec_dict(base, symbol)
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "30m"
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


def period_stats(trades: list, a: pd.Timestamp, b: pd.Timestamp) -> dict:
    """Closed trades whose touch bar opened in ``[a, b)``: count, WR, PF, net R, DD."""
    rs = [t.outcome().r_multiple for t in trades if a <= t.touched_at < b]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    peak = equity = dd = 0.0
    for r in rs:
        equity += r
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    months = max((b - a) / pd.Timedelta(days=30.4375), 1e-9)
    return {
        "trades": len(rs),
        "win_rate": round(len(wins) / len(rs), 4) if rs else None,
        "profit_factor": round(sum(wins) / -sum(losses), 3) if losses and sum(losses) else None,
        "net_r": round(sum(rs), 2),
        "expectancy_r": round(sum(rs) / len(rs), 3) if rs else None,
        "max_drawdown_r": round(dd, 2),
        "trades_per_month": round(len(rs) / months, 1),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    ap.add_argument("--start", default="2025-01-05")
    ap.add_argument("--end", default="2026-12-05")
    ap.add_argument("--warmup-days", type=int, default=34)
    args = ap.parse_args()
    base = load_config()
    get_logger("gold_forecast", "WARNING")
    start, end = utc(args.start), utc(args.end)
    data_start = start - pd.Timedelta(days=args.warmup_days)
    v1 = load_tlv1_settings()
    risk = load_risk_settings()
    report: dict = {
        "decision": "DEC-STRAT-008",
        "rule_version": v1.rule_version,
        "config_hash": v1.params_hash,
        "data_start_utc": str(data_start),
        "trade_period_utc": [str(start), str(end)],
        "fees": None if risk.fees is None else [risk.fees.entry_rate, risk.fees.exit_rate],
        "symbols": {},
    }
    for symbol in [s.strip().upper() for s in args.symbols.split(",") if s.strip()]:
        t0 = time.perf_counter()
        md = MarketDataSettings.from_config(base, load_market_data_config(), symbol=symbol)
        spec, series, source = load_series(base, md, symbol, data_start, end)
        result, run, touches = run_tlv1_backtest(
            series,
            spec=spec,
            analysis_start_utc=data_start,
            strategy_settings=v1,
            risk_settings=risk,
            signal_settings=load_signal_settings().for_timeframe(TIMEFRAME),
            leverage_settings=load_leverage_settings(),
            settings=load_backtest_settings(),
            trade_from_utc=start,
        )
        closed = [t for t in result.trades if t.status.value == "CLOSED"]
        out = {
            "spec_source": source,
            "blocked": result.blocked,
            "problems": list(result.problems),
            "bars": run.bars_processed,
            "touches_traded_window": len(touches),
            "decisions": result.decisions,
            "risk_reasons": dict(Counter(result.risk_reasons).most_common())
            if isinstance(result.risk_reasons, list)
            else result.risk_reasons,
            "signals": len(result.trades),
            "open_at_end": len(result.trades) - len(closed),
            "all": period_stats(closed, start, end),
            "periods": {
                name: period_stats(closed, utc(a), utc(b)) for name, (a, b) in PERIODS.items()
            },
            "seconds": round(time.perf_counter() - t0, 1),
        }
        report["symbols"][symbol] = out
        print(symbol, json.dumps({k: out[k] for k in ("all", "periods", "seconds")}))
    out_dir = get_path(base, "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"trendline_v1_production_{start:%Y%m%d}_{end:%Y%m%d}.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
