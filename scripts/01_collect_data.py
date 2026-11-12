"""Step 1 - Collect historical XAUUSD H1 candles from MetaTrader 5.

Planned flow:
    load .env + configs/base.yaml -> MT5Client.connect -> fetch_rates(start, end in UTC)
    -> keep closed candles -> basic quality checks -> save to data/raw/ (Parquet).

STATUS: PLACEHOLDER - exits with NotImplementedError.

Usage:
    python scripts/01_collect_data.py [--config configs/base.yaml]
"""

from __future__ import annotations

import argparse

from gold_forecast.config import load_config, load_env, resolve_date_range
from gold_forecast.utils.logger import get_logger


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Path to base YAML config")
    args = parser.parse_args()

    load_env()
    config = load_config(args.config)
    logger = get_logger("collect_data", config["logging"]["level"])
    start, end = resolve_date_range(config)
    logger.info(
        "Planned download: %s %s from %s to %s (UTC)",
        config["data"]["symbol"],
        config["data"]["timeframe"],
        start.isoformat(),
        end.isoformat(),
    )
    raise NotImplementedError("Data collection is not implemented yet (next step).")


if __name__ == "__main__":
    main()
