"""``GoldLSTM``: Long Short-Term Memory regressor for XAUUSD H1 windows.

Input sequence ``[batch, L, F]`` -> ``nn.LSTM`` (``batch_first=True``) -> last hidden state
-> linear head -> forecast (scaled return, or scaled close for ``direct_close``).

At each bar the LSTM updates two states: the **cell state** ``c_t`` (long-term memory,
changed additively through the forget gate ``f_t`` and the input gate ``i_t``) and the
**hidden state** ``h_t = o_t * tanh(c_t)`` (what the layer exposes, gated by ``o_t``).
The additive cell path lets gradients flow over many steps. With ``num_layers = 2`` the
second layer reads the first layer's hidden states; dropout is applied between layers.
The forecast uses ``h_L`` of the last layer, i.e. the summary after reading bar T.

Defaults (``configs/deep_learning.yaml``): hidden 64, 2 layers, dropout 0.2,
unidirectional, output size 1 - a starting point, not a tuned optimum.
"""

from __future__ import annotations

from gold_forecast.models.deep_learning.base import RecurrentRegressor


class GoldLSTM(RecurrentRegressor):
    """LSTM sequence-to-one regressor (see module docstring)."""

    cell_type = "lstm"
