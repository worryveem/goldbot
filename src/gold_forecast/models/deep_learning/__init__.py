"""LSTM / GRU forecasting (PyTorch, optional ``dl`` extra).

Torch-free modules (importable with the base dependencies): ``settings``, ``dataset``
(sequence windows, scaling) and ``checkpoints`` (torch imported lazily). ``lstm``, ``gru``,
``base``, ``trainer``, ``tuning``, ``pipeline`` and ``inference`` need ``torch``
(``pip install -e .[dl]``).
"""
