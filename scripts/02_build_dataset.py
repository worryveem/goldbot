"""Step 2 - Build the modelling dataset from raw candles.

Planned flow:
    data/raw/ -> quality checks (UTC index, gaps) -> data/interim/
    -> build_features + make_targets (T+1H, T+4H) -> chronological_split with purge gap
    -> data/processed/{train,validation,test}.parquet

STATUS: PLACEHOLDER - exits with NotImplementedError.

Usage:
    python scripts/02_build_dataset.py [--config configs/base.yaml]
"""

from __future__ import annotations

import argparse

from gold_forecast.config import load_config
from gold_forecast.utils.logger import get_logger


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Path to base YAML config")
    args = parser.parse_args()

    config = load_config(args.config)
    logger = get_logger("build_dataset", config["logging"]["level"])
    logger.info("Planned horizons (hours): %s", config["target"]["horizons_hours"])
    raise NotImplementedError("Dataset building is not implemented yet.")


if __name__ == "__main__":
    main()
