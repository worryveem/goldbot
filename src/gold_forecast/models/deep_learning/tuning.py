"""Staged, budgeted hyper-parameter search for LSTM / GRU (validation MAE, never test).

Per (model type, horizon), at most ``max_trials`` trainings, default configuration first:

1. ``default``            - configs/deep_learning.yaml as is;
2. ``sequence_length``    - the other window lengths (24 / 48 / 72) with the default
   architecture -> the best length is kept;
3. ``architecture``       - hidden size x layers grid at the best length;
4. ``regularization``     - one parameter at a time around the best so far
   (dropout, learning rate, batch size).

A stage is a product grid of its parameters, except ``regularization`` which varies one
parameter at a time. Configurations already trained are skipped. The score of a trial is
its **validation MAE of the predicted close (USD) divided by the naive MAE on the same
samples** (after inverse scaling and return -> price conversion). The ratio is needed
because each sequence length keeps a different set of samples (longer windows are invalid
more often), so raw MAEs of two lengths are not comparable; for configurations with the
same length it ranks exactly like the MAE. Every trial is recorded. The final model choice
across families (naive / XGBoost / LSTM / GRU) uses the MAE on the common samples.

Caveat (documented in docs/deep_learning.md): with ``early_stopping.monitor: validation``
the validation split chooses both the epoch and the configuration, so the selected
validation MAE is optimistic; the test split, used once afterwards, is the independent
estimate.
"""

from __future__ import annotations

import itertools
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from gold_forecast.models.deep_learning.settings import ArchConfig, TrainConfig

logger = logging.getLogger(__name__)

ARCH_KEYS = ("hidden_size", "num_layers", "dropout")
TRAIN_KEYS = ("learning_rate", "batch_size")


@dataclass(frozen=True)
class TrialConfig:
    """One candidate configuration."""

    model_type: str
    horizon: int
    sequence_length: int
    arch: ArchConfig
    train: TrainConfig
    stage: str = "default"

    def key(self) -> tuple[Any, ...]:
        """Identity used to skip duplicates."""
        return (
            self.sequence_length,
            self.arch.hidden_size,
            self.arch.num_layers,
            self.arch.dropout,
            self.arch.bidirectional,
            self.train.learning_rate,
            self.train.batch_size,
        )

    def params(self) -> dict[str, Any]:
        """Tuned parameters (flat, JSON-friendly)."""
        return {
            "sequence_length": self.sequence_length,
            **self.arch.to_dict(),
            "learning_rate": self.train.learning_rate,
            "batch_size": self.train.batch_size,
        }

    def with_params(self, stage: str, **params: Any) -> TrialConfig:
        """Copy with some parameters changed."""
        arch = replace(self.arch, **{k: v for k, v in params.items() if k in ARCH_KEYS})
        train = replace(self.train, **{k: v for k, v in params.items() if k in TRAIN_KEYS})
        seq = int(params.get("sequence_length", self.sequence_length))
        return replace(self, sequence_length=seq, arch=arch, train=train, stage=stage)


def stage_candidates(
    best: TrialConfig, stage: str, grid: dict[str, list[Any]]
) -> list[TrialConfig]:
    """Configurations of one stage around ``best``."""
    if not grid:
        return []
    if stage == "regularization":
        return [best.with_params(stage, **{k: v}) for k, values in grid.items() for v in values]
    keys = list(grid)
    return [
        best.with_params(stage, **dict(zip(keys, combo, strict=True)))
        for combo in itertools.product(*(grid[k] for k in keys))
    ]


def staged_search(
    default: TrialConfig,
    stages: dict[str, dict[str, list[Any]]],
    max_trials: int,
    run: Callable[[TrialConfig, int], Any],
    score: Callable[[Any], float],
) -> tuple[list[Any], Any]:
    """Run the staged search; returns ``(all outcomes, best outcome)``.

    ``run(config, trial_id)`` trains one configuration; ``score(outcome)`` is its
    validation MAE relative to the naive forecast on the same samples (lower is better).
    """
    outcomes: list[Any] = []
    seen: set[tuple[Any, ...]] = set()

    def attempt(cfg: TrialConfig) -> None:
        if len(outcomes) >= max_trials or cfg.key() in seen:
            return
        seen.add(cfg.key())
        outcomes.append(run(cfg, len(outcomes)))

    attempt(default)
    best = outcomes[0]
    for stage, grid in stages.items():
        for cfg in stage_candidates(best.config, stage, grid):
            attempt(cfg)
        best = min(outcomes, key=score)
        logger.info(
            "%s %dh after stage %s: best trial %d (validation MAE / naive MAE %.5f, %s)",
            default.model_type,
            default.horizon,
            stage,
            best.trial_id,
            score(best),
            best.config.params(),
        )
        if len(outcomes) >= max_trials:
            logger.info("Trial budget (%d) reached", max_trials)
            break
    return outcomes, min(outcomes, key=score)
