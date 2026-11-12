"""Step 4 - Evaluate trained models on the test split.

Planned flow:
    artifacts/models/ + data/processed/test -> predictions -> MAE, RMSE, MAPE,
    directional accuracy, skill vs. baseline -> artifacts/metrics/ + artifacts/figures/

STATUS: PLACEHOLDER - exits with NotImplementedError.

Usage:
    python scripts/04_evaluate.py [--config configs/base.yaml]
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
    logger = get_logger("evaluate", config["logging"]["level"])
    logger.info("Evaluation will write to %s", config["paths"]["metrics_dir"])
    raise NotImplementedError("Evaluation is not implemented yet.")


if __name__ == "__main__":
    main()
