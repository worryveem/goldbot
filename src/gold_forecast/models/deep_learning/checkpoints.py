"""Save / load LSTM-GRU checkpoints (``state_dict``) with a JSON metadata sidecar.

``<model>_<h>h_best.pt`` holds only the ``state_dict`` (tensors) and is loaded with
``torch.load(..., weights_only=True)``, so no arbitrary Python object is unpickled (do not
load checkpoints from untrusted sources anyway). ``<model>_<h>h_best.meta.json`` holds
everything needed to rebuild and check the model: architecture, sequence length, input
columns and their order, feature schema fingerprint, dataset fingerprint, scalers,
training summary, metrics, versions, seed and device. It holds no credentials.

``load_checkpoint`` verifies: the SHA-256 of the weights file, the schema fingerprint
(when given), the preprocessor's input columns vs. the architecture's ``input_size``, and
a strict ``load_state_dict`` (same layers and shapes).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gold_forecast.analysis.eda import write_json
from gold_forecast.models.deep_learning.dataset import SequencePreprocessor, TargetScaler

CHECKPOINT_FORMAT = 1


class CheckpointError(ValueError):
    """Raised when a checkpoint is missing, corrupt or incompatible."""


def file_sha256(path: Path) -> str:
    """SHA-256 of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def save_checkpoint(model: Any, path: Path, metadata: dict[str, Any]) -> tuple[Path, Path]:
    """Write ``state_dict`` + sidecar (adds format version, weights hash, architecture)."""
    import torch

    path.parent.mkdir(parents=True, exist_ok=True)
    state = {k: v.detach().cpu() for k, v in model.state_dict().items()}
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        torch.save(state, tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    meta = dict(metadata)
    meta["checkpoint_format"] = CHECKPOINT_FORMAT
    meta["architecture"] = dict(model.config)
    meta["weights_file"] = path.name
    meta["weights_sha256"] = file_sha256(path)
    meta_path = path.with_suffix(".meta.json")
    write_json(meta, meta_path)
    return path, meta_path


@dataclass
class LoadedCheckpoint:
    """A rebuilt model with its preprocessing."""

    model: Any
    metadata: dict[str, Any]
    preprocessor: SequencePreprocessor
    target_scaler: TargetScaler

    @property
    def sequence_length(self) -> int:
        """Bars per input window."""
        return int(self.metadata["sequence_length"])


def read_metadata(path: Path) -> dict[str, Any]:
    """Sidecar of a checkpoint (``CheckpointError`` if absent)."""
    meta_path = path.with_suffix(".meta.json")
    if not path.is_file() or not meta_path.is_file():
        raise CheckpointError(
            f"Checkpoint not found: {path} (+ .meta.json). "
            "Train first: python scripts/05_train_dl.py"
        )
    return json.loads(meta_path.read_text(encoding="utf-8"))


def load_checkpoint(
    path: Path, *, schema_fingerprint: str | None = None, device: Any = "cpu"
) -> LoadedCheckpoint:
    """Rebuild a model from disk and verify its compatibility (see module docstring)."""
    import torch

    from gold_forecast.models.deep_learning.base import build_network

    meta = read_metadata(path)
    if meta.get("checkpoint_format") != CHECKPOINT_FORMAT:
        raise CheckpointError(f"{path.name}: unsupported checkpoint format")
    if file_sha256(path) != meta.get("weights_sha256"):
        raise CheckpointError(f"{path.name}: weights file does not match its metadata (hash)")
    if schema_fingerprint is not None and meta.get("schema_fingerprint") != schema_fingerprint:
        raise CheckpointError(
            f"{path.name}: trained on feature schema {meta.get('schema_fingerprint')}, current "
            f"schema is {schema_fingerprint}; retrain (python scripts/05_train_dl.py)"
        )
    preprocessor = SequencePreprocessor.from_dict(meta["preprocessor"])
    target_scaler = TargetScaler.from_dict(meta["target_scaler"])
    arch = meta["architecture"]
    if int(arch["input_size"]) != preprocessor.n_inputs:
        raise CheckpointError(
            f"{path.name}: input_size {arch['input_size']} != {preprocessor.n_inputs} "
            "preprocessed input columns"
        )
    if list(meta.get("input_columns", [])) != preprocessor.input_columns:
        raise CheckpointError(f"{path.name}: input column order differs from the preprocessor")
    model = build_network(arch["cell_type"], int(arch["input_size"]), arch)
    state = torch.load(path, map_location="cpu", weights_only=True)
    try:
        model.load_state_dict(state, strict=True)
    except RuntimeError as exc:
        raise CheckpointError(f"{path.name}: state_dict does not fit the architecture") from exc
    model.to(device).eval()
    return LoadedCheckpoint(model, meta, preprocessor, target_scaler)
