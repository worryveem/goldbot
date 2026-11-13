"""Deep learning settings (``configs/deep_learning.yaml``) and artifact layout.

``DLSettings`` composes the XGBoost-era ``ModelSettings`` (paths, horizons, seed, gap
rules, evaluation options - one source of truth) with the LSTM / GRU options. Nothing is
duplicated: the seed and horizons come from ``base.yaml``, the evaluation options from
``models.yaml``.

Artifact layout::

    artifacts/models/{lstm,gru}/<model>_<h>h_best.pt         state_dict (weights only)
    artifacts/models/{lstm,gru}/<model>_<h>h_best.meta.json  metadata + scalers
    artifacts/models/deep_learning_registry.json             models, trials, selection
    artifacts/predictions/deep_learning/<model>_<h>h_<split>.{parquet,csv}
    artifacts/metrics/deep_learning/...                      comparison, trials, histories
    artifacts/metrics/deep_learning/test_evaluation_record.json
    artifacts/figures/deep_learning/<split>/*.png
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from gold_forecast.models.inputs import ModelSettings

MODEL_TYPES: tuple[str, ...] = ("lstm", "gru")
TARGET_TYPES: tuple[str, ...] = ("future_return", "direct_close")
LOSSES: tuple[str, ...] = ("mse", "huber")
MONITORS: tuple[str, ...] = ("validation", "train_tail")
DEVICES: tuple[str, ...] = ("auto", "cuda", "mps", "cpu")


@dataclass(frozen=True)
class ArchConfig:
    """Recurrent network hyper-parameters (one per model type)."""

    hidden_size: int = 64
    num_layers: int = 2
    dropout: float = 0.2
    bidirectional: bool = False

    def __post_init__(self) -> None:
        if self.hidden_size < 1 or self.num_layers < 1:
            raise ValueError("hidden_size and num_layers must be >= 1")
        if not 0.0 <= self.dropout < 1.0:
            raise ValueError("dropout must be in [0, 1)")

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form."""
        return {
            "hidden_size": self.hidden_size,
            "num_layers": self.num_layers,
            "dropout": self.dropout,
            "bidirectional": self.bidirectional,
        }


@dataclass(frozen=True)
class TrainConfig:
    """Optimisation settings of one training run."""

    epochs: int = 100
    batch_size: int = 64
    learning_rate: float = 1e-3
    weight_decay: float = 1e-4
    loss: str = "mse"
    huber_delta: float = 1.0
    early_stopping: bool = True
    patience: int = 12
    min_delta: float = 0.0
    monitor: str = "validation"
    train_tail_fraction: float = 0.15
    clip_grad: bool = True
    max_norm: float = 1.0
    scheduler: bool = True
    scheduler_factor: float = 0.5
    scheduler_patience: int = 4
    min_lr: float = 1e-5
    num_workers: int = 0
    deterministic: bool = True

    def __post_init__(self) -> None:
        if self.epochs < 1 or self.batch_size < 1:
            raise ValueError("epochs and batch_size must be >= 1")
        if self.learning_rate <= 0 or self.weight_decay < 0:
            raise ValueError("learning_rate must be > 0 and weight_decay >= 0")
        if self.loss not in LOSSES:
            raise ValueError(f"loss must be one of {LOSSES}")
        if self.monitor not in MONITORS:
            raise ValueError(f"early_stopping.monitor must be one of {MONITORS}")
        if not 0.05 <= self.train_tail_fraction <= 0.5:
            raise ValueError("train_tail_fraction must be in [0.05, 0.5]")
        if self.patience < 1 or self.max_norm <= 0:
            raise ValueError("patience must be >= 1 and max_norm > 0")

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form."""
        return dict(self.__dict__)


@dataclass(frozen=True)
class DLTuningConfig:
    """Staged, budgeted search (never a full Cartesian product)."""

    enabled: bool = False
    max_trials: int = 12
    stages: dict[str, dict[str, list[Any]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.max_trials < 1:
            raise ValueError("tuning.max_trials must be >= 1")
        allowed = {"sequence_length", "hidden_size", "num_layers", "dropout"}
        allowed |= {"learning_rate", "batch_size"}
        for stage, grid in self.stages.items():
            unknown = set(grid) - allowed
            if unknown:
                raise ValueError(f"tuning stage {stage!r}: unknown parameters {sorted(unknown)}")


@dataclass(frozen=True)
class DLSettings:
    """Everything the LSTM / GRU pipeline needs."""

    base: ModelSettings
    models: tuple[str, ...] = MODEL_TYPES
    device: str = "auto"
    target_type: str = "future_return"
    feature_set: str = "scale_free"
    sequence_length: int = 48
    sequence_lengths: tuple[int, ...] = (24, 48, 72)
    allowed_gap_categories: tuple[str, ...] = ("daily_break", "weekend")
    train: TrainConfig = field(default_factory=TrainConfig)
    arch: dict[str, ArchConfig] = field(
        default_factory=lambda: {"lstm": ArchConfig(), "gru": ArchConfig()}
    )
    tuning: DLTuningConfig = field(default_factory=DLTuningConfig)

    def __post_init__(self) -> None:
        unknown = set(self.models) - set(MODEL_TYPES)
        if unknown or not self.models:
            raise ValueError(f"deep_learning.models must be a subset of {MODEL_TYPES}")
        if self.target_type not in TARGET_TYPES:
            raise ValueError(f"target_type must be one of {TARGET_TYPES}")
        if self.device not in DEVICES:
            raise ValueError(f"device must be one of {DEVICES}")
        if self.sequence_length < 2 or any(n < 2 for n in self.sequence_lengths):
            raise ValueError("sequence lengths must be >= 2 bars")
        bad = set(self.allowed_gap_categories) - {"daily_break", "weekend"}
        if bad:
            raise ValueError(f"allowed_gap_categories: unknown {sorted(bad)}")
        missing = set(self.models) - set(self.arch)
        if missing:
            raise ValueError(f"No architecture settings for {sorted(missing)}")

    # ------------------------------------------------------------------ build
    @classmethod
    def from_configs(
        cls, config: dict[str, Any], model_cfg: dict[str, Any], dl_cfg: dict[str, Any]
    ) -> DLSettings:
        """Build from ``base.yaml``, ``models.yaml`` and ``deep_learning.yaml``."""
        dl = dl_cfg.get("deep_learning") or {}
        seq = dl.get("sequence") or {}
        tr = dl.get("training") or {}
        es = tr.get("early_stopping") or {}
        gc = tr.get("gradient_clipping") or {}
        sc = tr.get("scheduler") or {}
        tun = dl.get("tuning") or {}
        if (dl.get("evaluation") or {}).get("primary_metric", "mae") != "mae":
            raise ValueError("Only deep_learning.evaluation.primary_metric: mae is supported")
        if sc.get("type", "reduce_on_plateau") != "reduce_on_plateau":
            raise ValueError("Only scheduler.type: reduce_on_plateau is supported")
        if tr.get("optimizer", "adamw") != "adamw":
            raise ValueError("Only optimizer: adamw is supported")
        models = tuple(dl.get("models", MODEL_TYPES))
        return cls(
            base=ModelSettings.from_configs(config, model_cfg),
            models=models,
            device=str(dl.get("device", "auto")),
            target_type=str(dl.get("target_type", "future_return")),
            feature_set=str(dl.get("feature_set", "scale_free")),
            sequence_length=int(seq.get("default_length", 48)),
            sequence_lengths=tuple(int(n) for n in seq.get("lengths", [24, 48, 72])),
            allowed_gap_categories=tuple(
                seq.get("allowed_gap_categories", ["daily_break", "weekend"])
            ),
            train=TrainConfig(
                epochs=int(tr.get("epochs", 100)),
                batch_size=int(tr.get("batch_size", 64)),
                learning_rate=float(tr.get("learning_rate", 1e-3)),
                weight_decay=float(tr.get("weight_decay", 1e-4)),
                loss=str(tr.get("loss", "mse")),
                huber_delta=float(tr.get("huber_delta", 1.0)),
                early_stopping=bool(es.get("enabled", True)),
                patience=int(es.get("patience", 12)),
                min_delta=float(es.get("min_delta", 0.0)),
                monitor=str(es.get("monitor", "validation")),
                train_tail_fraction=float(es.get("train_tail_fraction", 0.15)),
                clip_grad=bool(gc.get("enabled", True)),
                max_norm=float(gc.get("max_norm", 1.0)),
                scheduler=bool(sc.get("enabled", True)),
                scheduler_factor=float(sc.get("factor", 0.5)),
                scheduler_patience=int(sc.get("patience", 4)),
                min_lr=float(sc.get("min_lr", 1e-5)),
                num_workers=int(tr.get("num_workers", 0)),
                deterministic=bool(tr.get("deterministic", True)),
            ),
            arch={
                m: ArchConfig(
                    hidden_size=int((dl.get(m) or {}).get("hidden_size", 64)),
                    num_layers=int((dl.get(m) or {}).get("num_layers", 2)),
                    dropout=float((dl.get(m) or {}).get("dropout", 0.2)),
                    bidirectional=bool((dl.get(m) or {}).get("bidirectional", False)),
                )
                for m in MODEL_TYPES
            },
            tuning=DLTuningConfig(
                enabled=bool(tun.get("enabled", False)),
                max_trials=int(tun.get("max_trials", 12)),
                stages={k: dict(v) for k, v in (tun.get("stages") or {}).items()},
            ),
        )

    def with_overrides(self, **changes: Any) -> DLSettings:
        """Copy with top-level fields replaced (CLI overrides)."""
        return replace(self, **changes)

    # ------------------------------------------------------------------ paths
    @property
    def paths(self) -> DLPaths:
        """Artifact layout."""
        return DLPaths(
            self.base.models_dir,
            self.base.metrics_dir,
            self.base.figures_dir,
            self.base.predictions_dir,
        )


@dataclass(frozen=True)
class DLPaths:
    """Where the deep learning step reads and writes."""

    models_dir: Path
    metrics_dir: Path
    figures_dir: Path
    predictions_dir: Path
    family: str = "deep_learning"

    def checkpoint(self, model_type: str, horizon: int) -> Path:
        """``artifacts/models/<type>/<type>_<h>h_best.pt``."""
        return self.models_dir / model_type / f"{model_type}_{horizon}h_best.pt"

    def checkpoint_meta(self, model_type: str, horizon: int) -> Path:
        """Metadata sidecar of a checkpoint."""
        return self.checkpoint(model_type, horizon).with_suffix(".meta.json")

    @property
    def registry(self) -> Path:
        """``artifacts/models/deep_learning_registry.json``."""
        return self.models_dir / "deep_learning_registry.json"

    @property
    def metrics(self) -> Path:
        """``artifacts/metrics/deep_learning``."""
        return self.metrics_dir / self.family

    @property
    def figures(self) -> Path:
        """``artifacts/figures/deep_learning``."""
        return self.figures_dir / self.family

    def predictions(self, name: str, split: str) -> Path:
        """Per model and split (never overwrites another family's files)."""
        return self.predictions_dir / self.family / f"{name}_{split}.parquet"

    def reference_predictions(self, name: str, split: str) -> Path:
        """Saved baseline / XGBoost predictions of step 03-04."""
        family = "baseline" if name.startswith("naive_") else "xgboost"
        return self.predictions_dir / family / f"{name}_{split}.parquet"

    @property
    def test_record(self) -> Path:
        """Record of the final deep learning test evaluation."""
        return self.metrics / "test_evaluation_record.json"


def model_name(model_type: str, horizon: int) -> str:
    """``lstm_1h``, ``gru_4h``."""
    return f"{model_type}_{horizon}h"
