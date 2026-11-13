"""GoldGRU: forward shapes, batch sizes, parity with GoldLSTM's interface."""

from __future__ import annotations

import pytest

torch = pytest.importorskip("torch")

from gold_forecast.models.deep_learning.base import build_network, count_parameters  # noqa: E402
from gold_forecast.models.deep_learning.gru import GoldGRU  # noqa: E402
from gold_forecast.models.deep_learning.lstm import GoldLSTM  # noqa: E402


@pytest.mark.parametrize("batch", [1, 3, 128])
@pytest.mark.parametrize("seq_len", [2, 24, 72])
def test_forward_shape_any_batch_and_length(batch: int, seq_len: int) -> None:
    net = GoldGRU(input_size=9, hidden_size=16, num_layers=2, dropout=0.3)
    assert net(torch.randn(batch, seq_len, 9)).shape == (batch, 1)


def test_single_layer_has_no_inter_layer_dropout() -> None:
    net = GoldGRU(input_size=3, hidden_size=4, num_layers=1, dropout=0.5)
    assert net.recurrent.dropout == 0.0  # PyTorch would warn otherwise
    assert net.head_dropout.p == 0.5


def test_gru_has_three_gate_blocks_vs_lstm_four() -> None:
    arch = {"hidden_size": 8, "num_layers": 1, "dropout": 0.0}
    gru, lstm = build_network("gru", 10, arch), build_network("lstm", 10, arch)
    assert isinstance(gru, GoldGRU) and isinstance(lstm, GoldLSTM)
    rec = lambda n: count_parameters(n)["total"] - (8 + 1)  # noqa: E731 - minus the head
    assert rec(gru) * 4 == rec(lstm) * 3


def test_eval_mode_is_deterministic() -> None:
    net = GoldGRU(input_size=5, hidden_size=8, dropout=0.4).eval()
    x = torch.randn(4, 12, 5)
    assert torch.equal(net(x), net(x))
