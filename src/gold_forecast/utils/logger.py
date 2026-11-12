"""Centralised logging setup.

Provides ``get_logger`` so every module and script logs with the same format
(UTC timestamps, level, module name).
"""

from __future__ import annotations

import logging
import sys
import time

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
