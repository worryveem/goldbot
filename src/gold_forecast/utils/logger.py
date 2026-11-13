"""Centralised logging setup.

Provides ``get_logger`` so every module and script logs with the same format
(UTC timestamps, level, module name), and ``log_duration`` to time pipeline steps.

Library modules use ``logging.getLogger(__name__)``; scripts call
``get_logger("gold_forecast", level)`` once so that all package loggers propagate
to a single configured handler.
"""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager

_LOG_FORMAT = "%(asctime)sZ | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


def get_logger(name: str, level: str | int = "INFO") -> logging.Logger:
    """Return a logger writing to stderr with UTC timestamps.

    Calling it several times with the same name does not add duplicate handlers.
    """
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)
        formatter.converter = time.gmtime  # log in UTC
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(level)
    return logger


@contextmanager
def log_duration(logger: logging.Logger, label: str) -> Iterator[None]:
    """Log how long the wrapped block took, also when it raises."""
    started = time.perf_counter()
    try:
        yield
    finally:
        logger.info("%s finished in %.2f s", label, time.perf_counter() - started)
