"""Bot process control files (DEC-OPS-003): per-timeframe directories and the stop request.

The management dashboard asks a paper-run process to stop by writing
``<runtime dir>/stop_request.json``. The bot polls that file between cycles and while it
waits for the next cycle, deletes it and stops cleanly with the heartbeat ``stop_reason``
``"stopped by dashboard"``. A normal stop sends no OS signal to the process, so it behaves
the same on Windows and in a Linux container. A bot clears any old request when it starts,
so a stale file never stops a new run.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from gold_forecast.market_data.models import Timeframe
from gold_forecast.runtime.files import atomic_write_json

STOP_REQUEST_FILE = "stop_request.json"
# Advertised in the heartbeat by bots that honour the stop request (older bots do not).
CONTROL_PROTOCOL = "stop_request/1"
STOPPED_BY_DASHBOARD = "stopped by dashboard"


def timeframe_dir(root: str | Path, timeframe: Timeframe) -> Path:
    """``root`` for H1 (unchanged layout); ``root/<tf>`` for any other execution timeframe
    (M15: own ledger, lock, deliveries, heartbeat and stop request - DEC-M15-001)."""
    root = Path(root)
    return root if timeframe is Timeframe.H1 else root / timeframe.value.lower()


def stop_request_path(directory: str | Path) -> Path:
    return Path(directory) / STOP_REQUEST_FILE


def request_stop(
    directory: str | Path, *, requested_at: pd.Timestamp, by: str = "dashboard"
) -> Path:
    """Write the stop request (atomic); returns its path."""
    path = stop_request_path(directory)
    atomic_write_json(path, {"requested_at": requested_at.isoformat(), "by": by})
    return path


def stop_requested(directory: str | Path) -> bool:
    return stop_request_path(directory).is_file()


def clear_stop_request(directory: str | Path) -> bool:
    """Delete the request; True when one existed."""
    path = stop_request_path(directory)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def wait_or_stop(
    seconds: float,
    directory: str | Path,
    *,
    step: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Wait ``seconds``; return True as soon as a stop request appears (False on timeout)."""
    deadline = clock() + max(0.0, float(seconds))
    while True:
        if stop_requested(directory):
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            return False
        sleep(min(step, remaining))
