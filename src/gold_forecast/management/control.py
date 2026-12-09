"""Start / stop of paper-run bot processes from the management dashboard (DEC-OPS-003).

One bot process per execution timeframe (H1 with its H4 filter, M15 alone - DEC-M15-001,
M30 = Trendline V1 for every ``trendline_v1.symbols`` - DEC-STRAT-008),
each with its own lock, heartbeat and stop request (``runtime.control.timeframe_dir``).

- **Start** runs ``scripts/12_paper_run.py --timeframe <TF> [--send]`` as a detached child
  process whose output goes to ``logs/paper_run_<tf>_<YYYYMMDD>.log``. It is refused while that
  bot is alive (lock / heartbeat, also a fresh heartbeat of a process this machine cannot see),
  while ``management.bot.max_running_bots`` bots already run (one IP for every bot: Binance
  weight limit), when the manifests are missing (DOW-20: never created here) or when Telegram
  is asked for but ``telegram.enabled`` is false.
- **Stop** writes the stop request; the bot finishes its cycle and stops cleanly. A bot started
  by an older version does not read the request (no ``control`` in its heartbeat): it can only
  be force-stopped.
- **Force stop** terminates the process of the live heartbeat (Windows: TerminateProcess;
  POSIX: SIGTERM, which the bot turns into a clean stop, then SIGKILL after a grace period).

The controller never sends Telegram itself, never edits a strategy parameter and never touches
orders; the bot it starts is the same paper run as from the command line.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.management.status import BotStatusReader, pid_alive
from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES, Timeframe, run_manifests
from gold_forecast.runtime.control import (
    CONTROL_PROTOCOL,
    clear_stop_request,
    request_stop,
    stop_request_path,
    timeframe_dir,
)
from gold_forecast.runtime.files import read_json_file
from gold_forecast.runtime.heartbeat import redact
from gold_forecast.runtime.management_settings import ManagementSettings

_TAIL_BYTES = 64 * 1024
_TAIL_LINES = 15
_LINE_CHARS = 300


class BotControlError(Exception):
    """A start / stop refused with an HTTP status and a message for the operator."""

    def __init__(self, status: int, message: str, **extra: Any) -> None:  # noqa: ANN401
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


@dataclass(frozen=True)
class BotTarget:
    """Directories and manifests of the bot of one execution timeframe or strategy."""

    timeframe: Timeframe
    signals_dir: Path
    runtime_dir: Path
    bot_name: str | None = None

    @property
    def name(self) -> str:
        return self.bot_name or self.timeframe.value

    @property
    def needed(self) -> tuple[Timeframe, ...]:
        """Manifests the run needs: none for SWEEP_V1, else (H1, H4) / (M15,) / (M30,)."""
        if self.name == "SWEEP_V1":
            return ()
        return run_manifests(self.timeframe)

    @property
    def log_prefix(self) -> str:
        if self.name == "SWEEP_V1":
            return "sweep_liquidity_v1"
        return f"paper_run_{self.name.lower()}"


def sweep_v1_target(signals_dir: Path, runtime_dir: Path) -> BotTarget:
    """Target layout for Sweep_Liquidity_v1 (scripts/bot_sweep_liquidity_v1.py, DEC-STRAT-009)."""
    return BotTarget(
        timeframe=Timeframe.H4,
        signals_dir=Path(signals_dir) / "sweep_v1",
        runtime_dir=Path(runtime_dir) / "sweep_v1",
        bot_name="SWEEP_V1",
    )


def bot_targets(signals_dir: Path, runtime_dir: Path) -> dict[str, BotTarget]:
    """H1, M15 and M30 targets with the layout of scripts/12_paper_run.py."""
    return {
        tf.value: BotTarget(tf, timeframe_dir(signals_dir, tf), timeframe_dir(runtime_dir, tf))
        for tf in EXECUTION_TIMEFRAMES
    }


@dataclass
class ChildProcess:
    """A bot process started by this dashboard."""

    process: subprocess.Popen
    log_path: Path
    started_at: pd.Timestamp
    send: bool

    def alive(self) -> bool:
        return self.process.poll() is None


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def spawn_process(command: Sequence[str], log_path: Path, cwd: Path) -> subprocess.Popen:
    """Detached child (survives the dashboard on Windows; own session on POSIX)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    with open(log_path, "ab") as handle:
        return subprocess.Popen(  # noqa: S603 - fixed command built by the controller
            list(command),
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            **kwargs,
        )


def terminate_pid(pid: int, *, grace_seconds: float = 10.0) -> None:
    """Windows: TerminateProcess. POSIX: SIGTERM (clean stop of the bot), SIGKILL if needed."""
    if os.name == "nt":
        os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows
        return
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        if pid_alive(pid) is not True:
            return
        time.sleep(0.2)
    if pid_alive(pid) is True:
        os.kill(pid, signal.SIGKILL)


def tail_lines(path: Path | None, lines: int = _TAIL_LINES) -> list[str]:
    """Last lines of a log file, truncated and with secrets redacted."""
    if path is None:
        return []
    try:
        size = path.stat().st_size
        with open(path, "rb") as handle:
            handle.seek(max(0, size - _TAIL_BYTES))
            data = handle.read()
    except OSError:
        return []
    text = data.decode("utf-8", errors="replace").splitlines()
    if size > _TAIL_BYTES and text:
        text = text[1:]  # first line may be cut
    out = []
    for line in text[-lines:]:
        line = line.rstrip("\r")
        out.append(redact(line if len(line) <= _LINE_CHARS else line[:_LINE_CHARS] + " …"))
    return out


class BotController:
    """Start / stop / status of the per-timeframe bots (thread-safe)."""

    def __init__(
        self,
        *,
        targets: Mapping[str, BotTarget],
        readers: Mapping[str, BotStatusReader],
        settings: ManagementSettings,
        project_root: Path,
        manifests_missing: Callable[[BotTarget], list[str]],
        telegram_enabled: Callable[[], bool],
        command: Callable[[BotTarget, bool], list[str]] | None = None,
        spawn: Callable[[Sequence[str], Path, Path], subprocess.Popen] = spawn_process,
        terminate: Callable[[int], None] = terminate_pid,
        pid_check: Callable[[object], bool | None] = pid_alive,
        clock: Callable[[], pd.Timestamp] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.targets = dict(targets)
        self.readers = dict(readers)
        self.settings = settings
        self.project_root = Path(project_root)
        self.log_dir = self.project_root / "logs"
        self.manifests_missing = manifests_missing
        self.telegram_enabled = telegram_enabled
        self._command = command or self.default_command
        self._spawn = spawn
        self._terminate = terminate
        self._pid_check = pid_check
        self._clock = clock or _now
        self._sleep = sleep
        self._lock = threading.RLock()
        self._children: dict[str, ChildProcess] = {}

    def default_command(self, target: BotTarget, send: bool) -> list[str]:
        if target.name == "SWEEP_V1":
            script = self.project_root / "scripts" / "bot_sweep_liquidity_v1.py"
            command = [sys.executable, str(script)]
            return [*command, "--send"] if send else command
        script = self.project_root / "scripts" / "12_paper_run.py"
        command = [sys.executable, str(script), "--timeframe", target.name]
        return [*command, "--send"] if send else command

    # -- helpers ------------------------------------------------------------------------------

    def _target(self, name: str) -> BotTarget:
        key = str(name).upper()
        if key not in self.targets:
            raise BotControlError(404, f"unknown bot {name!r} (H1, M15, M30 or SWEEP_V1)")
        return self.targets[key]

    def _child(self, name: str) -> ChildProcess | None:
        child = self._children.get(name)
        return child if child is not None and child.alive() else None

    def _occupied(self, name: str, status: Mapping[str, Any]) -> bool:
        return bool(
            status.get("process_alive")
            or status.get("heartbeat_elsewhere")
            or self._child(name) is not None
        )

    def _stop_request(self, target: BotTarget) -> str | None:
        try:
            raw = read_json_file(stop_request_path(target.runtime_dir))
        except (OSError, ValueError):
            return None
        if isinstance(raw, dict) and isinstance(raw.get("requested_at"), str):
            return raw["requested_at"]
        return None

    def _log_path(self, target: BotTarget) -> Path | None:
        child = self._children.get(target.name)
        if child is not None:
            return child.log_path
        pattern = "paper_run_*.log" if target.name == "H1" else f"{target.log_prefix}*.log"
        files = [p for p in self.log_dir.glob(pattern) if p.is_file()]
        if target.name == "H1":  # H1 logs carry no timeframe tag (older names)
            others = [t.name.lower() for t in self.targets.values() if t.name != "H1"]
            files = [p for p in files if not any(o in p.name.lower() for o in others)]
        return max(files, key=lambda p: p.stat().st_mtime) if files else None

    # -- views --------------------------------------------------------------------------------

    def statuses(self) -> dict[str, dict[str, Any]]:
        """Status of every target (one read each)."""
        return {name: self.readers[name].read() for name in self.targets}

    def view(
        self, name: str, status: Mapping[str, Any], all_statuses: Mapping[str, Mapping]
    ) -> dict[str, Any]:
        """Control block of one bot for the UI (what can be done now, and why not)."""
        target = self._target(name)
        child = self._child(name)
        occupied = self._occupied(name, status)
        running = [n for n, s in all_statuses.items() if self._occupied(n, s)]
        start_blocker = None
        if status.get("heartbeat_elsewhere"):
            start_blocker = "bot đang chạy ở máy / container khác dùng chung thư mục data"
        elif occupied:
            start_blocker = "bot đang chạy"
        elif len(running) >= self.settings.max_running_bots:
            start_blocker = (
                f"đã có bot {', '.join(running)} đang chạy: tối đa "
                f"{self.settings.max_running_bots} bot cùng lúc (một IP Binance)"
            )
        else:
            missing = self.manifests_missing(target)
            if missing:
                start_blocker = f"thiếu manifest {', '.join(missing)}"
        alive_here = bool(status.get("process_alive"))
        stop_supported = alive_here and status.get("control_protocol") == CONTROL_PROTOCOL
        log_path = self._log_path(target)
        return {
            "can_start": start_blocker is None,
            "start_blocker": start_blocker,
            "can_stop": alive_here or child is not None,
            "stop_supported": bool(stop_supported or (child is not None and not alive_here)),
            "stop_requested_at": self._stop_request(target),
            "stop_timeout_seconds": self.settings.stop_timeout_seconds,
            "started_here": None
            if child is None
            else {
                "pid": child.process.pid,
                "started_at": child.started_at.isoformat(),
                "send": child.send,
            },
            "log_file": None if log_path is None else log_path.name,
            "log_tail": tail_lines(log_path),
            "telegram_enabled": self._telegram_enabled_safe(),
        }

    def _telegram_enabled_safe(self) -> bool | None:
        try:
            return bool(self.telegram_enabled())
        except Exception:  # noqa: BLE001 - config problem shown as "unknown"
            return None

    # -- operations ---------------------------------------------------------------------------

    def start(self, name: str, *, send: bool) -> dict[str, Any]:
        """Start the bot of ``name`` (see the module docstring for the refusals)."""
        if not isinstance(send, bool):
            raise BotControlError(400, "send must be true or false")
        target = self._target(name)
        with self._lock:
            statuses = self.statuses()
            if statuses[target.name].get("heartbeat_elsewhere"):
                raise BotControlError(
                    409,
                    f"bot {target.name} đang chạy ở máy / container khác (heartbeat còn mới): "
                    "tắt nó trước, hoặc chờ heartbeat cũ quá hạn",
                )
            if self._occupied(target.name, statuses[target.name]):
                raise BotControlError(409, f"bot {target.name} đang chạy")
            running = [n for n, s in statuses.items() if self._occupied(n, s)]
            if len(running) >= self.settings.max_running_bots:
                raise BotControlError(
                    409,
                    f"đã có bot {', '.join(running)} đang chạy: tối đa "
                    f"{self.settings.max_running_bots} bot cùng lúc để tránh vượt giới hạn IP "
                    "Binance (management.bot.max_running_bots). Tắt bot đó trước.",
                )
            missing = self.manifests_missing(target)
            if missing:
                flags = " ".join(f"--provision-{tf.lower()} <UTC>" for tf in missing)
                raise BotControlError(
                    409,
                    f"thiếu manifest {', '.join(missing)}: tạo bằng scripts/12_paper_run.py "
                    f"{flags} (DOW-20, mốc cố định)",
                )
            if send and not self._telegram_enabled_safe():
                raise BotControlError(
                    409,
                    "telegram.enabled đang là false trong configs/notify.yaml: bật lên rồi thử "
                    "lại, hoặc bật bot không gửi Telegram",
                )
            clear_stop_request(target.runtime_dir)
            now = self._clock()
            log_path = self.log_dir / f"{target.log_prefix}_{now:%Y%m%d}.log"
            try:
                process = self._spawn(self._command(target, send), log_path, self.project_root)
            except OSError as exc:
                raise BotControlError(500, f"không khởi động được tiến trình bot: {exc}") from exc
            child = ChildProcess(process, log_path, now, send)
            self._children[target.name] = child
        waited = 0.0
        while waited < self.settings.start_check_seconds and child.alive():
            self._sleep(0.25)
            waited += 0.25
        code = child.process.poll()
        if code is not None:
            tail = tail_lines(log_path, 5)
            raise BotControlError(
                500,
                f"bot {target.name} thoát ngay (mã {code}): {tail[-1] if tail else 'xem log'}",
                log_tail=tail,
                log_file=log_path.name,
            )
        return {
            "bot": target.name,
            "started": True,
            "pid": child.process.pid,
            "send": send,
            "log_file": log_path.name,
        }

    def stop(self, name: str, *, force: bool = False) -> dict[str, Any]:
        """Ask the bot to stop (stop request), or terminate it with ``force``."""
        if not isinstance(force, bool):
            raise BotControlError(400, "force must be true or false")
        target = self._target(name)
        with self._lock:
            status = self.readers[target.name].read()
            child = self._child(target.name)
            alive_here = bool(status.get("process_alive"))
            if not alive_here and child is None:
                if status.get("heartbeat_elsewhere"):
                    raise BotControlError(
                        409,
                        "bot này chạy ở máy / container khác (không thấy tiến trình ở đây): "
                        "tắt nó ở nơi đã khởi động",
                    )
                raise BotControlError(409, f"bot {target.name} không chạy")
            if not force:
                supported = status.get("control_protocol") == CONTROL_PROTOCOL or (
                    child is not None and not alive_here
                )
                if not supported:
                    raise BotControlError(
                        409,
                        "bot này được khởi động bằng phiên bản cũ, không đọc lệnh dừng: dùng "
                        "'Buộc dừng'",
                        force_required=True,
                    )
                request_stop(target.runtime_dir, requested_at=self._clock())
                return {"bot": target.name, "stop_requested": True}
            pids: list[int] = []
            pid = status.get("pid")
            if alive_here and isinstance(pid, int) and self._pid_check(pid) is True:
                pids.append(pid)
            if child is not None and child.process.pid not in pids:
                pids.append(child.process.pid)
            if not pids:
                raise BotControlError(409, "không thấy tiến trình bot trên máy này để dừng")
            stopped = []
            for p in pids:
                try:
                    self._terminate(p)
                    stopped.append(p)
                except (OSError, ProcessLookupError):
                    continue
            return {"bot": target.name, "terminated": stopped}

    def shutdown(self, timeout: float = 20.0) -> None:
        """Stop the bots started by this dashboard (container stop): request, then terminate."""
        with self._lock:
            children = {n: c for n, c in self._children.items() if c.alive()}
            for name in children:
                request_stop(self.targets[name].runtime_dir, requested_at=self._clock())
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and any(c.alive() for c in children.values()):
            self._sleep(0.5)
        for child in children.values():
            if child.alive():
                with contextlib.suppress(OSError, ProcessLookupError):
                    self._terminate(child.process.pid)
