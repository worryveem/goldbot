"""PyTorch training loop: AdamW, MSE/Huber, early stopping, ReduceLROnPlateau, clipping.

``train_network`` runs, per epoch:

1. **train**: ``model.train()``, mini-batches in a seeded random order (the order of
   *training windows* inside train is shuffled; samples, splits and windows are never
   mixed across time), ``loss.backward()``, ``clip_grad_norm_`` (pre-clip norm recorded),
   ``optimizer.step()``;
2. **monitor**: ``model.eval()`` + ``torch.no_grad()`` on the monitoring set (validation,
   or a purged tail of train - never test); no parameter is updated here;
3. ``ReduceLROnPlateau.step(monitor_loss)`` and early stopping on the same loss; the best
   state is kept and restored at the end (``best_epoch``, ``best_monitor_loss``).

Losses are on the scaled target; USD metrics are computed by the pipeline after the
inverse transform. Everything is seeded (``seed_everything``); bit-exact results are
only expected on the same hardware / software stack.
"""

from __future__ import annotations

import copy
import logging
import os
import random
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import torch
from torch import nn

from gold_forecast.models.deep_learning.dataset import GoldSequenceDataset
from gold_forecast.models.deep_learning.settings import TrainConfig

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Device and reproducibility
# ---------------------------------------------------------------------------


def select_device(preference: str = "auto") -> torch.device:
    """``auto``: CUDA if usable, else MPS, else CPU. Explicit choices are verified."""
    if preference == "cpu":
        return torch.device("cpu")
    cuda_ok = torch.cuda.is_available()
    mps_ok = bool(getattr(torch.backends, "mps", None)) and torch.backends.mps.is_available()
    if preference == "cuda":
        if not cuda_ok:
            raise RuntimeError("device: cuda requested but torch.cuda.is_available() is False")
        return torch.device("cuda")
    if preference == "mps":
        if not mps_ok:
            raise RuntimeError("device: mps requested but MPS is not available")
        return torch.device("mps")
    if preference != "auto":
        raise ValueError(f"Unknown device {preference!r}")
    if cuda_ok:
        return torch.device("cuda")
    if mps_ok:
        return torch.device("mps")
    return torch.device("cpu")


def device_info(device: torch.device) -> dict[str, Any]:
    """Device description for logs and metadata."""
    info: dict[str, Any] = {
        "device": str(device),
        "torch_version": torch.__version__,
        "cuda_available": torch.cuda.is_available(),
    }
    if device.type == "cuda":
        props = torch.cuda.get_device_properties(device)
        info.update(
            gpu_name=props.name,
            gpu_memory_gb=round(props.total_memory / 1024**3, 2),
            cuda_version=torch.version.cuda,
            cudnn_version=torch.backends.cudnn.version(),
        )
    else:
        info["cpu_threads"] = torch.get_num_threads()
    return info


def seed_everything(seed: int, deterministic: bool = True) -> dict[str, Any]:
    """Seed Python, NumPy and PyTorch (CPU + CUDA); returns the determinism settings."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    torch.backends.cudnn.deterministic = bool(deterministic)
    torch.backends.cudnn.benchmark = not deterministic
    return {
        "seed": int(seed),
        "cudnn_deterministic": bool(deterministic),
        "cudnn_benchmark": not deterministic,
        "note": "bit-exact reproducibility is only expected on the same hardware/software",
    }


# ---------------------------------------------------------------------------
# Early stopping
# ---------------------------------------------------------------------------


@dataclass
class EarlyStopping:
    """Stop when the monitored loss has not improved by ``min_delta`` for ``patience`` epochs."""

    patience: int = 12
    min_delta: float = 0.0
    best: float = float("inf")
    best_epoch: int = 0
    bad_epochs: int = 0

    def step(self, value: float, epoch: int) -> bool:
        """Record one epoch; returns True when ``value`` is a new best."""
        if not np.isfinite(value):
            self.bad_epochs += 1
            return False
        if value < self.best - self.min_delta:
            self.best, self.best_epoch, self.bad_epochs = float(value), int(epoch), 0
            return True
        self.bad_epochs += 1
        return False

    @property
    def should_stop(self) -> bool:
        """True after ``patience`` epochs without improvement."""
        return self.bad_epochs >= self.patience


# ---------------------------------------------------------------------------
# Loaders, loss, prediction
# ---------------------------------------------------------------------------


def make_loader(
    dataset: GoldSequenceDataset,
    batch_size: int,
    *,
    shuffle: bool,
    seed: int,
    device: torch.device,
    num_workers: int = 0,
) -> torch.utils.data.DataLoader:
    """Batches fetched in one vectorised call per batch (``BatchSampler`` + ``batch_size=None``)."""
    from torch.utils.data import BatchSampler, DataLoader, RandomSampler, SequentialSampler

    if shuffle:
        generator = torch.Generator().manual_seed(seed)
        base = RandomSampler(range(len(dataset)), generator=generator)
    else:
        base = SequentialSampler(range(len(dataset)))
    sampler = BatchSampler(base, batch_size=batch_size, drop_last=False)
    return DataLoader(
        dataset,
        sampler=sampler,
        batch_size=None,
        num_workers=num_workers,
        pin_memory=device.type == "cuda",
    )


def make_loss(cfg: TrainConfig) -> nn.Module:
    """``MSELoss`` or ``HuberLoss`` (on the scaled target)."""
    return nn.MSELoss() if cfg.loss == "mse" else nn.HuberLoss(delta=cfg.huber_delta)


def _to_device(batch: Any, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    x, y = batch
    x = torch.as_tensor(x).to(device, non_blocking=True)
    y = torch.as_tensor(y).to(device, non_blocking=True).reshape(-1, 1)
    return x, y


@torch.no_grad()
def evaluate_loss(model: nn.Module, loader: Any, loss_fn: nn.Module, device: torch.device) -> float:
    """Mean loss over a loader in eval mode (no parameter update, no dropout)."""
    model.eval()
    total, count = 0.0, 0
    for batch in loader:
        x, y = _to_device(batch, device)
        loss = loss_fn(model(x), y)
        total += float(loss) * len(y)
        count += len(y)
    return total / max(count, 1)


@torch.no_grad()
def predict_scaled(
    model: nn.Module, dataset: GoldSequenceDataset, device: torch.device, batch_size: int = 512
) -> np.ndarray:
    """Scaled predictions for every window of ``dataset`` (in order)."""
    model.eval()
    out = []
    for start in range(0, len(dataset), batch_size):
        idx = np.arange(start, min(start + batch_size, len(dataset)))
        x = torch.as_tensor(dataset.inputs(idx)).to(device)
        out.append(model(x).reshape(-1).float().cpu().numpy())
    return np.concatenate(out) if out else np.empty(0, dtype="float32")


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------


@dataclass
class TrainResult:
    """What one training run produced (the model holds the best state on return)."""

    history: pd.DataFrame
    best_epoch: int
    best_monitor_loss: float
    epochs_run: int
    stopped_early: bool
    seconds: float
    monitor: str
    extra: dict[str, Any] = field(default_factory=dict)


def train_network(
    model: nn.Module,
    train_ds: GoldSequenceDataset,
    monitor_ds: GoldSequenceDataset,
    cfg: TrainConfig,
    device: torch.device,
    seed: int,
    *,
    label: str = "model",
    monitor_name: str = "validation",
    show_progress: bool = False,
) -> TrainResult:
    """Train with early stopping on ``monitor_ds``; restores the best epoch's weights."""
    if len(train_ds) == 0 or len(monitor_ds) == 0:
        raise ValueError(f"{label}: empty training or monitoring dataset")
    model.to(device)
    loss_fn = make_loss(cfg)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=cfg.learning_rate, weight_decay=cfg.weight_decay
    )
    scheduler = (
        torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer,
            mode="min",
            factor=cfg.scheduler_factor,
            patience=cfg.scheduler_patience,
            min_lr=cfg.min_lr,
        )
        if cfg.scheduler
        else None
    )
    train_loader = make_loader(
        train_ds,
        cfg.batch_size,
        shuffle=True,
        seed=seed,
        device=device,
        num_workers=cfg.num_workers,
    )
    monitor_loader = make_loader(
        monitor_ds, 1024, shuffle=False, seed=seed, device=device, num_workers=cfg.num_workers
    )
    stopper = EarlyStopping(cfg.patience, cfg.min_delta)
    best_state = copy.deepcopy({k: v.detach().cpu() for k, v in model.state_dict().items()})
    rows: list[dict[str, Any]] = []
    started = time.perf_counter()
    epochs: Any = range(1, cfg.epochs + 1)
    if show_progress:
        try:
            from tqdm.auto import tqdm

            epochs = tqdm(epochs, desc=label, leave=False)
        except ImportError:  # tqdm is optional
            pass
    stopped_early = False
    for epoch in epochs:
        t0 = time.perf_counter()
        model.train()
        total, count, norms = 0.0, 0, []
        for batch in train_loader:
            x, y = _to_device(batch, device)
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(x), y)
            if not torch.isfinite(loss):
                raise FloatingPointError(f"{label}: non-finite training loss at epoch {epoch}")
            loss.backward()
            if cfg.clip_grad:
                norm = torch.nn.utils.clip_grad_norm_(model.parameters(), cfg.max_norm)
                norms.append(float(norm))
            optimizer.step()
            total += float(loss.detach()) * len(y)
            count += len(y)
        train_loss = total / count
        monitor_loss = evaluate_loss(model, monitor_loader, loss_fn, device)
        lr = optimizer.param_groups[0]["lr"]
        if scheduler is not None:
            scheduler.step(monitor_loss)
        improved = stopper.step(monitor_loss, epoch)
        if improved:
            best_state = copy.deepcopy({k: v.detach().cpu() for k, v in model.state_dict().items()})
        rows.append(
            {
                "epoch": epoch,
                "train_loss": train_loss,
                "monitor_loss": monitor_loss,
                "learning_rate": lr,
                "grad_norm_mean": float(np.mean(norms)) if norms else np.nan,
                "grad_norm_max": float(np.max(norms)) if norms else np.nan,
                "clipped_share": float(np.mean(np.array(norms) > cfg.max_norm)) if norms else 0.0,
                "improved": improved,
                "seconds": time.perf_counter() - t0,
            }
        )
        log = logger.info if epoch == 1 or epoch % 10 == 0 else logger.debug
        log(
            "%s epoch %3d: train %.5f  %s %.5f  lr %.2e%s",
            label,
            epoch,
            train_loss,
            monitor_name,
            monitor_loss,
            lr,
            "  *" if improved else "",
        )
        if cfg.early_stopping and stopper.should_stop:
            stopped_early = True
            logger.info(
                "%s: early stop at epoch %d (best epoch %d, %s loss %.5f)",
                label,
                epoch,
                stopper.best_epoch,
                monitor_name,
                stopper.best,
            )
            break
    model.load_state_dict(best_state)
    history = pd.DataFrame(rows)
    return TrainResult(
        history=history,
        best_epoch=stopper.best_epoch,
        best_monitor_loss=stopper.best,
        epochs_run=len(rows),
        stopped_early=stopped_early,
        seconds=time.perf_counter() - started,
        monitor=monitor_name,
    )
