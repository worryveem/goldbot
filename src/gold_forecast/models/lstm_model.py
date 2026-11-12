"""Recurrent neural networks (LSTM and GRU) in PyTorch.

A single module covers both architectures: they share the same data pipeline
(sliding windows of ``sequence_length`` past H1 bars) and only differ in the
recurrent cell (``cell_type: lstm | gru`` in ``configs/models.yaml``).

Responsibilities (to be implemented):
    - Sliding-window dataset built from chronologically split data.
    - ``nn.LSTM`` / ``nn.GRU`` + linear head, one output per horizon.
    - Training loop with early stopping, seeding and checkpointing.

PyTorch is an optional dependency (``pip install -e .[dl]``) and must be imported
lazily inside functions so the rest of the package works without it.

STATUS: PLACEHOLDER - no logic implemented yet.
"""

from __future__ import annotations

from typing import Any, Literal

CellType = Literal["lstm", "gru"]


def build_recurrent_model(cell_type: CellType, n_features: int, params: dict[str, Any]) -> Any:
    """Return a PyTorch ``nn.Module`` using an LSTM or GRU cell."""
    raise NotImplementedError("build_recurrent_model is planned for step 5 (deep learning).")


def train_recurrent_model(model: Any, train_data: Any, valid_data: Any, params: dict) -> Any:
    """Train the network with early stopping and return the best model."""
    raise NotImplementedError("train_recurrent_model is planned for step 5 (deep learning).")
