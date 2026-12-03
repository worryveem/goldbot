"""Signal bot - Market Data Engine: inspect closed H1 and H4 candles from Binance USDⓈ-M.

Flow:
    configs/market_data.yaml -> Binance USDⓈ-M public market data (read-only, no API key,
    Q-108) -> symbol spec (exchangeInfo tickSize / stepSize) -> latest CLOSED bars per
    timeframe (forming bar dropped, validated, freshness check) -> ATR(14) by SMA of True
    Range (SWING-016) -> best Bid/Ask quote with status.

Read-only: no order, account or position endpoint exists (ARCH-001…008). Nothing is written.
The MT5 history store (data/raw, research stage) is not updated here any more (Q-108).

Usage:
    python scripts/10_market_data.py                     # check: spec, latest bars, ATR, quote
    python scripts/10_market_data.py --bars 50           # number of closed bars to fetch
    python scripts/10_market_data.py --symbol BTCUSDT    # exact Binance symbol
"""

from __future__ import annotations

import argparse
import sys

from gold_forecast.config import load_config, load_market_data_config
from gold_forecast.market_data import (
    BinanceError,
    MarketDataError,
    MarketDataQualityError,
    MarketDataService,
    MarketDataSettings,
    SymbolSpecificationError,
    Timeframe,
    build_market_data_source,
)
from gold_forecast.utils.logger import get_logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Path to base YAML config")
    parser.add_argument("--market-config", default=None, help="Path to market_data YAML")
    parser.add_argument("--symbol", default=None, help="Exact symbol (default: config)")
    parser.add_argument("--bars", type=int, default=None, help="Closed bars per timeframe")
    return parser.parse_args()


def report_timeframe(service: MarketDataService, tf: Timeframe, bars: int | None, log) -> bool:
    try:
        series = service.get_latest_closed_candles(tf, bars)
    except MarketDataQualityError as exc:
        log.error("%s rejected: %s", tf.value, exc.result.summary())
        for issue in exc.result.issues:
            log.error("  %s: %s (%d) %s", issue.code, issue.message, issue.count, issue.examples)
        return False
    latest = series.latest()
    atr = service.calculate_atr(series)
    log.info("%s | %s", tf.value, series.quality.summary())
    if latest is not None:
        log.info(
            "%s | latest closed bar open=%s close_time=%s O=%s H=%s L=%s C=%s",
            tf.value,
            latest.open_time,
            latest.close_time,
            latest.open,
            latest.high,
            latest.low,
            latest.close,
        )
    log.info(
        "%s | ATR(%d, %s) latest=%s",
        tf.value,
        atr.period,
        atr.method,
        atr.latest(),
    )
    return True


def main() -> int:
    args = parse_args()
    base = load_config(args.config)
    level = base.get("logging", {}).get("level", "INFO")
    get_logger("gold_forecast", level)
    log = get_logger("market_data", level)
    try:
        settings = MarketDataSettings.from_config(
            base, load_market_data_config(args.market_config), symbol=args.symbol
        )
        source = build_market_data_source(settings)
    except (ValueError, MarketDataError) as exc:
        log.error("Configuration error: %s", exc)
        return 1

    service = MarketDataService(source, settings)
    ok = True
    try:
        spec = service.connect()
        log.info("Symbol spec: %s", spec.to_dict())
        for tf in settings.timeframes:
            ok &= report_timeframe(service, tf, args.bars, log)
        quote = service.get_current_quote()
        log.info(
            "Quote %s: status=%s bid=%s ask=%s spread=%s time=%s %s",
            quote.symbol,
            quote.status.value,
            quote.bid,
            quote.ask,
            quote.spread,
            quote.quote_time,
            quote.reasons,
        )
    except (BinanceError, SymbolSpecificationError, MarketDataError) as exc:
        log.error("%s", exc)
        return 1
    finally:
        service.disconnect()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
