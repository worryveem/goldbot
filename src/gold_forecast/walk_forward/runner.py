"""Walk-forward runner: pre-registration (locked manifest), per-fold training, resume, isolation.

Flow of ``run_experiment``:

1. **Integrity snapshot**: SHA-256 of every protected file (production models, registries,
   test records, dashboard config, raw / interim / processed data) is recorded.
2. **Manifest lock**: the pre-registered content (protocol, fold schedule, data version,
   frozen hyper-parameters, primary candidate, statistical test, decision rules, prior use
   of each period) is hashed. First run: written once (``manifest.json``). Later runs: the
   freshly built content must have the same hash, otherwise the run is refused - a changed
   method needs a new ``experiment_id``.
3. **Folds**: for each fold and each (model, horizon) *unit*: build the fold frames, fit on
   the allowed history, predict the fold test, save predictions + model under
   ``experiments/<id>/folds/<fold_id>/``. A unit already completed under the same manifest
   hash (prediction file present, hash verified) is skipped on ``resume``; a failed unit
   is recorded with its error and retried on the next resume - never counted as a win and
   never silently dropped.
4. **Summary / statistics / decision / figures / report** (``report.py``).
5. **Integrity check**: the protected files must be byte-identical, otherwise the run
   fails loudly.

Nothing is written outside ``output.root`` (``ExperimentPaths.guard``); no registry, no
dashboard setting and no production checkpoint is ever touched, and ``--retrain-after-test``
does not exist here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import platform
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.analysis.eda import to_jsonable, write_json
from gold_forecast.config import PROJECT_ROOT
from gold_forecast.models.registry import (
    read_json,
    read_predictions,
    utc_now_iso,
    write_predictions,
)
from gold_forecast.walk_forward.config import WalkForwardSettings
from gold_forecast.walk_forward.data_preparation import (
    FoldFrames,
    WalkForwardData,
    build_fold_frames,
    file_sha256,
    fold_availability,
)
from gold_forecast.walk_forward.fold_generator import FoldSpec
from gold_forecast.walk_forward.model_factory import (
    FrozenModelSpec,
    ModelRun,
    RecurrentContextCache,
    fit_predict_recurrent,
    fit_predict_xgboost,
    predict_naive,
    regime_thresholds,
)

logger = logging.getLogger(__name__)

MANIFEST_VERSION = 1
UNIT_ORDER = ("naive", "xgboost_return", "gru", "lstm")


class ArtifactIsolationError(RuntimeError):
    """Raised when a write would leave the walk-forward output root."""


class ManifestMismatchError(RuntimeError):
    """Raised when the locked manifest differs from the current configuration / data."""


class ProtectedArtifactChangedError(RuntimeError):
    """Raised when a protected production file changed during a run."""


class ExperimentStateError(RuntimeError):
    """Raised for --run on an existing experiment or --resume without one."""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExperimentPaths:
    """Every location of one experiment, all inside ``root``."""

    root: Path
    experiment_id: str

    @property
    def experiment_dir(self) -> Path:
        """``<root>/experiments/<id>``."""
        return self.root / "experiments" / self.experiment_id

    @property
    def manifest(self) -> Path:
        """Locked pre-registration."""
        return self.experiment_dir / "manifest.json"

    @property
    def manifest_checksum(self) -> Path:
        """``manifest.sha256`` (content hash, for humans and tools)."""
        return self.experiment_dir / "manifest.sha256"

    @property
    def state(self) -> Path:
        """Progress / runtime record."""
        return self.experiment_dir / "state.json"

    @property
    def decision(self) -> Path:
        """Decision gate result."""
        return self.experiment_dir / "decision.json"

    @property
    def integrity_dir(self) -> Path:
        """Protected-file snapshots."""
        return self.experiment_dir / "integrity"

    @property
    def summary_dir(self) -> Path:
        """Tables over every fold."""
        return self.experiment_dir / "summary"

    @property
    def statistics_dir(self) -> Path:
        """Diebold-Mariano results."""
        return self.experiment_dir / "statistics"

    @property
    def figures_dir(self) -> Path:
        """``<root>/figures/<id>``."""
        return self.root / "figures" / self.experiment_id

    @property
    def report(self) -> Path:
        """``<root>/reports/<id>_report.md``."""
        return self.root / "reports" / f"{self.experiment_id}_report.md"

    def fold_dir(self, fold_id: str) -> Path:
        """``experiments/<id>/folds/<fold_id>``."""
        return self.experiment_dir / "folds" / fold_id

    def fold_status(self, fold_id: str) -> Path:
        """Per-fold unit status."""
        return self.fold_dir(fold_id) / "status.json"

    def predictions(self, fold_id: str, name: str) -> Path:
        """Out-of-sample predictions of one unit."""
        return self.fold_dir(fold_id) / "predictions" / f"{name}.parquet"

    def guard(self, path: Path) -> Path:
        """Return ``path`` if it lies inside ``root``; raise ``ArtifactIsolationError``."""
        resolved = Path(path).resolve()
        root = self.root.resolve()
        if resolved != root and root not in resolved.parents:
            raise ArtifactIsolationError(f"Refusing to write outside {root}: {resolved}")
        return resolved


def check_isolation(root: Path, protected: tuple[Path, ...]) -> list[str]:
    """The output root must not overlap any protected path (either direction)."""
    problems = []
    r = Path(root).resolve()
    for p in protected:
        q = Path(p).resolve()
        if r == q or q in r.parents or r in q.parents:
            problems.append(f"output root {r} overlaps protected path {q}")
    return problems


# ---------------------------------------------------------------------------
# Integrity snapshots
# ---------------------------------------------------------------------------


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def snapshot_protected(paths: tuple[Path, ...] | list[Path]) -> dict[str, str]:
    """``{path: sha256}`` of every file under the protected paths (missing = ``"absent"``)."""
    out: dict[str, str] = {}
    for p in paths:
        p = Path(p)
        if p.is_file():
            out[_rel(p)] = file_sha256(p)
        elif p.is_dir():
            for f in sorted(x for x in p.rglob("*") if x.is_file()):
                out[_rel(f)] = file_sha256(f)
        else:
            out[_rel(p)] = "absent"
    return out


def compare_snapshots(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Human-readable differences (empty = identical)."""
    changes = []
    for key in sorted(set(before) | set(after)):
        a, b = before.get(key), after.get(key)
        if a != b:
            kind = "added" if a is None else "removed" if b is None else "modified"
            changes.append(f"{kind}: {key}")
    return changes


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def canonical_sha256(content: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON form (sorted keys, timestamps ISO)."""
    text = json.dumps(to_jsonable(content), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def prior_use_of_period(fold: FoldSpec, periods: dict[str, Any] | None) -> list[str]:
    """How the fold test window was used before Prompt #8 (from the existing registries)."""
    if not periods:
        return ["unknown"]
    uses = []
    train_last = periods.get("train_last_time")
    val_first, val_last = periods.get("validation_first_time"), periods.get("validation_last_time")
    if train_last is not None and fold.test_start <= train_last:
        uses.append("prompt5_train_split (XGBoost tuning CV / training data)")
    if (
        val_first is not None
        and val_last is not None
        and fold.test_start <= val_last
        and fold.test_end > val_first
    ):
        uses.append("prompt5_6_validation (used to select the frozen configurations)")
    if val_last is not None and fold.test_end > val_last:
        uses.append("prompt5_6_test (already evaluated and reported)")
    return uses or ["not used before"]


def holdout_status(
    settings: WalkForwardSettings, periods: dict[str, Any] | None, test_records: list[str]
) -> dict[str, Any]:
    """Is the configured final holdout really untouched? (never assumed)."""
    start = settings.holdout_start
    info: dict[str, Any] = {"configured_start": start, "configured_status": settings.holdout_status}
    if start is None:
        return {**info, "untouched": False, "status": "none_configured"}
    val_last = (periods or {}).get("validation_last_time")
    if settings.holdout_status != "auto":
        return {**info, "untouched": settings.holdout_status == "untouched", "status": "manual"}
    if val_last is not None and start > val_last and test_records:
        return {
            **info,
            "untouched": False,
            "status": "already_used",
            "reason": (
                "the Prompt #4 test split starts after the last validation bar "
                f"({val_last}) and was evaluated in Prompt #5/#6 ({', '.join(test_records)}); "
                "the period from holdout start onwards is therefore NOT an untouched holdout"
            ),
        }
    return {**info, "untouched": True, "status": "untouched"}


def build_manifest_content(
    settings: WalkForwardSettings,
    seed: int,
    data: WalkForwardData,
    folds: list[FoldSpec],
    specs: dict[tuple[str, int], FrozenModelSpec],
    primary: dict[str, Any],
    holdout: dict[str, Any],
    periods: dict[str, Any] | None,
    regime: dict[str, Any],
) -> dict[str, Any]:
    """Deterministic pre-registration content (no wall-clock time inside)."""
    availability = fold_availability(data, folds, settings.min_test_samples_per_horizon)
    return {
        "manifest_version": MANIFEST_VERSION,
        "experiment_id": settings.experiment_id,
        "description": (
            "Expanding-window walk-forward of FIXED pre-selected configurations "
            "(no tuning), Prompt #8 initial round"
        ),
        "protocol": settings.protocol_dict(),
        "random_seed": seed,
        "dataset": {
            "version": data.dataset_version,
            "schema_fingerprint": data.schema_fingerprint,
            "sources": data.sources,
            "n_samples": len(data.supervised),
            "first_origin": data.first_origin,
            "last_origin": data.last_origin,
        },
        "folds": [{**f.to_dict(), "prior_use": prior_use_of_period(f, periods)} for f in folds],
        "fold_availability": availability,
        "models": {s.name: s.to_dict() for s in specs.values()},
        "primary_candidate": primary,
        "secondary_comparisons": sorted(
            s.name for s in specs.values() if s.key != "naive" and s.name != primary["model_name"]
        ),
        "final_holdout": holdout,
        "prior_periods": periods,
        "volatility_regimes": regime,
        "comparison_sample": "each model vs naive on the model's own fold-test samples "
        "(inner join on prediction_origin); common-sample table across models is secondary",
        "known_limitations_at_registration": [
            "frozen hyper-parameters were selected with data that overlaps early walk-forward "
            "folds (XGBoost tuning CV inside the Prompt #4 train split, selection on the "
            "2024-10..2025-10 validation split): early folds are not free of selection bias",
            "folds after 2025-10-27 lie in the Prompt #4 test split that was already evaluated",
        ],
    }


def lock_manifest(paths: ExperimentPaths, content: dict[str, Any]) -> dict[str, Any]:
    """Write the manifest once; afterwards verify that ``content`` has the locked hash."""
    sha = canonical_sha256(content)
    if paths.manifest.is_file():
        stored = read_json(paths.manifest) or {}
        if stored.get("content_sha256") != sha:
            locked = stored.get("content") or {}
            diff = sorted(
                k
                for k in set(locked) | set(content)
                if canonical_sha256({"v": locked.get(k)})
                != canonical_sha256({"v": to_jsonable(content.get(k))})
            )
            raise ManifestMismatchError(
                f"The locked manifest of {paths.experiment_id} differs from the current "
                f"configuration/data in {diff}. Results must not be computed under a changed "
                "method: use a NEW --experiment-id (reported as an additional study)."
            )
        return stored
    record = {
        "locked_at_utc": utc_now_iso(),
        "content_sha256": sha,
        "content": to_jsonable(content),
    }
    write_json(record, paths.guard(paths.manifest))
    paths.guard(paths.manifest_checksum).write_text(f"{sha}  manifest.json:content\n", "utf-8")
    logger.info("Manifest locked: %s (sha256 %s)", paths.manifest, sha[:16])
    return record


def read_locked_manifest(paths: ExperimentPaths) -> dict[str, Any]:
    """The locked manifest; verifies its own content hash."""
    stored = read_json(paths.manifest)
    if stored is None:
        raise ExperimentStateError(f"No manifest for {paths.experiment_id}")
    if canonical_sha256(stored["content"]) != stored["content_sha256"]:
        raise ManifestMismatchError(f"{paths.manifest} was edited after locking (hash mismatch)")
    return stored


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


@dataclass
class ExperimentPlan:
    """Everything needed to run (or dry-run) one experiment."""

    settings: WalkForwardSettings
    seed: int
    data: WalkForwardData
    folds: list[FoldSpec]
    specs: dict[tuple[str, int], FrozenModelSpec]
    primary: dict[str, Any]
    holdout: dict[str, Any]
    paths: ExperimentPaths
    gap_rules: Any
    regime: dict[str, Any]
    periods: dict[str, Any] | None = None
    manifest_content: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.manifest_content:
            self.manifest_content = build_manifest_content(
                self.settings,
                self.seed,
                self.data,
                self.folds,
                self.specs,
                self.primary,
                self.holdout,
                self.periods,
                self.regime,
            )

    @property
    def manifest_sha256(self) -> str:
        """Hash of the content this plan would lock."""
        return canonical_sha256(self.manifest_content)

    def available(self, fold_id: str, horizon: int) -> bool:
        """Data availability of (fold, horizon) as registered."""
        for entry in self.manifest_content["fold_availability"]:
            if entry["fold_id"] == fold_id:
                return bool(entry["horizons"][str(horizon)]["available"])
        return False

    def units(self, fold: FoldSpec) -> list[FrozenModelSpec]:
        """Units of one fold in a fixed order (naive first)."""
        order = {k: i for i, k in enumerate(UNIT_ORDER)}
        specs = [s for s in self.specs.values() if self.available(fold.fold_id, s.horizon)]
        return sorted(specs, key=lambda s: (order[s.key], s.horizon))


def prepare_experiment(
    settings: WalkForwardSettings, base_cfg: dict[str, Any], model_cfg: dict[str, Any]
) -> ExperimentPlan:
    """Load data and frozen configurations from disk (read-only) and build the plan."""
    from gold_forecast.models.inputs import ModelSettings
    from gold_forecast.walk_forward.data_preparation import load_walk_forward_data
    from gold_forecast.walk_forward.fold_generator import generate_folds
    from gold_forecast.walk_forward.model_factory import (
        resolve_frozen_specs,
        select_primary_candidate,
    )

    ms = ModelSettings.from_configs(base_cfg, model_cfg)
    missing = set(settings.horizons) - set(ms.horizons)
    if missing:
        raise ValueError(f"Horizons {sorted(missing)} are not in base.yaml target.horizons_hours")
    data = load_walk_forward_data(ms, settings.horizons)
    folds = generate_folds(settings)
    specs = resolve_frozen_specs(settings, ms.models_dir)
    primary = select_primary_candidate(settings, ms.models_dir)
    periods = prior_periods(ms.models_dir)
    records = [
        _rel(p)
        for p in (
            ms.metrics_dir / "xgboost" / "test_evaluation_record.json",
            ms.metrics_dir / "deep_learning" / "test_evaluation_record.json",
        )
        if p.is_file()
    ]
    return ExperimentPlan(
        settings=settings,
        seed=ms.random_seed,
        data=data,
        folds=folds,
        specs=specs,
        primary=primary,
        holdout=holdout_status(settings, periods, records),
        paths=ExperimentPaths(settings.output_root, settings.experiment_id),
        gap_rules=ms.gap_rules,
        regime={
            "feature": ms.volatility_feature,
            "quantiles": list(ms.volatility_quantiles),
            "fitted_on": "fold history rows only",
        },
        periods=periods,
    )


def prior_periods(models_dir: Path) -> dict[str, Any] | None:
    """Prompt #4 split boundaries as recorded by the XGBoost registry (read-only)."""
    reg = read_json(models_dir / "xgboost" / "model_registry.json")
    ds = (reg or {}).get("dataset") or {}
    if not ds.get("train") or not ds.get("validation"):
        return None

    def ts(value: str) -> pd.Timestamp:
        return pd.Timestamp(value).tz_convert("UTC")

    # Timestamps in the registry are candle open times; +1h -> prediction origin axis.
    one = pd.Timedelta(hours=1)
    return {
        "axis": "prediction_origin",
        "train_last_time": ts(ds["train"]["last_time"]) + one,
        "validation_first_time": ts(ds["validation"]["first_time"]) + one,
        "validation_last_time": ts(ds["validation"]["last_time"]) + one,
    }


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


@dataclass
class RunOutcome:
    """What a run produced."""

    completed_units: int
    skipped_units: int
    failed_units: list[dict[str, Any]]
    seconds: float
    decision: dict[str, Any] | None = None
    integrity_changes: list[str] = field(default_factory=list)


def _unit_done(paths: ExperimentPaths, status: dict[str, Any], name: str, sha: str) -> bool:
    unit = (status.get("units") or {}).get(name) or {}
    if status.get("manifest_sha256") != sha or unit.get("status") != "completed":
        return False
    pred = paths.predictions(status["fold_id"], name)
    return pred.is_file() and file_sha256(pred) == unit.get("predictions_sha256")


def _run_unit(
    spec: FrozenModelSpec,
    frames: FoldFrames,
    plan: ExperimentPlan,
    contexts: RecurrentContextCache,
    device: str,
) -> ModelRun:
    if spec.key == "naive":
        return predict_naive(frames, spec.horizon)
    if spec.key == "xgboost_return":
        return fit_predict_xgboost(spec, frames, plan.data, plan.seed)
    return fit_predict_recurrent(spec, frames, plan.data, contexts, plan.seed, device)


def run_fold(
    plan: ExperimentPlan,
    fold: FoldSpec,
    contexts: RecurrentContextCache,
    *,
    device: str,
    resume: bool,
) -> dict[str, Any]:
    """Run every pending unit of one fold; returns the updated fold status."""
    paths = plan.paths
    sha = plan.manifest_sha256
    status = read_json(paths.fold_status(fold.fold_id)) or {}
    if status and status.get("manifest_sha256") != sha:
        raise ManifestMismatchError(f"{fold.fold_id} was produced under another manifest")
    status.update({"fold_id": fold.fold_id, "manifest_sha256": sha})
    status.setdefault("units", {})
    frames = build_fold_frames(plan.data.supervised, fold, plan.settings.horizons)
    status["frames_report"] = frames.report
    status["regime_thresholds"] = regime_thresholds(
        frames, plan.regime["feature"], tuple(plan.regime["quantiles"])
    )
    fold_dir = paths.guard(paths.fold_dir(fold.fold_id))
    for spec in plan.units(fold):
        if _unit_done(paths, status, spec.name, sha):
            if not resume:
                raise ExperimentStateError(
                    f"{fold.fold_id} {spec.name} already completed; use --resume"
                )
            logger.info("%s %s: completed earlier, skipped (resume)", fold.fold_id, spec.name)
            status["units"][spec.name]["skipped_in_last_run"] = True
            continue
        logger.info("%s [%s] %s: training / predicting", fold.fold_id, fold.label, spec.name)
        started = time.perf_counter()
        try:
            run = _run_unit(spec, frames, plan, contexts, device)
            pred_path = paths.guard(paths.predictions(fold.fold_id, spec.name))
            write_predictions(run.predictions.assign(fold_id=fold.fold_id), pred_path)
            saved = run.save(paths.guard(fold_dir / "models"), paths.guard(fold_dir / "scalers"))
            if run.history is not None:
                hist_path = paths.guard(fold_dir / "histories" / f"{spec.name}.csv")
                hist_path.parent.mkdir(parents=True, exist_ok=True)
                run.history.to_csv(hist_path, index=False)
            status["units"][spec.name] = {
                "status": "completed",
                "model_key": spec.key,
                "horizon": spec.horizon,
                "predictions": _rel(pred_path),
                "predictions_sha256": file_sha256(pred_path),
                "artifacts": [_rel(paths.guard(p)) for p in saved],
                "info": run.info,
                "seconds": round(time.perf_counter() - started, 3),
                "finished_at_utc": utc_now_iso(),
            }
            logger.info(
                "%s %s: done in %.1fs (%d test samples)",
                fold.fold_id,
                spec.name,
                time.perf_counter() - started,
                len(run.predictions),
            )
        except (ArtifactIsolationError, ManifestMismatchError):
            raise
        except Exception as exc:  # recorded and retried on resume, never hidden
            kind = type(exc).__name__
            oom = "OutOfMemory" in kind or "out of memory" in str(exc).lower()
            logger.error("%s %s failed: %s: %s", fold.fold_id, spec.name, kind, exc)
            status["units"][spec.name] = {
                "status": "failed",
                "model_key": spec.key,
                "horizon": spec.horizon,
                "error_type": "cuda_out_of_memory" if oom else kind,
                "error": str(exc)[:2000],
                "traceback": traceback.format_exc()[-4000:],
                "seconds": round(time.perf_counter() - started, 3),
                "finished_at_utc": utc_now_iso(),
            }
        finally:
            write_json(status, paths.guard(paths.fold_status(fold.fold_id)))
    plan.data.assert_unchanged()
    return status


def environment_info(device: str) -> dict[str, Any]:
    """Python / library versions and the compute device (runtime record, not locked)."""
    import numpy
    import xgboost

    info: dict[str, Any] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "numpy": numpy.__version__,
        "pandas": pd.__version__,
        "xgboost": xgboost.__version__,
        "gru_device_preference": device,
    }
    try:
        import torch

        info["torch"] = torch.__version__
        info["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            info["gpu_name"] = torch.cuda.get_device_name(0)
    except ImportError:
        info["torch"] = None
    return info


def run_experiment(
    plan: ExperimentPlan,
    *,
    resume: bool,
    device: str = "auto",
    skip_plots: bool = False,
    protected_paths: tuple[Path, ...] | None = None,
) -> RunOutcome:
    """Lock, run every fold (resumable), summarise, decide, report, verify integrity."""
    from gold_forecast.walk_forward.report import write_experiment_outputs

    paths = plan.paths
    protected = tuple(plan.settings.protected_paths if protected_paths is None else protected_paths)
    problems = check_isolation(paths.root, protected)
    if problems:
        raise ArtifactIsolationError("; ".join(problems))
    exists = paths.manifest.is_file()
    if exists and not resume:
        raise ExperimentStateError(
            f"Experiment {paths.experiment_id} already exists; use --resume to continue it "
            "or choose a new --experiment-id"
        )
    if resume and not exists:
        raise ExperimentStateError(f"Nothing to resume: {paths.manifest} does not exist")
    before = snapshot_protected(protected)
    lock_manifest(paths, plan.manifest_content)
    paths.guard(paths.integrity_dir).mkdir(parents=True, exist_ok=True)
    stamp = utc_now_iso().replace(":", "")
    write_json(before, paths.guard(paths.integrity_dir / f"protected_before_{stamp}.json"))
    state = read_json(paths.state) or {"runs": []}
    run_record: dict[str, Any] = {
        "started_at_utc": utc_now_iso(),
        "mode": "resume" if resume else "run",
        "environment": environment_info(device),
        "status": "running",
    }
    state["runs"].append(run_record)
    state["status"] = "running"
    write_json(state, paths.guard(paths.state))
    contexts = RecurrentContextCache(plan.data, plan.gap_rules)
    started = time.perf_counter()
    statuses: dict[str, dict[str, Any]] = {}
    try:
        for i, fold in enumerate(plan.folds, start=1):
            logger.info("=== Fold %d/%d: %s (%s) ===", i, len(plan.folds), fold.fold_id, fold.label)
            t0 = time.perf_counter()
            statuses[fold.fold_id] = run_fold(plan, fold, contexts, device=device, resume=resume)
            run_record.setdefault("fold_seconds", {})[fold.fold_id] = round(
                time.perf_counter() - t0, 2
            )
            write_json(state, paths.guard(paths.state))
    except BaseException as exc:
        run_record["status"] = "interrupted"
        run_record["error"] = f"{type(exc).__name__}: {exc}"
        run_record["seconds"] = round(time.perf_counter() - started, 2)
        state["status"] = "interrupted"
        write_json(state, paths.guard(paths.state))
        raise
    seconds = time.perf_counter() - started
    units = [u for s in statuses.values() for u in s["units"].values()]
    failed = [
        {"fold_id": fid, "unit": name, **{k: u.get(k) for k in ("error_type", "error")}}
        for fid, s in statuses.items()
        for name, u in s["units"].items()
        if u["status"] == "failed"
    ]
    skipped = sum(bool(u.get("skipped_in_last_run")) for u in units)
    decision = write_experiment_outputs(plan, statuses, skip_plots=skip_plots)
    after = snapshot_protected(protected)
    write_json(after, paths.guard(paths.integrity_dir / f"protected_after_{stamp}.json"))
    changes = compare_snapshots(before, after)
    run_record.update(
        status="completed" if not failed else "completed_with_failures",
        seconds=round(seconds, 2),
        finished_at_utc=utc_now_iso(),
        protected_files_checked=len(before),
        protected_files_changed=changes,
    )
    state["status"] = run_record["status"]
    write_json(state, paths.guard(paths.state))
    if changes:
        raise ProtectedArtifactChangedError(
            f"Protected files changed during the run: {changes[:10]}"
        )
    return RunOutcome(
        completed_units=sum(u["status"] == "completed" for u in units) - skipped,
        skipped_units=skipped,
        failed_units=failed,
        seconds=seconds,
        decision=decision,
        integrity_changes=changes,
    )


def load_statuses(plan: ExperimentPlan) -> dict[str, dict[str, Any]]:
    """Fold statuses of an existing experiment (for --report-only)."""
    out = {}
    for fold in plan.folds:
        status = read_json(plan.paths.fold_status(fold.fold_id))
        if status is not None:
            if status.get("manifest_sha256") != plan.manifest_sha256:
                raise ManifestMismatchError(f"{fold.fold_id} belongs to another manifest")
            out[fold.fold_id] = status
    return out


def load_unit_predictions(plan: ExperimentPlan, fold_id: str, name: str) -> pd.DataFrame:
    """Saved predictions of a completed unit (hash verified)."""
    status = read_json(plan.paths.fold_status(fold_id)) or {}
    unit = (status.get("units") or {}).get(name) or {}
    path = plan.paths.predictions(fold_id, name)
    if unit.get("status") != "completed" or file_sha256(path) != unit.get("predictions_sha256"):
        raise ExperimentStateError(f"{fold_id} {name}: no verified predictions")
    return read_predictions(path)
