"""Step 4 - Evaluate trained models: validation report, one-time final test, latest forecast.

Flow:
    artifacts/models/xgboost/ (registry + models) + data/processed/splits/<split>.parquet
    -> predictions (baseline + XGBoost on the same samples) -> MAE, RMSE, MAPE, directional
       accuracy, improvement vs baseline, error by volatility regime
    -> artifacts/metrics/xgboost/<split>_*.{csv,md,json}
       artifacts/figures/xgboost/<split>/*.png (+ actual_vs_predicted.html)
       artifacts/predictions/{baseline,xgboost}/*_test.{parquet,csv} (test only)

Test protection: --test needs a completed, recorded model selection (validation MAE) for
every horizon. It writes artifacts/metrics/xgboost/test_evaluation_record.json; after
that, scripts/03_train.py refuses to retrain without --retrain-after-test. Nothing is
tuned or selected here.

Usage:
    python scripts/04_evaluate.py                 # validation report + figures (default)
    python scripts/04_evaluate.py --test          # FINAL test evaluation (run once)
    python scripts/04_evaluate.py --latest        # forecast from the latest candle (JSON)
    python scripts/04_evaluate.py --skip-plots
"""

from __future__ import annotations

import argparse
import json
import sys

from gold_forecast.config import load_config, load_model_config
from gold_forecast.models.inputs import InputValidationError, ModelSettings
from gold_forecast.utils.logger import get_logger, log_duration


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Base YAML config (configs/base.yaml)")
    parser.add_argument(
        "--models-config",
        "--models",
        dest="models_config",
        default=None,
        help="Model YAML config (configs/models.yaml)",
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Final evaluation on the test split (after model selection)",
    )
    parser.add_argument(
        "--latest",
        action="store_true",
        help="Forecast T+1H / T+4H from the latest inference-ready candle",
    )
    parser.add_argument("--skip-plots", action="store_true", help="Do not render figures")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    level = config["logging"]["level"]
    get_logger("gold_forecast", level)
    logger = get_logger("evaluate", level)
    try:
        settings = ModelSettings.from_configs(config, load_model_config(args.models_config))
    except (KeyError, ValueError, FileNotFoundError) as exc:
        logger.error("Invalid configuration: %s", exc)
        return 1

    from gold_forecast.evaluation.compare import comparison_markdown
    from gold_forecast.evaluation.evaluate import SelectionNotCompletedError, evaluate_split
    from gold_forecast.models.inference import predict_latest, save_forecast
    from gold_forecast.models.registry import ArtifactPaths

    try:
        if args.latest:
            forecast = predict_latest(settings)
            path = save_forecast(forecast, ArtifactPaths.from_settings(settings))
            print(json.dumps(forecast, indent=2, ensure_ascii=False))
            print(f"\nSaved: {path}")
            return 0
        split = "test" if args.test else "validation"
        with log_duration(logger, f"Evaluation ({split})"):
            result = evaluate_split(settings, split, make_figures=not args.skip_plots)
    except SelectionNotCompletedError as exc:
        logger.error("%s", exc)
        return 2
    except (InputValidationError, FileNotFoundError, KeyError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    title = "FINAL TEST (after validation-based selection)" if args.test else "Validation"
    print(f"\n=== {title} ===")
    print(comparison_markdown(result.comparison))
    print("Error by volatility regime (MAE, USD):")
    pivot = result.regime_table.pivot_table(
        index=["horizon", "model_name"], columns="regime", values="mae"
    )
    print(pivot.round(3).to_string())
    for note in result.notes:
        print(f"  - {note}")
    print(f"\nMetrics : {settings.metrics_dir / 'xgboost'}")
    if not args.skip_plots:
        print(f"Figures : {settings.figures_dir / 'xgboost' / split}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
