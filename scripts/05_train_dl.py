"""Step 5 - Train LSTM / GRU (PyTorch) per horizon and compare them on validation.

Flow:
    data/processed/splits/{train,validation}.parquet + feature file (window context,
    truncated at the last validation bar) + feature schema (step 02b)
    -> sequence windows (gap policy, train-only scaling) -> LSTM / GRU training with early
       stopping (optional staged tuning, validation MAE in USD)
    -> artifacts/models/{lstm,gru}/<model>_<h>h_best.pt (+ .meta.json),
       artifacts/models/deep_learning_registry.json,
       artifacts/predictions/deep_learning/<model>_<h>h_validation.{parquet,csv},
       artifacts/metrics/deep_learning/ (trials, histories, validation comparison)

The test split is never read here. Selection per horizon = lowest validation MAE among
naive, saved XGBoost predictions, LSTM and GRU on their common samples.

Default run (no flags): LSTM and GRU, every horizon, the default configuration of
configs/deep_learning.yaml (4 trainings, no tuning). --tune runs the staged search
(at most tuning.max_trials trainings per model and horizon).

Usage:
    python scripts/05_train_dl.py                         # 4 default models
    python scripts/05_train_dl.py --model lstm --horizon 1
    python scripts/05_train_dl.py --tune                  # staged search (longer)
    python scripts/05_train_dl.py --sequence-length 72 --epochs 50 --batch-size 32
    python scripts/05_train_dl.py --check-only            # data / windows / device only
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace

from gold_forecast.config import load_config, load_dl_config, load_model_config
from gold_forecast.utils.logger import get_logger, log_duration


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Base YAML config (configs/base.yaml)")
    parser.add_argument(
        "--models-config", default=None, help="Model YAML (configs/models.yaml, evaluation)"
    )
    parser.add_argument(
        "--dl-config", default=None, help="Deep learning YAML (configs/deep_learning.yaml)"
    )
    parser.add_argument(
        "--model",
        default="all",
        choices=["lstm", "gru", "all"],
        help="Network type to train (default: all configured)",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        action="append",
        default=None,
        help="Horizon in hours, repeatable (default: every horizon in base.yaml)",
    )
    parser.add_argument(
        "--sequence-length", type=int, default=None, help="Bars per window (default: yaml)"
    )
    parser.add_argument("--epochs", type=int, default=None, help="Maximum epochs (default: yaml)")
    parser.add_argument("--batch-size", type=int, default=None, help="Batch size (default: yaml)")
    tune = parser.add_mutually_exclusive_group()
    tune.add_argument(
        "--tune", dest="tune", action="store_true", default=None, help="Staged search"
    )
    tune.add_argument("--no-tune", dest="tune", action="store_false", help="Default config only")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate data, windows and device; train nothing, write nothing",
    )
    parser.add_argument(
        "--retrain-after-test",
        action="store_true",
        help="Allow retraining after a recorded deep learning test evaluation (recorded)",
    )
    parser.add_argument("--progress", action="store_true", help="tqdm progress bar per trial")
    return parser.parse_args()


def check_only(settings) -> None:
    """Print data / window / device diagnostics (no training)."""
    from gold_forecast.models.deep_learning.base import build_network, count_parameters
    from gold_forecast.models.deep_learning.pipeline import prepare_training_data
    from gold_forecast.models.deep_learning.trainer import device_info, select_device

    data = prepare_training_data(settings)
    print("\n=== Check only (nothing trained or written; test split not read) ===")
    print(f"device              : {device_info(select_device(settings.device))}")
    print(f"schema              : v{data.schema.schema_version} {data.schema.fingerprint}")
    print(
        f"inputs              : {data.preprocessor.n_inputs} = {len(data.feature_columns)} "
        f"features ({settings.feature_set}) + {len(data.nullable_columns)} missing indicators"
    )
    print(f"context             : {data.context.index.min()} -> {data.context.index.max()}")
    print(f"allowed gaps        : {list(settings.allowed_gap_categories)}")
    for h in settings.base.horizons:
        for length in sorted({settings.sequence_length, *settings.sequence_lengths}):
            for split in ("train", "validation"):
                r = data.samples(split, h, length).report
                print(
                    f"{h}h L={length:<3} {split:<10}: {r['samples']:>6} windows "
                    f"(labelled {r['labelled_rows']}, dropped {r['dropped_by_reason']}), "
                    f"span median {r['window_span_hours']['median']:.0f}h"
                )
    for m in settings.models:
        net = build_network(m, data.preprocessor.n_inputs, settings.arch[m].to_dict())
        print(f"{m:<20}: {settings.arch[m].to_dict()} -> {count_parameters(net)}")


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    level = config["logging"]["level"]
    get_logger("gold_forecast", level)
    logger = get_logger("train_dl", level)
    try:
        import torch  # noqa: F401
    except ImportError:
        logger.error("PyTorch is not installed: pip install -e .[dl] (see README for CUDA)")
        return 1
    from gold_forecast.models.deep_learning.settings import DLSettings
    from gold_forecast.models.inputs import InputValidationError, TestDataAccessError

    try:
        settings = DLSettings.from_configs(
            config, load_model_config(args.models_config), load_dl_config(args.dl_config)
        )
        if args.sequence_length:
            settings = settings.with_overrides(sequence_length=args.sequence_length)
        train = settings.train
        if args.epochs:
            train = replace(train, epochs=args.epochs)
        if args.batch_size:
            train = replace(train, batch_size=args.batch_size)
        settings = settings.with_overrides(train=train)
    except (KeyError, ValueError, FileNotFoundError) as exc:
        logger.error("Invalid configuration: %s", exc)
        return 1
    models = None if args.model == "all" else (args.model,)
    horizons = tuple(sorted(set(args.horizon))) if args.horizon else None

    from gold_forecast.models.deep_learning.pipeline import run_dl_training

    try:
        if args.check_only:
            check_only(settings)
            return 0
        with log_duration(logger, "Deep learning training"):
            result = run_dl_training(
                settings,
                models=models,
                horizons=horizons,
                tune=args.tune,
                allow_retrain_after_test=args.retrain_after_test,
                show_progress=args.progress,
            )
    except TestDataAccessError as exc:
        logger.error("%s", exc)
        return 2
    except (InputValidationError, FileNotFoundError, ValueError, RuntimeError) as exc:
        logger.error("%s", exc)
        return 1

    from gold_forecast.evaluation.compare import comparison_markdown

    cols = [
        "model_name",
        "trial_id",
        "stage",
        "sequence_length",
        "hidden_size",
        "num_layers",
        "dropout",
        "learning_rate",
        "batch_size",
        "epochs_run",
        "best_epoch",
        "train_seconds",
        "validation_mae",
        "validation_improvement_pct",
        "train_mae",
    ]
    print("\n=== Trials (validation MAE in USD, own samples) ===")
    print(result.trials[cols].round(4).to_string(index=False))
    if result.validation_comparison is not None:
        print("\n=== Validation, common samples (model selection) ===")
        print(comparison_markdown(result.validation_comparison))
        for h, sel in sorted(result.registry["selection"].items()):
            print(f"  {h}: selected {sel['best_model']} (test not used)")
    for note in result.notes:
        print(f"  - {note}")
    print("\nNext: python scripts/06_evaluate_dl.py  (validation report), then --test once")
    return 0


if __name__ == "__main__":
    sys.exit(main())
