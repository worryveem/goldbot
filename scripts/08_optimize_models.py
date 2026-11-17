"""Step 8 - Conditional optimization: runs ONLY after a valid PASS of the walk-forward.

The gate reads artifacts/walk_forward/experiments/<id>/decision.json and the locked
manifest. FAIL, INCONCLUSIVE, a missing / foreign decision, an edited manifest or an
incomplete experiment -> refused with the reason (exit code 2). There is no override and no
--retrain-after-test; nothing outside artifacts/walk_forward/ is ever written, the
production registry and the dashboard model are never changed.

Usage:
    python scripts/08_optimize_models.py                 # experiment of walk_forward.yaml
    python scripts/08_optimize_models.py --experiment-id wf_v1
"""

from __future__ import annotations

import argparse
import sys

from gold_forecast.config import load_walk_forward_config
from gold_forecast.utils.logger import get_logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Walk-forward YAML (walk_forward.yaml)")
    parser.add_argument("--experiment-id", default=None, help="Walk-forward experiment to gate on")
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    get_logger("gold_forecast", args.log_level)
    logger = get_logger("optimize", args.log_level)
    from gold_forecast.walk_forward.config import WalkForwardSettings
    from gold_forecast.walk_forward.optimizer import (
        OptimizationGateError,
        build_optimization_plan,
        check_optimization_gate,
        run_optimization,
    )
    from gold_forecast.walk_forward.runner import ExperimentPaths

    settings = WalkForwardSettings.from_config(load_walk_forward_config(args.config))
    if args.experiment_id:
        settings = settings.with_overrides(experiment_id=args.experiment_id)
    paths = ExperimentPaths(settings.output_root, settings.experiment_id)
    try:
        decision = check_optimization_gate(paths)
    except OptimizationGateError as exc:
        logger.error("%s", exc)
        print(f"\nOPTIMIZATION REFUSED for {settings.experiment_id}:\n  {exc}")
        return 2
    plan = build_optimization_plan(settings, decision)
    print(f"Gate open (PASS). Plan: {plan}")
    try:
        run_optimization(plan)
    except NotImplementedError as exc:
        logger.error("%s", exc)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
