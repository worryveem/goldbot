"""Step 6 - Evaluate LSTM / GRU: validation report, one-time final test, latest forecast.

Flow:
    artifacts/models/{lstm,gru}/*.pt + deep_learning_registry.json + split files
    -> reload checkpoints (no training) -> predictions in USD -> comparison with the naive
       baseline and the saved XGBoost predictions on COMMON samples -> metrics, error by
       volatility regime, 12 charts
    -> artifacts/metrics/deep_learning/<split>_*.{csv,md,json}
       artifacts/figures/deep_learning/<split>/*.png
       artifacts/predictions/deep_learning/*_test.{parquet,csv} (test only)

Test protection: --test needs a recorded selection for every horizon; it writes
artifacts/metrics/deep_learning/test_evaluation_record.json, after which
scripts/05_train_dl.py refuses to retrain without --retrain-after-test. Nothing is tuned
or selected here. Note: the test split already served to report XGBoost (step 04).

Usage:
    python scripts/06_evaluate_dl.py               # validation report + charts
    python scripts/06_evaluate_dl.py --test        # FINAL test evaluation (run once)
    python scripts/06_evaluate_dl.py --latest      # forecast from the latest window (JSON)
    python scripts/06_evaluate_dl.py --skip-plots
"""

from __future__ import annotations

import argparse
import json
import sys

from gold_forecast.config import load_config, load_dl_config, load_model_config
from gold_forecast.utils.logger import get_logger, log_duration


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Base YAML config (configs/base.yaml)")
    parser.add_argument("--models-config", default=None, help="configs/models.yaml")
    parser.add_argument("--dl-config", default=None, help="configs/deep_learning.yaml")
    parser.add_argument(
        "--test", action="store_true", help="Final evaluation on the test split (run once)"
    )
    parser.add_argument(
        "--latest", action="store_true", help="Forecast from the latest inference-ready window"
    )
    parser.add_argument("--skip-plots", action="store_true", help="Do not render figures")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    level = config["logging"]["level"]
    get_logger("gold_forecast", level)
    logger = get_logger("evaluate_dl", level)
    try:
        import torch  # noqa: F401
    except ImportError:
        logger.error("PyTorch is not installed: pip install -e .[dl]")
        return 1
    from gold_forecast.evaluation.compare import comparison_markdown
    from gold_forecast.models.deep_learning.checkpoints import CheckpointError
    from gold_forecast.models.deep_learning.inference import predict_latest_dl, save_dl_forecast
    from gold_forecast.models.deep_learning.pipeline import (
        DLSelectionNotCompletedError,
        evaluate_dl,
    )
    from gold_forecast.models.deep_learning.settings import DLSettings
    from gold_forecast.models.inputs import InputValidationError

    try:
        settings = DLSettings.from_configs(
            config, load_model_config(args.models_config), load_dl_config(args.dl_config)
        )
        if args.latest:
            forecast = predict_latest_dl(settings)
            path = save_dl_forecast(forecast, settings)
            print(json.dumps(forecast, indent=2, ensure_ascii=False))
            print(f"\nSaved: {path}")
            return 0
        split = "test" if args.test else "validation"
        with log_duration(logger, f"Deep learning evaluation ({split})"):
            result = evaluate_dl(settings, split, make_figures=not args.skip_plots)
    except DLSelectionNotCompletedError as exc:
        logger.error("%s", exc)
        return 2
    except (InputValidationError, CheckpointError, FileNotFoundError, KeyError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    title = "FINAL TEST (after validation-based selection)" if args.test else "Validation"
    print(f"\n=== {title}: common samples ===")
    print(comparison_markdown(result.comparison))
    for h, rep in sorted(result.common_report.items()):
        print(
            f"  {h}h: {rep['n_common']} common samples; dropped from own: {rep['dropped_from_own']}"
        )
    print("\nLSTM / GRU on their own samples:")
    print(result.own_metrics.round(4).to_string(index=False))
    print("\nError by volatility regime (MAE, USD):")
    print(
        result.regime_table.pivot_table(
            index=["horizon", "model_name"], columns="regime", values="mae"
        )
        .round(3)
        .to_string()
    )
    for note in result.notes:
        print(f"  - {note}")
    print(f"\nMetrics : {settings.paths.metrics}")
    if not args.skip_plots:
        print(f"Figures : {settings.paths.figures / result.split}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
