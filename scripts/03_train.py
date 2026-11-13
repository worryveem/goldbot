"""Step 3 - Train the naive baseline and XGBoost (direct close + return) per horizon.

Flow:
    data/processed/splits/{train,validation}.parquet + feature schema (step 02b)
    -> validate -> baseline -> XGBoost (tuning on train with purged walk-forward CV,
       top-k candidates scored once on validation) -> select per horizon by validation MAE
    -> artifacts/models/xgboost/*.json + model_registry.json
       artifacts/predictions/{baseline,xgboost}/*_validation.{parquet,csv}
       artifacts/metrics/xgboost/ (validation comparison, tuning history, importance)

The test split is never read here. Once a final test evaluation has been recorded
(scripts/04_evaluate.py --test), this script refuses to retrain unless
--retrain-after-test is passed (the event is recorded in the registry history).

Default run (no flags): every configured horizon (1h, 4h), both objectives, tuning as set
in configs/models.yaml (xgboost.tuning.enabled: true), final refit on train + validation.

Usage:
    python scripts/03_train.py                    # all horizons, tuning per config
    python scripts/03_train.py --no-tune          # default hyper-parameters only (fast)
    python scripts/03_train.py --horizon 1        # only T+1H (repeatable: --horizon 4)
    python scripts/03_train.py --check-only       # validate inputs, train nothing
    python scripts/03_train.py --config configs/base.yaml --models-config configs/models.yaml
"""

from __future__ import annotations

import argparse
import sys

from gold_forecast.config import load_config, load_model_config
from gold_forecast.models.inputs import InputValidationError, ModelSettings, TestDataAccessError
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
        "--model",
        default="xgboost",
        choices=["xgboost"],
        help="Model family (the naive baseline is always computed for comparison)",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        action="append",
        default=None,
        help="Horizon in hours (repeatable). Default: every horizon in base.yaml",
    )
    parser.add_argument("--all", action="store_true", help="All configured horizons (default)")
    tune = parser.add_mutually_exclusive_group()
    tune.add_argument(
        "--tune",
        dest="tune",
        action="store_true",
        default=None,
        help="Force hyper-parameter tuning",
    )
    tune.add_argument(
        "--no-tune", dest="tune", action="store_false", help="Use xgboost.default_params only"
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate config and train/validation data; train nothing",
    )
    parser.add_argument(
        "--retrain-after-test",
        action="store_true",
        help="Allow retraining after a recorded test evaluation (deliberate new experiment)",
    )
    return parser.parse_args()


def print_validation_summary(result) -> None:
    from gold_forecast.evaluation.compare import comparison_markdown

    print("\n=== Validation results (model selection split) ===")
    print(comparison_markdown(result.validation_comparison))
    print("Selection (lowest validation MAE, test not used):")
    for h, sel in sorted(result.registry["selection"].items()):
        print(f"  {h}: {sel['best_model']}")
    print("\nTrain (in-sample) vs validation MAE:")
    from gold_forecast.evaluation.compare import train_vs_validation

    table = train_vs_validation(result.train_comparison, result.validation_comparison)
    for r in table.itertuples():
        print(
            f"  {r.model_name:<15} train MAE {r.mae_train:9.3f}  validation MAE "
            f"{r.mae_validation:9.3f}  ratio {r.mae_ratio_validation_to_train:6.2f}"
        )


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    level = config["logging"]["level"]
    get_logger("gold_forecast", level)
    logger = get_logger("train", level)
    try:
        settings = ModelSettings.from_configs(config, load_model_config(args.models_config))
    except (KeyError, ValueError, FileNotFoundError) as exc:
        logger.error("Invalid configuration: %s", exc)
        return 1
    horizons = None if args.all or not args.horizon else tuple(sorted(set(args.horizon)))

    from gold_forecast.models.training import check_inputs, run_training

    try:
        if args.check_only:
            summary = check_inputs(settings)
            print("\n=== Check only (nothing trained or written; test split not read) ===")
            for key, value in summary.items():
                print(f"{key:<20}: {value}")
            tune = settings.tuning.enabled if args.tune is None else args.tune
            print(f"{'horizons':<20}: {list(horizons or settings.horizons)}")
            print(
                f"{'objectives':<20}: {list(settings.objectives)}  tuning={tune}  "
                f"final_fit={settings.final_fit}  device={settings.device}"
            )
            return 0
        with log_duration(logger, "Training"):
            result = run_training(
                settings,
                horizons=horizons,
                tune=args.tune,
                allow_retrain_after_test=args.retrain_after_test,
            )
    except TestDataAccessError as exc:
        logger.error("%s", exc)
        return 2
    except (InputValidationError, FileNotFoundError, ValueError) as exc:
        logger.error("%s", exc)
        logger.error("Fix the dataset first: python scripts/02_build_dataset.py")
        return 1
    print_validation_summary(result)
    print(f"\nModels   : {settings.models_dir / 'xgboost'}")
    print(f"Metrics  : {settings.metrics_dir / 'xgboost'}")
    print("Next     : python scripts/04_evaluate.py  (validation report), then --test once")
    return 0


if __name__ == "__main__":
    sys.exit(main())
