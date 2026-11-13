"""Step 1 - Collect historical XAUUSD H1 candles from MetaTrader 5.

Flow:
    .env + configs/base.yaml (+ CLI overrides) -> MT5Client.connect (try/finally shutdown)
    -> resolve symbol -> verify broker clock -> fetch closed candles (chunked, UTC)
    -> merge with existing raw files (incremental) -> quality report
    -> data/raw/<symbol>_<tf>.parquet / .csv / .meta.json (atomic writes)

Read-only: no orders are ever sent.

Usage:
    python scripts/01_collect_data.py                    # incremental update (default)
    python scripts/01_collect_data.py --check-only       # connection/symbol/config only
    python scripts/01_collect_data.py --full-refresh     # re-download, old files backed up
    python scripts/01_collect_data.py --symbol XAUUSDm --start 2022-01-01 --end 2024-01-01
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime

from gold_forecast.config import load_config, load_env
from gold_forecast.data.collect import (
    CheckResult,
    CollectionResult,
    CollectionSettings,
    collect,
    run_check,
)
from gold_forecast.data.mt5_client import BrokerInfo, MT5Client, MT5Credentials, MT5Error
from gold_forecast.data.quality import QualityError
from gold_forecast.data.storage import MetadataMismatchError
from gold_forecast.utils.logger import get_logger, log_duration


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Path to base YAML config")
    parser.add_argument("--symbol", default=None, help="Broker symbol (default: data.symbol)")
    parser.add_argument("--start", default=None, help="Start date, ISO format, UTC if naive")
    parser.add_argument("--end", default=None, help="End date, ISO format (default: now, UTC)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--full-refresh",
        action="store_true",
        help="Re-download the whole range and replace raw files (old files are backed up)",
    )
    mode.add_argument(
        "--check-only",
        action="store_true",
        help="Only check connection, symbol and configuration; download and write nothing",
    )
    return parser.parse_args()


def describe_broker(broker: BrokerInfo | None) -> str:
    return f"{broker.company} / {broker.server}" if broker else "unknown broker"


def print_check(result: CheckResult, settings: CollectionSettings) -> None:
    broker = result.broker
    print("\n=== MT5 check (nothing downloaded or written) ===")
    print(f"Connection      : OK ({describe_broker(broker)})")
    if broker:
        print(f"Account type    : {broker.account_type}   Max bars in chart: {broker.max_bars}")
    print(f"Symbol          : {result.symbol} {settings.timeframe}")
    print(f"Requested range : {settings.start.isoformat()} -> {settings.end.isoformat()}")
    estimated = (
        f"UTC{result.estimated_offset_hours:+d}"
        if result.estimated_offset_hours is not None
        else "unknown (market closed / no fresh tick)"
    )
    configured = (
        f"UTC{result.configured_offset_hours:+g} ({settings.broker_timezone} "
        f"{settings.broker_time_offset_hours:+d}h)"
        if result.configured_offset_hours is not None
        else "not configured"
    )
    print(f"Server clock    : estimated {estimated}; configured {configured}")
    print(f"Existing rows   : {result.existing_rows if result.existing_rows is not None else '-'}")
    if result.ok:
        print("Configuration   : OK, ready to collect")
    for problem in result.problems:
        print(f"PROBLEM         : {problem}")


def print_result(result: CollectionResult, broker_desc: str) -> None:
    print("\n=== Data collection summary ===")
    print(f"Connection      : OK ({broker_desc})")
    print(f"Symbol          : {result.symbol} {result.timeframe}")
    print(f"Mode            : {result.mode}")
    print(
        f"Requested range : {result.requested_start.isoformat()} -> "
        f"{result.requested_end.isoformat()}"
    )
    print(f"Downloaded from : {result.fetch_start.isoformat()} ({result.n_downloaded} candles)")
    print(f"Actual range    : {result.data_start} -> {result.data_end}")
    print(f"Total candles   : {result.n_rows}")
    if result.merge:
        m = result.merge
        print(f"Merge           : +{m.n_added} new, {m.n_overlap} overlap, {m.n_changed} revised")
    print("Quality         :")
    for line in result.report.summary_lines():
        print(f"  {line}")
    if result.backup_dir:
        print(f"Backup          : {result.backup_dir}")
    for path in result.saved_paths:
        print(f"Saved           : {path}")
    if not result.saved_paths:
        print("Saved           : nothing (no new data)")


def main() -> int:
    args = parse_args()
    load_env()
    config = load_config(args.config)
    level = config["logging"]["level"]
    get_logger("gold_forecast", level)  # handler for all package loggers
    logger = get_logger("collect_data", level)

    now = datetime.now(UTC)
    try:
        settings = CollectionSettings.from_config(
            config, now, symbol=args.symbol, start=args.start, end=args.end
        )
    except (ValueError, KeyError) as exc:
        logger.error("Invalid configuration: %s", exc)
        return 1
    logger.info(
        "Requested %s %s from %s to %s (UTC)",
        settings.symbol,
        settings.timeframe,
        settings.start.isoformat(),
        settings.end.isoformat(),
    )

    client = MT5Client(MT5Credentials.from_env())
    try:
        with log_duration(logger, "Data collection"):
            client.connect()
            try:
                if args.check_only:
                    check = run_check(client, settings, now)
                    print_check(check, settings)
                    return 0 if check.ok else 1
                result = collect(client, settings, now, full_refresh=args.full_refresh)
            finally:
                client.shutdown()
    except QualityError as exc:
        logger.error("%s. Nothing was written.", exc)
        return 1
    except (MT5Error, MetadataMismatchError) as exc:
        logger.error("%s", exc)
        return 1
    print_result(result, describe_broker(client.broker))
    return 0


if __name__ == "__main__":
    sys.exit(main())
