"""Walk-forward settings (``configs/walk_forward.yaml``), validated and frozen.

``WalkForwardSettings.from_config`` refuses every setting that would break the protocol of
Prompt #8 instead of silently accepting it:

- ``type`` must be ``expanding``; ``hyperparameters.allow_tuning_during_wf`` must be false;
- ``output.overwrite_existing_models`` and ``output.update_dashboard_registry`` must be
  false (walk-forward never writes outside ``artifacts/walk_forward``);
- ``purge_hours >= max(horizons)`` and ``hac_lags >= max(horizons) - 1``;
- the primary horizon must be evaluated and LSTM can never be the primary candidate.

The seed is not read here: it comes from ``base.yaml`` (``project.random_seed``).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.config import resolve_path

MODEL_KEYS: tuple[str, ...] = ("naive", "xgboost_return", "gru", "lstm")
TRAINED_MODEL_KEYS: tuple[str, ...] = ("xgboost_return", "gru", "lstm")
PRIMARY_CANDIDATE_KEYS: tuple[str, ...] = ("xgboost_return", "gru")


class WalkForwardConfigError(ValueError):
    """Raised when ``walk_forward.yaml`` violates the pre-registered protocol."""


def to_utc(value: Any) -> pd.Timestamp:
    """ISO string / timestamp -> tz-aware UTC ``Timestamp`` (naive values are UTC)."""
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


@dataclass(frozen=True)
class StatisticalTestSettings:
    """Diebold-Mariano specification (locked in the manifest)."""

    name: str = "diebold_mariano"
    loss: str = "absolute_error"
    alternative: str = "model_better_than_naive"
    alpha: float = 0.05
    variance_estimator: str = "hac"
    hac_kernel: str = "bartlett"
    hac_lag_rule: str = "fixed"
    hac_lags: int = 24
    handle_fold_boundaries: bool = True
    min_samples: int = 100
    p_value_distribution: str = "student_t"
    multiple_comparison: str = "single_primary_test_holm_for_secondary"

    def __post_init__(self) -> None:
        checks = {
            "name": (self.name, "diebold_mariano"),
            "loss": (self.loss, "absolute_error"),
            "alternative": (self.alternative, "model_better_than_naive"),
            "variance_estimator": (self.variance_estimator, "hac"),
            "hac_kernel": (self.hac_kernel, "bartlett"),
            "hac_lag_rule": (self.hac_lag_rule, "fixed"),
        }
        for key, (value, expected) in checks.items():
            if value != expected:
                raise WalkForwardConfigError(
                    f"statistical_test.{key}={value!r}: only {expected!r} is implemented"
                )
        if self.p_value_distribution not in ("student_t", "normal"):
            raise WalkForwardConfigError("p_value_distribution must be student_t or normal")
        if not 0 < self.alpha < 1:
            raise WalkForwardConfigError("statistical_test.alpha must be in (0, 1)")
        if self.hac_lags < 0 or self.min_samples < 2:
            raise WalkForwardConfigError("hac_lags >= 0 and min_samples >= 2 required")
        if not self.handle_fold_boundaries:
            raise WalkForwardConfigError(
                "handle_fold_boundaries must be true (no covariance across fold gaps)"
            )


@dataclass(frozen=True)
class DecisionRuleSettings:
    """Pre-registered PASS / FAIL / INCONCLUSIVE thresholds."""

    minimum_valid_folds: int = 10
    min_fold_samples: int = 100
    primary_horizon: int = 4
    minimum_fold_win_rate: float = 0.70
    maximum_p_value: float = 0.05
    require_positive_mae_improvement: bool = True
    lock_rules_before_run: bool = True

    def __post_init__(self) -> None:
        if self.minimum_valid_folds < 1 or self.min_fold_samples < 2:
            raise WalkForwardConfigError("minimum_valid_folds >= 1 and min_fold_samples >= 2")
        if not 0 < self.minimum_fold_win_rate <= 1:
            raise WalkForwardConfigError("minimum_fold_win_rate must be in (0, 1]")
        if not 0 < self.maximum_p_value < 1:
            raise WalkForwardConfigError("maximum_p_value must be in (0, 1)")
        if not self.lock_rules_before_run:
            raise WalkForwardConfigError("decision_rules.lock_rules_before_run must be true")


@dataclass(frozen=True)
class OptimizationSettings:
    """Conditional optimization (only after a PASS, never on the final holdout)."""

    enabled_only_if_pass: bool = True
    use_final_holdout: bool = False
    max_trials_per_model: int = 12
    experiment_id: str = "optimization_v1"

    def __post_init__(self) -> None:
        if not self.enabled_only_if_pass:
            raise WalkForwardConfigError("optimization.enabled_only_if_pass must be true")
        if self.use_final_holdout:
            raise WalkForwardConfigError("optimization.use_final_holdout must be false")
        if not 1 <= self.max_trials_per_model <= 50:
            raise WalkForwardConfigError("optimization.max_trials_per_model must be in [1, 50]")


@dataclass(frozen=True)
class WalkForwardSettings:
    """Everything the walk-forward runner needs (except data and frozen model params)."""

    experiment_id: str
    train_start: pd.Timestamp
    evaluation_start: pd.Timestamp
    evaluation_end: pd.Timestamp
    test_start_months: tuple[str, ...]
    fold_test_months: int = 2
    purge_hours: int = 4
    internal_validation_months: int = 6
    min_test_samples_per_horizon: int = 200
    window_type: str = "expanding"
    models: tuple[str, ...] = ("naive", "xgboost_return", "gru")
    horizons: tuple[int, ...] = (1, 4)
    hyperparameter_mode: str = "fixed"
    hyperparameter_source: str = "existing_selected_configs"
    primary_selection: str = "existing_validation"
    primary_candidates: tuple[str, ...] = PRIMARY_CANDIDATE_KEYS
    primary_fallback: str = "xgboost_return"
    primary_horizon: int = 4
    holdout_start: pd.Timestamp | None = None
    holdout_status: str = "auto"
    metrics: tuple[str, ...] = (
        "mae",
        "mae_improvement",
        "return_correlation",
        "fold_win_rate",
        "diebold_mariano",
    )
    correlation_method: str = "pearson"
    correlation_secondary: str = "spearman"
    correlation_min_samples: int = 30
    statistical_test: StatisticalTestSettings = field(default_factory=StatisticalTestSettings)
    decision_rules: DecisionRuleSettings = field(default_factory=DecisionRuleSettings)
    gru_device: str = "auto"
    optimization: OptimizationSettings = field(default_factory=OptimizationSettings)
    output_root: Path = Path("artifacts/walk_forward")
    protected_paths: tuple[Path, ...] = ()

    def __post_init__(self) -> None:
        if not self.experiment_id or not self.experiment_id.replace("_", "").isalnum():
            raise WalkForwardConfigError("experiment_id must be alphanumeric/underscore")
        if self.window_type != "expanding":
            raise WalkForwardConfigError("Only type: expanding is implemented")
        if self.hyperparameter_mode != "fixed":
            raise WalkForwardConfigError("hyperparameters.mode must be 'fixed' in walk-forward")
        if self.hyperparameter_source != "existing_selected_configs":
            raise WalkForwardConfigError("hyperparameters.source: existing_selected_configs")
        unknown = set(self.models) - set(MODEL_KEYS)
        if unknown:
            raise WalkForwardConfigError(f"Unknown models {sorted(unknown)}; expected {MODEL_KEYS}")
        if "naive" not in self.models:
            raise WalkForwardConfigError("The naive baseline is required (reference model)")
        if not self.horizons or any(h <= 0 for h in self.horizons):
            raise WalkForwardConfigError("horizons must be positive hours")
        if self.purge_hours < max(self.horizons):
            raise WalkForwardConfigError(
                f"purge_hours ({self.purge_hours}) must be >= max horizon ({max(self.horizons)})"
            )
        if self.statistical_test.hac_lags < max(self.horizons) - 1:
            raise WalkForwardConfigError("hac_lags must be >= max(horizons) - 1")
        if self.fold_test_months < 1 or self.internal_validation_months < 1:
            raise WalkForwardConfigError("fold_test_months / internal_validation_months >= 1")
        if not self.train_start < self.evaluation_start < self.evaluation_end:
            raise WalkForwardConfigError("train_start < evaluation_start < evaluation_end")
        if not self.test_start_months:
            raise WalkForwardConfigError("test_start_months must not be empty")
        if self.primary_selection != "existing_validation":
            raise WalkForwardConfigError("primary_candidate.selection: existing_validation")
        bad = set(self.primary_candidates) - set(PRIMARY_CANDIDATE_KEYS)
        if bad or not self.primary_candidates:
            raise WalkForwardConfigError(
                f"primary candidates must be a subset of {PRIMARY_CANDIDATE_KEYS} (never lstm)"
            )
        if self.primary_fallback not in self.primary_candidates:
            raise WalkForwardConfigError("primary_candidate.fallback must be a candidate")
        if self.primary_horizon not in self.horizons:
            raise WalkForwardConfigError("primary horizon must be one of the horizons")
        if self.decision_rules.primary_horizon != self.primary_horizon:
            raise WalkForwardConfigError("decision_rules.primary_horizon != primary_candidate")
        if self.gru_device not in ("auto", "cuda", "cpu"):
            raise WalkForwardConfigError("gru.device must be auto, cuda or cpu")
        if self.correlation_method != "pearson" or self.correlation_secondary != "spearman":
            raise WalkForwardConfigError("return_correlation: pearson (+ spearman secondary)")

    # ------------------------------------------------------------------ build
    @classmethod
    def from_config(cls, wf_cfg: dict[str, Any]) -> WalkForwardSettings:
        """Build from the content of ``walk_forward.yaml``."""
        wf = wf_cfg.get("walk_forward")
        if not isinstance(wf, dict):
            raise WalkForwardConfigError("walk_forward.yaml must contain a 'walk_forward' section")
        hp = wf.get("hyperparameters") or {}
        if bool(hp.get("allow_tuning_during_wf", False)):
            raise WalkForwardConfigError("allow_tuning_during_wf must be false (fixed parameters)")
        out = wf.get("output") or {}
        if bool(out.get("overwrite_existing_models", False)):
            raise WalkForwardConfigError("output.overwrite_existing_models must be false")
        if bool(out.get("update_dashboard_registry", False)):
            raise WalkForwardConfigError("output.update_dashboard_registry must be false")
        models_cfg = wf.get("models") or {}
        models = tuple(k for k in MODEL_KEYS if bool(models_cfg.get(k, False)))
        unknown = set(models_cfg) - set(MODEL_KEYS)
        if unknown:
            raise WalkForwardConfigError(f"Unknown models in config: {sorted(unknown)}")
        prim = wf.get("primary_candidate") or {}
        hold = wf.get("final_holdout") or {}
        corr = wf.get("return_correlation") or {}
        st = dict(wf.get("statistical_test") or {})
        dr = dict(wf.get("decision_rules") or {})
        opt = dict(wf.get("optimization") or {})
        if "random_seed" in wf:
            raise WalkForwardConfigError(
                "Do not set random_seed in walk_forward.yaml; it comes from base.yaml"
            )
        return cls(
            experiment_id=str(wf.get("experiment_id", "wf_v1")),
            window_type=str(wf.get("type", "expanding")),
            train_start=to_utc(wf["train_start"]),
            evaluation_start=to_utc(wf["evaluation_start"]),
            evaluation_end=to_utc(wf["evaluation_end"]),
            test_start_months=tuple(str(m) for m in wf["test_start_months"]),
            fold_test_months=int(wf.get("fold_test_months", 2)),
            purge_hours=int(wf.get("purge_hours", 4)),
            internal_validation_months=int(wf.get("internal_validation_months", 6)),
            min_test_samples_per_horizon=int(wf.get("min_test_samples_per_horizon", 200)),
            models=models,
            horizons=tuple(int(h) for h in wf.get("horizons", [1, 4])),
            hyperparameter_mode=str(hp.get("mode", "fixed")),
            hyperparameter_source=str(hp.get("source", "existing_selected_configs")),
            primary_selection=str(prim.get("selection", "existing_validation")),
            primary_candidates=tuple(prim.get("candidates", PRIMARY_CANDIDATE_KEYS)),
            primary_fallback=str(prim.get("fallback", "xgboost_return")),
            primary_horizon=int(prim.get("horizon", 4)),
            holdout_start=to_utc(hold["start"]) if hold.get("start") else None,
            holdout_status=str(hold.get("status", "auto")),
            metrics=tuple(wf.get("metrics", cls.metrics)),
            correlation_method=str(corr.get("method", "pearson")),
            correlation_secondary=str(corr.get("secondary", "spearman")),
            correlation_min_samples=int(corr.get("min_samples", 30)),
            statistical_test=StatisticalTestSettings(**st),
            decision_rules=DecisionRuleSettings(**dr),
            gru_device=str((wf.get("gru") or {}).get("device", "auto")),
            optimization=OptimizationSettings(**opt),
            output_root=resolve_path(out.get("root", "artifacts/walk_forward")),
            protected_paths=tuple(resolve_path(p) for p in wf.get("protected_paths", [])),
        )

    def with_overrides(self, **changes: Any) -> WalkForwardSettings:
        """Copy with fields replaced (CLI overrides); validation runs again."""
        from dataclasses import replace

        return replace(self, **changes)

    @property
    def trained_models(self) -> tuple[str, ...]:
        """Models that are fitted per fold (everything except the naive baseline)."""
        return tuple(m for m in self.models if m in TRAINED_MODEL_KEYS)

    def protocol_dict(self) -> dict[str, Any]:
        """Method choices locked in the manifest (runtime options such as device excluded)."""
        data = asdict(self)
        for key in ("gru_device", "output_root", "protected_paths"):
            data.pop(key, None)
        return data
