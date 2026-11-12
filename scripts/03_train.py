"""Step 3 - Train forecasting models (baseline, XGBoost, LSTM, GRU).

Planned flow:
    data/processed/ -> fit one model per (model, horizon) on train, tune on validation
    -> save to artifacts/models/

STATUS: PLACEHOLDER - exits with NotImplementedError.

Usage:
    python scripts/03_train.py [--config configs/base.yaml] [--models configs/models.yaml]
"""

from __future__ import annotations

import argparse

from gold_forecast.config import load_config, load_model_config
from gold_forecast.utils.logger import get_logger


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Path to base YAML config")
    parser.add_argument("--models", default=None, help="Path to models YAML config")
    args = parser.parse_args()

    config = load_config(args.config)
    model_config = load_model_config(args.models)
    logger = get_logger("train", config["logging"]["level"])
    logger.info("Configured models: %s", ", ".join(model_config))
    raise NotImplementedError("Model training is not implemented yet.")


if __name__ == "__main__":
    main()
