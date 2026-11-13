"""``GoldGRU``: Gated Recurrent Unit regressor for XAUUSD H1 windows.

Input sequence ``[batch, L, F]`` -> ``nn.GRU`` (``batch_first=True``) -> last hidden state
-> linear head -> forecast. Same data, head and evaluation protocol as ``GoldLSTM`` so the
two are compared fairly.

A GRU keeps a single hidden state ``h_t``. The **update gate** ``z_t`` decides how much of
the previous state is kept vs. replaced by the candidate state, and the **reset gate**
``r_t`` decides how much of the previous state feeds the candidate. There is no separate
cell state, so a GRU layer has 3 gate blocks instead of the LSTM's 4 (about 25% fewer
recurrent weights at the same hidden size). Whether it is faster or more accurate here is
measured, not assumed (see ``docs/deep_learning.md``).

Defaults: hidden 64, 2 layers, dropout 0.2, unidirectional, output size 1.
"""

from __future__ import annotations

from gold_forecast.models.deep_learning.base import RecurrentRegressor


class GoldGRU(RecurrentRegressor):
    """GRU sequence-to-one regressor (see module docstring)."""

    cell_type = "gru"
