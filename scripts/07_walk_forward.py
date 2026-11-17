"""Step 7 - Expanding-window walk-forward validation of the FIXED selected configurations.

Flow:
    data/processed/<stem>_{supervised,features}.parquet + feature schema (read-only)
    + frozen hyper-parameters from artifacts/models/{xgboost/model_registry.json,
      deep_learning_registry.json, gru|lstm/*.meta.json} (read-only)
    -> locked manifest -> per fold: naive, XGBoost Return, GRU (LSTM optional) trained on
       the allowed history, predicted on the fold test
    -> artifacts/walk_forward/experiments/<id>/ (folds, summary, statistics, decision.json),
       artifacts/walk_forward/figures/<id>/, artifacts/walk_forward/reports/<id>_report.md

Production models, registries, scalers and the dashboard selection are never written; their
SHA-256 is checked before and after the run. There is no --retrain-after-test here.

Usage:
    python scripts/07_walk_forward.py --check-only     # data, folds, frozen configs, isolation
    python scripts/07_walk_forward.py --dry-run        # print the full plan, train nothing
    python scripts/07_walk_forward.py --run            # lock manifest + run every fold
    python scripts/07_walk_forward.py --resume         # continue (skips completed units)
    python scripts/07_walk_forward.py --report-only    # rebuild tables/figures/report
"""

from __future__ import annotations

import argparse
import json
import sys

from gold_forecast.config import (
    load_config,
    load_model_config,
    load_walk_forward_config,
)
from gold_forecast.utils.logger import get_logger, log_duration
from gold_forecast.walk_forward.config import WalkForwardSettings
from gold_forecast.walk_forward.runner import ExperimentPlan


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-only", action="store_true", help="Validate inputs, write nothing")
    mode.add_argument("--dry-run", action="store_true", help="Print the plan, train nothing")
    mode.add_argument("--run", action="store_true", help="Start a new experiment")
    mode.add_argument("--resume", action="store_true", help="Continue an existing experiment")
    mode.add_argument(
        "--report-only", action="store_true", help="Rebuild outputs from completed folds"
    )
    parser.add_argument("--config", default=None, help="Walk-forward YAML (walk_forward.yaml)")
    parser.add_argument("--base-config", default=None, help="Base YAML (configs/base.yaml)")
    parser.add_argument("--models-config", default=None, help="Model YAML (configs/models.yaml)")
    parser.add_argument("--experiment-id", default=None, help="Override walk_forward.experiment_id")
    parser.add_argument(
        "--models",
        default=None,
        help="Comma list among naive,xgboost_return,gru,lstm (changes the manifest -> "
        "needs its own experiment id)",
    )
    parser.add_argument(
        "--horizons", default=None, help="Comma list of horizons in hours, e.g. 1,4"
    )
    parser.add_argument(
        "--device", default=None, choices=["auto", "cuda", "cpu"], help="GRU/LSTM device"
    )
    parser.add_argument("--skip-plots", action="store_true", help="Do not write figures")
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args()


def build_settings(args: argparse.Namespace) -> WalkForwardSettings:
    """Settings from the YAML plus CLI overrides (validated again)."""
    settings = WalkForwardSettings.from_config(load_walk_forward_config(args.config))
    changes = {}
    if args.experiment_id:
        changes["experiment_id"] = args.experiment_id
    if args.models:
        changes["models"] = tuple(m.strip() for m in args.models.split(",") if m.strip())
    if args.horizons:
        changes["horizons"] = tuple(int(h) for h in args.horizons.split(","))
    if args.device:
        changes["gru_device"] = args.device
    return settings.with_overrides(**changes) if changes else settings


def print_plan(plan: ExperimentPlan, *, detailed: bool) -> None:
    """Human-readable plan (check-only / dry-run)."""
    s = plan.settings
    m = plan.manifest_content
    print(f"Experiment ID      : {s.experiment_id}")
    print(f"Output directory   : {plan.paths.experiment_dir}")
    print(f"Manifest sha256    : {plan.manifest_sha256}  (would be locked by --run)")
    print(
        f"Dataset version    : {plan.data.dataset_version} "
        f"({len(plan.data.supervised)} samples, {plan.data.first_origin} -> "
        f"{plan.data.last_origin})"
    )
    print(
        f"Window             : {s.window_type}, train from {s.train_start.date()}, "
        f"purge {s.purge_hours} h, internal validation {s.internal_validation_months} months"
    )
    print(f"Models / horizons  : {', '.join(s.models)} / {list(s.horizons)}")
    print(f"Random seed        : {plan.seed} (base.yaml)")
    print(
        f"Primary candidate  : {plan.primary['model_name']} - {plan.primary['reason']} "
        f"{plan.primary.get('validation_mae')}"
    )
    print(
        f"Final holdout      : {m['final_holdout'].get('status')} - "
        f"{m['final_holdout'].get('reason', '')}"
    )
    r = s.decision_rules
    print(
        f"Decision rules     : >= {r.minimum_valid_folds} valid folds, win rate >= "
        f"{r.minimum_fold_win_rate:.0%} (exact), DM one-sided p < {r.maximum_p_value}, "
        "pooled MAE improvement > 0 (all three)"
    )
    st = s.statistical_test
    print(
        f"DM test            : abs loss, HAC {st.hac_kernel} L={st.hac_lags}, segments = folds, "
        f"{st.p_value_distribution}, min {st.min_samples} samples"
    )
    print("\nFold schedule (prediction-origin axis, UTC; end bounds exclusive):")
    avail = {a["fold_id"]: a for a in m["fold_availability"]}
    for f in m["folds"]:
        a = avail[f["fold_id"]]
        hs = ", ".join(
            f"{h}h n={v['test_labelled']}{'' if v['available'] else ' UNAVAILABLE'}"
            for h, v in a["horizons"].items()
        )
        print(
            f"  {f['fold_id']} {f['label']:<14} train {f['train_start'][:10]} -> "
            f"{f['history_end_exclusive'][:16]} | GRU train < {f['gru_train_end_exclusive'][:16]}"
            f" | int.val {f['internal_validation_start'][:10]} | test {f['test_start'][:10]} -> "
            f"{f['test_end_exclusive'][:10]} | {hs}"
        )
        if detailed:
            print(f"        prior use: {'; '.join(f['prior_use'])}")
    print("\nHyper-parameter sources (frozen, read-only):")
    for name, spec in m["models"].items():
        src = spec["source"]
        where = src.get("file", src.get("formula", ""))
        print(f"  {name:<15} {where} [{src.get('entry', '')}]")
        if detailed and spec["params"]:
            print(f"      {json.dumps(spec['params'], default=str)[:300]}")


def main() -> int:
    args = parse_args()
    get_logger("gold_forecast", args.log_level)
    logger = get_logger("walk_forward", args.log_level)
    from gold_forecast.walk_forward.runner import (
        ArtifactIsolationError,
        ExperimentStateError,
        ManifestMismatchError,
        ProtectedArtifactChangedError,
        check_isolation,
        load_statuses,
        prepare_experiment,
        read_locked_manifest,
        run_experiment,
    )

    try:
        settings = build_settings(args)
        plan = prepare_experiment(
            settings, load_config(args.base_config), load_model_config(args.models_config)
        )
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        logger.error("%s", exc)
        return 1
    problems = check_isolation(settings.output_root, settings.protected_paths)
    if problems:
        logger.error("Artifact isolation problem: %s", problems)
        return 1
    if args.check_only:
        print_plan(plan, detailed=False)
        unavailable = [
            (a["fold_id"], h)
            for a in plan.manifest_content["fold_availability"]
            for h, v in a["horizons"].items()
            if not v["available"]
        ]
        print(f"\nUnavailable (fold, horizon): {unavailable or 'none'}")
        print("Output isolation: OK (output root does not overlap protected paths)")
        print("Check OK - nothing written.")
        return 0
    if args.dry_run:
        print_plan(plan, detailed=True)
        print("\nDry run - no model trained, nothing written.")
        return 0
    try:
        if args.report_only:
            from gold_forecast.walk_forward.report import write_experiment_outputs

            stored = read_locked_manifest(plan.paths)  # must exist; never (re)written here
            if stored["content_sha256"] != plan.manifest_sha256:
                raise ManifestMismatchError("Current configuration/data differ from the manifest")
            decision = write_experiment_outputs(
                plan, load_statuses(plan), skip_plots=args.skip_plots
            )
            print(f"Decision: {decision['status']} - {'; '.join(decision['reasons'])}")
            return 0
        with log_duration(logger, "Walk-forward"):
            outcome = run_experiment(
                plan, resume=args.resume, device=settings.gru_device, skip_plots=args.skip_plots
            )
    except (
        ManifestMismatchError,
        ExperimentStateError,
        ArtifactIsolationError,
        ProtectedArtifactChangedError,
    ) as exc:
        logger.error("%s", exc)
        return 2
    print(
        f"\nUnits completed: {outcome.completed_units}, skipped (resume): "
        f"{outcome.skipped_units}, failed: {len(outcome.failed_units)}"
    )
    for f in outcome.failed_units:
        print(f"  FAILED {f['fold_id']} {f['unit']}: {f['error_type']}: {f['error']}")
    print(f"Runtime this run: {outcome.seconds / 60:.1f} min")
    d = outcome.decision or {}
    print(f"Decision: {d.get('status')} - {'; '.join(d.get('reasons', []))}")
    print(f"Report: {plan.paths.report}")
    print("Protected artifacts unchanged (SHA-256 verified).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
