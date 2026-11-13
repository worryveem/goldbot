"""GoldLSTM: forward shapes, batch sizes, configuration, unbounded output."""

from __future__ import annotations

import pytest

torch = pytest.importorskip("torch")

from gold_forecast.models.deep_learning.base import build_network, count_parameters  # noqa: E402
from gold_forecast.models.deep_learning.lstm import GoldLSTM  # noqa: E402


@pytest.mark.parametrize("batch", [1, 7, 64])
@pytest.mark.parametrize("seq_len", [5, 24, 48])
def test_forward_shape_any_batch_and_length(batch: int, seq_len: int) -> None:
    net = GoldLSTM(input_size=11, hidden_size=16, num_layers=2, dropout=0.2)
    out = net(torch.randn(batch, seq_len, 11))
    assert out.shape == (batch, 1)


def test_bidirectional_and_multi_output() -> None:
    net = GoldLSTM(input_size=4, hidden_size=8, num_layers=1, bidirectional=True, output_size=3)
    assert net(torch.randn(2, 6, 4)).shape == (2, 3)
    assert net.head.in_features == 16


def test_rejects_wrong_input_shape() -> None:
    net = GoldLSTM(input_size=4, hidden_size=8)
    with pytest.raises(ValueError):
        net(torch.randn(2, 6, 5))
    with pytest.raises(ValueError):
        net(torch.randn(6, 4))


def test_untrained_output_is_near_zero_and_unbounded_head() -> None:
    torch.manual_seed(0)
    net = GoldLSTM(input_size=4, hidden_size=8).eval()
    out = net(torch.randn(32, 10, 4))
    assert out.abs().max() < 0.05  # starts near the naive forecast (scaled return 0)
    assert isinstance(net.head, torch.nn.Linear)  # no bounded activation on the output
    with torch.no_grad():
        net.head.bias.fill_(1e6)
    assert net(torch.randn(1, 10, 4)).item() > 1e5


def test_build_network_and_parameter_count() -> None:
    net = build_network("lstm", 10, {"hidden_size": 8, "num_layers": 1, "dropout": 0.0})
    assert isinstance(net, GoldLSTM) and net.config["cell_type"] == "lstm"
    # LSTM: 4 gates * (in*h + h*h + 2h) + head (h + 1)
    expected = 4 * (10 * 8 + 8 * 8 + 2 * 8) + 8 + 1
    assert count_parameters(net) == {"total": expected, "trainable": expected}
    with pytest.raises(ValueError):
        build_network("transformer", 10, {"hidden_size": 8, "num_layers": 1, "dropout": 0.0})
