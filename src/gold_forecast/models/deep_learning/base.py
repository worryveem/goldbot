"""Shared recurrent regressor: input sequence -> LSTM/GRU layers -> last hidden state -> head.

``[batch, sequence_length, n_inputs]`` -> recurrent layers (``batch_first=True``) -> the
final hidden state of the last layer ``h_n[-1]`` (for a bidirectional network, the forward
and backward final states are concatenated) -> dropout -> ``Linear`` -> one unbounded
regression output per sample (scaled target).

The final hidden state summarises the whole window: for an LSTM it is the output gate
applied to the cell state, which carries long-range information through additive
updates; a GRU merges the two into one state with an update and a reset gate. Both read
the window from the oldest bar to bar T; every bar is known at the prediction origin, so
even a bidirectional reading would not see the future (it is off by default).

The output layer is linear (no activation that would bound the forecast) and initialised
with small weights and zero bias, so an untrained network predicts a scaled return close
to 0 - i.e. it starts near the naive forecast and must learn to beat it.
"""

from __future__ import annotations

from typing import Any

import torch
from torch import nn

CELLS = {"lstm": nn.LSTM, "gru": nn.GRU}


class RecurrentRegressor(nn.Module):
    """Configurable LSTM / GRU sequence-to-one regressor."""

    cell_type: str = "lstm"

    def __init__(
        self,
        input_size: int,
        hidden_size: int = 64,
        num_layers: int = 2,
        dropout: float = 0.2,
        bidirectional: bool = False,
        output_size: int = 1,
    ) -> None:
        super().__init__()
        if input_size < 1 or hidden_size < 1 or num_layers < 1 or output_size < 1:
            raise ValueError("input_size, hidden_size, num_layers, output_size must be >= 1")
        if not 0.0 <= dropout < 1.0:
            raise ValueError("dropout must be in [0, 1)")
        self.config: dict[str, Any] = {
            "cell_type": self.cell_type,
            "input_size": int(input_size),
            "hidden_size": int(hidden_size),
            "num_layers": int(num_layers),
            "dropout": float(dropout),
            "bidirectional": bool(bidirectional),
            "output_size": int(output_size),
        }
        self.recurrent = CELLS[self.cell_type](
            input_size=input_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            # inter-layer dropout only exists with >= 2 layers (PyTorch warns otherwise)
            dropout=dropout if num_layers > 1 else 0.0,
            bidirectional=bidirectional,
            batch_first=True,
        )
        directions = 2 if bidirectional else 1
        self.head_dropout = nn.Dropout(dropout)
        self.head = nn.Linear(hidden_size * directions, output_size)
        nn.init.normal_(self.head.weight, std=1e-3)
        nn.init.zeros_(self.head.bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """``x``: ``[batch, sequence_length, input_size]`` -> ``[batch, output_size]``."""
        if x.dim() != 3 or x.shape[-1] != self.config["input_size"]:
            raise ValueError(
                f"Expected input [batch, seq_len, {self.config['input_size']}], "
                f"got {tuple(x.shape)}"
            )
        _, state = self.recurrent(x)
        h_n = state[0] if isinstance(state, tuple) else state  # LSTM returns (h_n, c_n)
        last = torch.cat([h_n[-2], h_n[-1]], dim=-1) if self.config["bidirectional"] else h_n[-1]
        return self.head(self.head_dropout(last))


def count_parameters(model: nn.Module) -> dict[str, int]:
    """Total and trainable parameter counts."""
    total = sum(p.numel() for p in model.parameters())
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    return {"total": int(total), "trainable": int(trainable)}


def build_network(model_type: str, input_size: int, arch: dict[str, Any]) -> RecurrentRegressor:
    """``GoldLSTM`` or ``GoldGRU`` from an architecture dict (``ArchConfig.to_dict``)."""
    from gold_forecast.models.deep_learning.gru import GoldGRU
    from gold_forecast.models.deep_learning.lstm import GoldLSTM

    classes = {"lstm": GoldLSTM, "gru": GoldGRU}
    if model_type not in classes:
        raise ValueError(f"Unknown model type {model_type!r}; expected {sorted(classes)}")
    return classes[model_type](
        input_size=input_size,
        hidden_size=int(arch["hidden_size"]),
        num_layers=int(arch["num_layers"]),
        dropout=float(arch["dropout"]),
        bidirectional=bool(arch.get("bidirectional", False)),
        output_size=int(arch.get("output_size", 1)),
    )
