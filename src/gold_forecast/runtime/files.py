"""Small file primitives shared by the bot and the management dashboard.

- ``atomic_write_json``: temporary file in the same directory, flushed, ``os.replace``; a
  reader never sees a half-written file. On Windows ``os.replace`` fails while another
  process has the target open, so the replace is retried briefly.
- ``read_json_file``: read + parse with the same short retry (NaN / Infinity refused).
- ``InterProcessLock``: blocking exclusive OS lock with a timeout (one registry writer at a
  time, across threads and processes). Released by the OS when the process dies.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_RETRIES = 25
_RETRY_SLEEP = 0.02


def _refuse_constant(name: str) -> float:
    raise ValueError(f"{name} is not a valid JSON value here")


def atomic_write_json(path: str | Path, payload: Any) -> None:  # noqa: ANN401
    """Write ``payload`` as JSON atomically (never a partial file)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False, allow_nan=False, ensure_ascii=False)
    fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(_RETRIES):
            try:
                os.replace(tmp, target)
                break
            except PermissionError:
                if attempt == _RETRIES - 1:
                    raise
                time.sleep(_RETRY_SLEEP)
    finally:
        Path(tmp).unlink(missing_ok=True)


def read_json_file(path: str | Path) -> Any | None:  # noqa: ANN401
    """Parsed JSON of ``path``; ``None`` when the file does not exist.

    Raises ``ValueError`` on invalid JSON and ``OSError`` when the file stays unreadable."""
    target = Path(path)
    for attempt in range(_RETRIES):
        try:
            text = target.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return None
        except PermissionError:
            if attempt == _RETRIES - 1:
                raise
            time.sleep(_RETRY_SLEEP)
    return json.loads(text, parse_constant=_refuse_constant)


class LockTimeoutError(TimeoutError):
    """The inter-process lock stayed held for longer than the timeout."""


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


class InterProcessLock:
    """Exclusive lock on ``path`` (created when missing), shared by threads and processes."""

    _thread_locks: dict[str, threading.Lock] = {}
    _guard = threading.Lock()

    def __init__(self, path: str | Path, *, timeout: float = 10.0) -> None:
        self.path = Path(path)
        self.timeout = timeout
        self._fd: int | None = None
        key = str(self.path.resolve())
        with self._guard:
            self._thread_lock = self._thread_locks.setdefault(key, threading.Lock())

    def __enter__(self) -> InterProcessLock:
        if not self._thread_lock.acquire(timeout=self.timeout):
            raise LockTimeoutError(f"{self.path} is held by another thread")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
            deadline = time.monotonic() + self.timeout
            while not _try_lock(fd):
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise LockTimeoutError(f"{self.path} is held by another process")
                time.sleep(0.05)
            self._fd = fd
        except BaseException:
            self._thread_lock.release()
            raise
        return self

    def __exit__(self, *exc_info: object) -> None:
        try:
            if self._fd is not None:
                try:
                    _unlock(self._fd)
                finally:
                    os.close(self._fd)
                    self._fd = None
        finally:
            self._thread_lock.release()


def probe_lock(path: str | Path) -> str:
    """State of an OS lock held by another process: ``held``, ``free`` or ``unknown``.

    Never creates the file. When free, the lock is taken and released immediately (a bot
    starting in that same instant would fail loudly with its own lock error and can simply be
    started again); when held, the attempt fails without any effect on the holder."""
    target = Path(path)
    try:
        fd = os.open(target, os.O_RDWR)
    except FileNotFoundError:
        return "free"
    except OSError:
        return "unknown"
    try:
        if not _try_lock(fd):
            return "held"
        try:
            _unlock(fd)
        except OSError:
            return "unknown"
        return "free"
    finally:
        os.close(fd)
