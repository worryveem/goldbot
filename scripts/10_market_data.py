"""Signal bot - Market Data Engine: inspect / update closed H1 and H4 candles from MT5.

Flow:
    .env + configs/base.yaml + configs/market_data.yaml -> MT5 (read-only) -> symbol spec
    -> latest CLOSED bars per timeframe (forming bar dropped, validated, freshness check)
    -> ATR(14) by SMA of True Range (SWING-016) -> Bid/Ask quote with status.
    --sync additionally updates data/raw/<symbol>_<tf>.* incrementally (H1 and H4 directly
    from the broker) and stores the symbol specification next to the data.

Read-only: no order or position function is ever called (ARCH-001…008). Nothing is
written without --sync. ATR parity with MT5 is UNVERIFIED (SWING-017).

Usage:
    python scripts/10_market_data.py                     # check: spec, latest bars, ATR, quote
    python scripts/10_market_data.py --bars 50           # number of closed bars to fetch
    python scripts/10_market_data.py --symbol XAUUSDm    # exact broker symbol name
    python scripts/10_market_data.py --sync              # incremental update of data/raw
"""

from __future__ import annotations

import argparse
import sys

from gold_forecast.config import load_config, load_env, load_market_data_config
from gold_forecast.data.mt5_client import MT5Client, MT5Credentials, MT5Error
from gold_forecast.data.quality import QualityError
from gold_forecast.data.storage import MetadataMismatchError
from gold_forecast.market_data import (
    MarketDataError,
    MarketDataQualityError,
    MarketDataService,
    MarketDataSettings,
    MT5MarketDataSource,
    Timeframe,
)
from gold_forecast.utils.logger import get_logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Path to base YAML config")
    parser.add_argument("--market-config", default=None, help="Path to market_data YAML")
    parser.add_argument("--symbol", default=None, help="Exact broker symbol (default: config)")
    parser.add_argument("--bars", type=int, default=None, help="Closed bars per timeframe")
    parser.add_argument("--sync", action="store_true", help="Update data/raw incrementally")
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
        "%s | ATR(%d, %s) latest=%s (parity %s)",
        tf.value,
        atr.period,
        atr.method,
        atr.latest(),
        atr.parity_status,
    )
    return True


def main() -> int:
    args = parse_args()
    load_env()
    base = load_config(args.config)
    level = base.get("logging", {}).get("level", "INFO")
    get_logger("gold_forecast", level)
    log = get_logger("market_data", level)
    try:
        settings = MarketDataSettings.from_config(
            base, load_market_data_config(args.market_config), symbol=args.symbol
        )
        clock = settings.broker_clock()
    except (ValueError, MT5Error) as exc:
        log.error("Configuration error: %s", exc)
        return 1

    client = MT5Client(MT5Credentials.from_env())
    source = MT5MarketDataSource(client, clock, chunk_days=settings.chunk_days)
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
        if args.sync:
            for tf in settings.timeframes:
                result = service.sync_history(tf)
                log.info("Sync %s: mode=%s rows=%d", tf.value, result.mode, result.n_rows)
    except (MT5Error, MarketDataError, QualityError, MetadataMismatchError) as exc:
        log.error("%s", exc)
        return 1
    finally:
        service.disconnect()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
