"""Model catalogue for the dashboard: what exists, whether it can be used, which one won.

Families (``evaluation.compare.MODEL_KEYS``): ``naive``, ``xgb_direct``, ``xgb_return``,
``lstm``, ``gru``; one model per family and horizon (``gru_1h`` ...).

``check_model`` assigns one status per model, and only ``Available`` after the model was
actually loaded and verified (a file name alone is not enough):

- ``Not Trained``      - not in its registry (or the registry does not exist);
- ``Missing Artifact`` - registered, but the model / checkpoint file is gone;
- ``Invalid Schema``   - trained on another feature schema than the current one, or its
  feature list is not part of the current schema;
- ``Unable To Load``   - the file is corrupt, its hash differs from the metadata, the
  registry is unsupported, or an optional dependency (PyTorch) is missing;
- ``Available``        - loaded and verified.

The best model per horizon comes from the **validation** selection recorded by the
training steps: the deep learning registry (naive + XGBoost + LSTM / GRU compared on the
common validation samples) when complete, otherwise the XGBoost registry. Test results
are never consulted here. Model files are only read from the registry locations - the
user can never point the dashboard at an arbitrary file.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from gold_forecast.config import PROJECT_ROOT
from gold_forecast.dashboard.settings import DashboardSettings
from gold_forecast.evaluation.compare import MODEL_KEY_LABELS, MODEL_KEYS
from gold_forecast.models.deep_learning.checkpoints import read_metadata
from gold_forecast.models.registry import ArtifactPaths, load_forecaster, read_registry

logger = logging.getLogger(__name__)

FAMILIES: tuple[str, ...] = MODEL_KEYS
FAMILY_LABELS: dict[str, str] = {**MODEL_KEY_LABELS, "naive": "Naive Baseline"}
KIND_BASELINE, KIND_XGBOOST, KIND_DL = "baseline", "xgboost", "deep_learning"
FAMILY_KIND = {
    "naive": KIND_BASELINE,
    "xgb_direct": KIND_XGBOOST,
    "xgb_return": KIND_XGBOOST,
    "lstm": KIND_DL,
    "gru": KIND_DL,
}


class ModelStatus(StrEnum):
    """Usability of one model."""

    AVAILABLE = "Available"
    MISSING_ARTIFACT = "Missing Artifact"
    INVALID_SCHEMA = "Invalid Schema"
    LOAD_ERROR = "Unable To Load"
    NOT_TRAINED = "Not Trained"


def model_name(family: str, horizon: int) -> str:
    """``<family>_<h>h`` (registry naming of every step)."""
    return f"{family}_{horizon}h"


def family_of(name: str) -> str:
    """``gru_1h`` -> ``gru``."""
    return name.rsplit("_", 1)[0]


def safe_message(exc: BaseException) -> str:
    """Exception text for the UI, with absolute project paths shortened."""
    text = f"{type(exc).__name__}: {exc}"
    return text.replace(str(PROJECT_ROOT), "<project>")


# ---------------------------------------------------------------------------
# Registries and catalogue
# ---------------------------------------------------------------------------


@dataclass
class Registries:
    """Both model registries as read from disk (``None`` = not trained / unreadable)."""

    xgb: dict[str, Any] | None
    dl: dict[str, Any] | None
    errors: dict[str, str] = field(default_factory=dict)


def read_registries(settings: DashboardSettings) -> Registries:
    """Read the XGBoost and deep learning registries (errors are recorded, not raised)."""
    errors: dict[str, str] = {}
    xgb = dl = None
    try:
        xgb = read_registry(ArtifactPaths.from_settings(settings.model))
    except (OSError, ValueError) as exc:
        errors[KIND_XGBOOST] = safe_message(exc)
    if settings.dl.paths.registry.is_file():
        try:
            # pipeline imports torch: without the `dl` extra the LSTM / GRU are unusable.
            from gold_forecast.models.deep_learning.pipeline import read_dl_registry

            dl = read_dl_registry(settings.dl.paths)
        except ImportError:
            errors[KIND_DL] = "PyTorch is not installed (pip install -e .[dl])."
        except (OSError, ValueError) as exc:
            errors[KIND_DL] = safe_message(exc)
    return Registries(xgb, dl, errors)


@dataclass(frozen=True)
class ModelEntry:
    """One registered (or expected) model."""

    name: str
    family: str
    horizon: int
    meta: dict[str, Any]
    artifact: Path | None

    @property
    def kind(self) -> str:
        """``baseline`` | ``xgboost`` | ``deep_learning``."""
        return FAMILY_KIND[self.family]

    @property
    def label(self) -> str:
        """``GRU 1H``."""
        return f"{FAMILY_LABELS[self.family]} {self.horizon}H"

    @property
    def registered(self) -> bool:
        """True when the model is in its registry."""
        return bool(self.meta)


def catalog(settings: DashboardSettings, registries: Registries) -> dict[str, ModelEntry]:
    """Every family x horizon, with its registry entry and artifact location."""
    xgb_models = (registries.xgb or {}).get("models", {})
    dl_models = (registries.dl or {}).get("models", {})
    xgb_dir = ArtifactPaths.from_settings(settings.model).model_dir
    out: dict[str, ModelEntry] = {}
    for h in settings.horizons:
        for family in FAMILIES:
            name = model_name(family, h)
            kind = FAMILY_KIND[family]
            if kind == KIND_DL:
                meta = dict(dl_models.get(name) or {})
                artifact = settings.dl.paths.models_dir / meta["checkpoint"] if meta else None
            else:
                meta = dict(xgb_models.get(name) or {})
                artifact = xgb_dir / meta["model_file"] if meta.get("model_file") else None
            out[name] = ModelEntry(name, family, h, meta, artifact)
    return out


def file_sha256(path: Path) -> str:
    """SHA-256 of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def model_version(entry: ModelEntry) -> str | None:
    """Short identifier of the exact artifact (content hash), ``persistence`` for naive."""
    if entry.kind == KIND_BASELINE:
        return "persistence" if entry.registered else None
    if entry.kind == KIND_DL:
        sha = entry.meta.get("weights_sha256")
        return str(sha)[:12] if sha else None
    if entry.artifact is not None and entry.artifact.is_file():
        return file_sha256(entry.artifact)[:12]
    return None


# ---------------------------------------------------------------------------
# Loading and checking
# ---------------------------------------------------------------------------


def load_model(
    entry: ModelEntry,
    settings: DashboardSettings,
    registries: Registries,
    schema_fingerprint: str | None,
) -> Any:
    """Load a registered model with the project's own loaders (verifying everything)."""
    if not entry.registered:
        raise KeyError(f"{entry.name} is not registered")
    if entry.kind in (KIND_BASELINE, KIND_XGBOOST):
        assert registries.xgb is not None
        return load_forecaster(
            ArtifactPaths.from_settings(settings.model), registries.xgb, entry.name, "final"
        )
    from gold_forecast.models.deep_learning.checkpoints import load_checkpoint
    from gold_forecast.models.deep_learning.trainer import select_device

    assert entry.artifact is not None
    ck = load_checkpoint(
        entry.artifact,
        schema_fingerprint=schema_fingerprint,
        device=select_device(settings.dl.device),
    )
    if ck.metadata.get("weights_sha256") != entry.meta.get("weights_sha256"):
        raise ValueError(f"{entry.name}: registry and checkpoint metadata disagree (weights hash)")
    return ck


ModelLoader = Callable[[ModelEntry], Any]


@dataclass(frozen=True)
class ModelCheck:
    """Status of one model plus the metadata the UI shows."""

    entry: ModelEntry
    status: ModelStatus
    reason: str
    version: str | None = None

    @property
    def available(self) -> bool:
        """True only for ``Available``."""
        return self.status is ModelStatus.AVAILABLE

    @property
    def trained_at(self) -> str | None:
        """Training timestamp from the registry."""
        return self.entry.meta.get("trained_at_utc")

    @property
    def train_seconds(self) -> float | None:
        """Training duration when recorded (deep learning registry)."""
        value = self.entry.meta.get("train_seconds")
        return float(value) if value is not None else None

    @property
    def sequence_length(self) -> int | None:
        """Bars per input window (LSTM / GRU)."""
        value = (self.entry.meta.get("params") or {}).get("sequence_length")
        return int(value) if value is not None else None


def _schema_problem(entry: ModelEntry, registries: Registries, schema: Any | None) -> str | None:
    if schema is None:
        return "The current feature schema (data/processed) is missing or invalid."
    if entry.kind == KIND_BASELINE:
        return None
    if entry.kind == KIND_XGBOOST:
        trained = (registries.xgb or {}).get("dataset", {}).get("schema_fingerprint")
        trained = entry.meta.get("schema_fingerprint", trained)
        features = list(entry.meta.get("feature_names") or [])
    else:
        assert entry.artifact is not None
        meta = read_metadata(entry.artifact)
        trained = meta.get("schema_fingerprint")
        features = list(meta.get("feature_names") or [])
    if trained != schema.fingerprint:
        return f"Trained on feature schema {trained}, current schema is {schema.fingerprint}."
    unknown = [c for c in features if c not in set(schema.feature_columns)]
    if unknown:
        return f"Features not in the current schema: {unknown[:5]}"
    return None


def check_model(
    entry: ModelEntry, registries: Registries, schema: Any | None, loader: ModelLoader
) -> ModelCheck:
    """Status of one model (see module docstring); never raises."""
    registry_error = registries.errors.get(KIND_DL if entry.kind == KIND_DL else KIND_XGBOOST)
    if registry_error:
        return ModelCheck(entry, ModelStatus.LOAD_ERROR, f"Registry unreadable: {registry_error}")
    if not entry.registered:
        script = "05_train_dl.py" if entry.kind == KIND_DL else "03_train.py"
        return ModelCheck(
            entry, ModelStatus.NOT_TRAINED, f"Not in the registry (python scripts/{script})."
        )
    if entry.kind != KIND_BASELINE and (entry.artifact is None or not entry.artifact.is_file()):
        return ModelCheck(
            entry, ModelStatus.MISSING_ARTIFACT, "Registered, but the model file is missing."
        )
    if entry.kind == KIND_DL and not entry.artifact.with_suffix(".meta.json").is_file():
        return ModelCheck(
            entry, ModelStatus.MISSING_ARTIFACT, "Checkpoint metadata (.meta.json) is missing."
        )
    try:
        problem = _schema_problem(entry, registries, schema)
    except (OSError, ValueError) as exc:
        return ModelCheck(entry, ModelStatus.LOAD_ERROR, safe_message(exc))
    if problem:
        return ModelCheck(entry, ModelStatus.INVALID_SCHEMA, problem)
    try:
        version = model_version(entry)
        loader(entry)
    except ImportError as exc:
        reason = (
            "PyTorch is not installed (pip install -e .[dl])."
            if "torch" in str(exc)
            else safe_message(exc)
        )
        return ModelCheck(entry, ModelStatus.LOAD_ERROR, reason)
    except Exception as exc:  # noqa: BLE001 - any loader failure means "unable to load"
        logger.warning("Cannot load %s", entry.name, exc_info=True)
        return ModelCheck(entry, ModelStatus.LOAD_ERROR, safe_message(exc))
    return ModelCheck(entry, ModelStatus.AVAILABLE, "Loaded and verified.", version)


def check_all(
    entries: dict[str, ModelEntry], registries: Registries, schema: Any | None, loader: ModelLoader
) -> dict[str, ModelCheck]:
    """``check_model`` for every catalogue entry."""
    return {name: check_model(e, registries, schema, loader) for name, e in entries.items()}


# ---------------------------------------------------------------------------
# Best model on validation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BestChoice:
    """The model selected on validation for one horizon."""

    horizon: int
    model_name: str
    source: str
    criterion: str
    validation_mae: float | None
    n_common: int | None
    selected_at: str | None
    ranking: tuple[tuple[str, float], ...]

    @property
    def family(self) -> str:
        """Family of the selected model."""
        return family_of(self.model_name)


def best_validation(registries: Registries, horizons: tuple[int, ...]) -> dict[int, BestChoice]:
    """Per horizon, the recorded validation selection (deep learning registry first)."""
    out: dict[int, BestChoice] = {}
    sources = (("deep_learning_registry", registries.dl), ("xgboost_registry", registries.xgb))
    for h in horizons:
        for source, registry in sources:
            sel = (registry or {}).get("selection", {}).get(f"{h}h") or {}
            if sel.get("status") != "completed" or not sel.get("best_model"):
                continue
            ranking = tuple(
                (str(r["model_name"]), float(r["validation_mae"])) for r in sel.get("ranking", [])
            )
            best = str(sel["best_model"])
            out[h] = BestChoice(
                horizon=h,
                model_name=best,
                source=source,
                criterion=str(sel.get("criterion", "lowest validation MAE")),
                validation_mae=dict(ranking).get(best),
                n_common=(sel.get("common_samples") or {}).get("n_common"),
                selected_at=sel.get("at_utc"),
                ranking=ranking,
            )
            break
    return out


def resolve_choice(choice: str, horizon: int, best: dict[int, BestChoice]) -> str | None:
    """Registry name for a UI choice (``best_validation`` or a family) and a horizon."""
    if choice == "best_validation":
        return best[horizon].model_name if horizon in best else None
    if choice not in FAMILIES:
        raise ValueError(f"Unknown model choice {choice!r}")
    return model_name(choice, horizon)
