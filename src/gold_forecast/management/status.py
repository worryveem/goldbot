"""Real state of the bot process, for the management dashboard (never simulated).

Evidence, strongest first:

1. ``RunnerLock`` (``<signals_dir>/paper_run.lock``): an OS lock held only while a paper-run
   process is alive (the OS drops it when the process dies) - ``probe_lock``;
2. the heartbeat ``<runtime_dir>/bot_status.json`` written by the bot each cycle (pid, start,
   per-symbol cycle state) plus a PID liveness check;
3. for a bot started before the heartbeat existed ("legacy" process), its log file
   (``management.bot.legacy_log_glob``): start line ``Paper run <SYMBOL>; Telegram ON|OFF`` and
   ``Cycle {...}`` lines, read incrementally.

State: ``RUNNING`` (process alive and cycling), ``ERROR`` (alive but no cycle within
``heartbeat_stale_seconds``, every active symbol failing ``error_after_failed_cycles`` times,
or the last run ended with an error), ``STOPPED`` (no process).
"""

from __future__ import annotations

import glob
import json
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.runtime.control import CONTROL_PROTOCOL
from gold_forecast.runtime.files import probe_lock, read_json_file
from gold_forecast.runtime.heartbeat import STATUS_FILE, STATUS_SCHEMA
from gold_forecast.runtime.management_settings import ManagementSettings

RUNNING = "RUNNING"
STOPPED = "STOPPED"
ERROR = "ERROR"
LOCK_FILE = "paper_run.lock"

_LINE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) \| (\w+)\s*\| ([\w.]+) \| (.*)$")
_START = re.compile(r"^Paper run (\S+); Telegram (ON|OFF)$")
_FAILED = {"DATA_UNAVAILABLE", "STORE_ERROR"}
_MAX_TAIL = 2 * 1024 * 1024


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def _ts(value: object) -> pd.Timestamp | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if ts is pd.NaT or ts.tzinfo is None:
        return None
    return ts.tz_convert("UTC")


def _iso(ts: pd.Timestamp | None) -> str | None:
    return None if ts is None else ts.isoformat()


def pid_alive(pid: object) -> bool | None:
    """True / False when the OS can tell, ``None`` when it cannot.

    Windows: ``OpenProcess`` + ``GetExitCodeProcess`` (never ``os.kill``, which would
    terminate the process there). POSIX: signal 0."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            error = ctypes.get_last_error()
            return False if error == 87 else None  # ERROR_INVALID_PARAMETER = no such pid
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


@dataclass
class LegacyLogState:
    """What the newest paper-run log tells about the last run (no prices kept)."""

    path: str | None = None
    symbol: str | None = None
    telegram_on: bool | None = None
    started_at: pd.Timestamp | None = None
    last_line_at: pd.Timestamp | None = None
    last_cycle_at: pd.Timestamp | None = None
    last_cycle_status: str | None = None
    last_cycle_reasons: list[str] = field(default_factory=list)
    last_market_data_at: pd.Timestamp | None = None
    last_h1_close: pd.Timestamp | None = None
    consecutive_failures: int = 0
    cycles: int = 0
    ended: str | None = None  # "stopped" | "error" after the last start line
    last_error: str | None = None


class LegacyLogTracker:
    """Incremental reader of the newest file matching ``pattern`` (thread-safe)."""

    def __init__(
        self, pattern: str, *, root: Path, exclude: str | tuple[str, ...] | None = None
    ) -> None:
        self.pattern = str(root / pattern)
        names = (exclude,) if isinstance(exclude, str) else tuple(exclude or ())
        self.exclude = tuple(n.lower() for n in names if n)
        self._lock = threading.Lock()
        self._path: str | None = None
        self._offset = 0
        self._rest = b""
        self.state = LegacyLogState()

    def _newest(self) -> str | None:
        files = [
            p
            for p in glob.glob(self.pattern)
            if os.path.isfile(p) and not any(n in os.path.basename(p).lower() for n in self.exclude)
        ]
        return max(files, key=os.path.getmtime) if files else None

    def poll(self) -> LegacyLogState:
        """Read what was appended since the last poll and return the current state."""
        with self._lock:
            path = self._newest()
            if path is None:
                self._path, self._offset, self._rest = None, 0, b""
                self.state = LegacyLogState()
                return self.state
            try:
                size = os.path.getsize(path)
            except OSError:
                return self.state
            if path != self._path or size < self._offset:
                self._path, self._rest = path, b""
                self._offset = max(0, size - _MAX_TAIL)
                self.state = LegacyLogState(path=path)
            try:
                with open(path, "rb") as handle:
                    handle.seek(self._offset)
                    chunk = handle.read(size - self._offset)
            except OSError:
                return self.state
            self._offset += len(chunk)
            data = self._rest + chunk
            lines = data.split(b"\n")
            self._rest = lines.pop()  # partial last line, completed by a later poll
            for raw in lines:
                self._consume(raw.decode("utf-8", errors="replace").rstrip("\r"))
            return self.state

    def _consume(self, line: str) -> None:
        s = self.state
        match = _LINE.match(line)
        if match is None:
            if line.startswith("Traceback"):
                s.ended = "error"
                s.last_error = "Traceback (see log)"
            return
        ts = _ts(match.group(1))
        level, logger, message = match.group(2), match.group(3), match.group(4)
        s.last_line_at = ts
        start = _START.match(message) if logger == "paper_run" else None
        if start is not None:
            path = s.path
            self.state = s = LegacyLogState(path=path)
            s.symbol, s.telegram_on, s.started_at, s.last_line_at = (
                start.group(1),
                start.group(2) == "ON",
                ts,
                ts,
            )
            return
        if logger == "paper_run" and message.startswith("Cycle {"):
            try:
                report = json.loads(message[len("Cycle ") :])
            except ValueError:
                return
            status = report.get("status")
            s.cycles += 1
            s.last_cycle_at = ts
            s.last_cycle_status = status if isinstance(status, str) else None
            reasons = report.get("reasons")
            s.last_cycle_reasons = [str(r) for r in reasons] if isinstance(reasons, list) else []
            if status != "DATA_UNAVAILABLE":
                s.last_market_data_at = ts
            s.consecutive_failures = s.consecutive_failures + 1 if status in _FAILED else 0
            h1 = _ts(report.get("last_h1_close"))
            if h1 is not None:
                s.last_h1_close = h1
            return
        if logger == "paper_run" and message == "Stopped by operator":
            s.ended = "stopped"
        elif level in {"ERROR", "CRITICAL"}:
            s.ended = "error"
            s.last_error = message[:300]


class BotStatusReader:
    """Combines lock, heartbeat, PID and legacy log into one status document."""

    def __init__(
        self,
        *,
        signals_dir: Path,
        runtime_dir: Path,
        settings: ManagementSettings,
        log_tracker: LegacyLogTracker | None,
        clock: Callable[[], pd.Timestamp] | None = None,
        lock_probe: Callable[[Path], str] = probe_lock,
        pid_check: Callable[[object], bool | None] = pid_alive,
    ) -> None:
        self.lock_path = Path(signals_dir) / LOCK_FILE
        self.heartbeat_path = Path(runtime_dir) / STATUS_FILE
        self.settings = settings
        self.log_tracker = log_tracker
        self._clock = clock or _now
        self._probe = lock_probe
        self._pid_check = pid_check

    def read_heartbeat(self) -> tuple[dict[str, Any] | None, str | None]:
        """(heartbeat, problem) - an unreadable / foreign file is reported, not trusted."""
        try:
            raw = read_json_file(self.heartbeat_path)
        except (OSError, ValueError) as exc:
            return None, f"heartbeat unreadable ({type(exc).__name__})"
        if raw is None:
            return None, None
        if not isinstance(raw, dict) or raw.get("schema") != STATUS_SCHEMA:
            return None, "heartbeat has an unknown format"
        return raw, None

    def read(self) -> dict[str, Any]:
        """Current status (JSON-safe)."""
        now = self._clock()
        stale = pd.Timedelta(seconds=self.settings.heartbeat_stale_seconds)
        messages: list[str] = []
        heartbeat, problem = self.read_heartbeat()
        if problem:
            messages.append(problem)
        hb_at = _ts(heartbeat.get("heartbeat_at")) if heartbeat else None
        hb_alive = None
        if heartbeat and not heartbeat.get("stopped"):
            hb_alive = self._pid_check(heartbeat.get("pid"))
        hb_fresh = hb_at is not None and now - hb_at <= stale
        if heartbeat and not heartbeat.get("stopped") and hb_alive and hb_fresh:
            lock = "held"  # live heartbeat of a live pid: no probe needed
        else:
            lock = self._probe(self.lock_path)
        legacy = self.log_tracker.poll() if self.log_tracker is not None else LegacyLogState()

        out: dict[str, Any] = {
            "checked_at": _iso(now),
            "lock": lock,
            "state": STOPPED,
            "mode": None,
            "pid": None,
            "started_at": None,
            "uptime_seconds": None,
            "last_heartbeat": None,
            "heartbeat_age_seconds": None,
            "last_market_data_at": None,
            "sending_enabled": None,
            "hot_reload_active": False,
            "registry_revision": None,
            "registry_error": None,
            "symbols": {},
            "messages": messages,
            # DEC-OPS-003: what the start / stop buttons need
            "process_alive": False,
            "heartbeat_elsewhere": False,
            "control_protocol": None,
            "timeframe": None,
            "stop_reason": None,
        }
        alive_by_hb = bool(heartbeat) and not heartbeat.get("stopped") and hb_alive is not False
        if lock == "held" and alive_by_hb or (lock == "unknown" and hb_alive):
            self._from_heartbeat(out, heartbeat, now, stale)
            out["process_alive"] = True
        elif lock == "held":
            self._from_legacy(out, legacy, now, stale)
            out["process_alive"] = True
        elif lock == "unknown":
            out["state"] = ERROR
            out["process_alive"] = True  # cannot tell: never start a second bot on top of it
            messages.append("bot lock could not be checked and no live heartbeat was found")
        else:
            self._stopped(out, heartbeat, legacy)
            if heartbeat and not heartbeat.get("stopped") and hb_fresh:
                # e.g. a bot on the host seen from the container (shared data dir, other PIDs)
                out["heartbeat_elsewhere"] = True
                out["pid"] = heartbeat.get("pid")
                out["last_heartbeat"] = _iso(hb_at)
                messages.append(
                    "heartbeat is still fresh but its process is not visible here: a bot may be "
                    "running on another machine / container sharing this data folder"
                )
        if heartbeat:
            out["timeframe"] = heartbeat.get("timeframe")
            if out["process_alive"]:
                out["control_protocol"] = heartbeat.get("control")
        return out

    # -- branches -----------------------------------------------------------------------------

    def _activity(
        self,
        out: dict[str, Any],
        last_activity: pd.Timestamp | None,
        failing: bool,
        now: pd.Timestamp,
        stale: pd.Timedelta,
    ) -> None:
        if last_activity is None:
            out["state"] = RUNNING
            out["messages"].append("process holds the bot lock but no cycle has been seen yet")
        elif now - last_activity > stale:
            out["state"] = ERROR
            age = int((now - last_activity).total_seconds())
            out["messages"].append(f"process alive but no cycle for {age} s (hung?)")
        elif failing:
            out["state"] = ERROR
            out["messages"].append(
                f"every active symbol failed {self.settings.error_after_failed_cycles}+ "
                "consecutive cycles (market data / store)"
            )
        else:
            out["state"] = RUNNING

    def _from_heartbeat(
        self, out: dict[str, Any], hb: dict[str, Any], now: pd.Timestamp, stale: pd.Timedelta
    ) -> None:
        started = _ts(hb.get("started_at"))
        hb_at = _ts(hb.get("heartbeat_at"))
        symbols = hb.get("symbols") if isinstance(hb.get("symbols"), dict) else {}
        market = [
            _ts(v.get("last_market_data_at")) for v in symbols.values() if isinstance(v, dict)
        ]
        market = [m for m in market if m is not None]
        running = [
            v for v in symbols.values() if isinstance(v, dict) and v.get("state") == "RUNNING"
        ]
        limit = self.settings.error_after_failed_cycles
        failing = bool(running) and all(
            int(v.get("consecutive_failures") or 0) >= limit for v in running
        )
        out.update(
            mode=hb.get("mode"),
            pid=hb.get("pid"),
            started_at=_iso(started),
            uptime_seconds=None if started is None else int((now - started).total_seconds()),
            last_heartbeat=_iso(hb_at),
            heartbeat_age_seconds=None if hb_at is None else int((now - hb_at).total_seconds()),
            last_market_data_at=_iso(max(market)) if market else None,
            sending_enabled=bool(hb.get("sending_enabled")),
            hot_reload_active=hb.get("mode") == "supervisor",
            registry_revision=hb.get("registry_revision"),
            registry_error=hb.get("registry_error"),
            symbols={k: v for k, v in symbols.items() if isinstance(v, dict)},
        )
        if hb.get("registry_error"):
            out["messages"].append(f"bot refused the registry: {hb.get('registry_error')}")
        self._activity(out, hb_at, failing, now, stale)

    def _from_legacy(
        self, out: dict[str, Any], lg: LegacyLogState, now: pd.Timestamp, stale: pd.Timedelta
    ) -> None:
        out["mode"] = "legacy"
        out["messages"].append(
            "bot started before the heartbeat existed: status read from its log; symbol "
            "changes apply only after a restart with management.bot.apply_registry: true"
        )
        if lg.started_at is None:
            out["messages"].append("no paper-run log with a start line was found")
        out.update(
            started_at=_iso(lg.started_at),
            uptime_seconds=None
            if lg.started_at is None
            else int((now - lg.started_at).total_seconds()),
            last_heartbeat=_iso(lg.last_cycle_at),
            heartbeat_age_seconds=None
            if lg.last_cycle_at is None
            else int((now - lg.last_cycle_at).total_seconds()),
            last_market_data_at=_iso(lg.last_market_data_at),
            sending_enabled=lg.telegram_on,
            log_file=None if lg.path is None else os.path.basename(lg.path),
        )
        if lg.symbol:
            out["symbols"] = {
                lg.symbol: {
                    "symbol": lg.symbol,
                    "state": "RUNNING",
                    "last_cycle_at": _iso(lg.last_cycle_at),
                    "last_cycle_status": lg.last_cycle_status,
                    "last_cycle_reasons": lg.last_cycle_reasons,
                    "last_market_data_at": _iso(lg.last_market_data_at),
                    "last_h1_close": _iso(lg.last_h1_close),
                    "consecutive_failures": lg.consecutive_failures,
                    "cycles": lg.cycles,
                    "error": None,
                }
            }
        failing = lg.consecutive_failures >= self.settings.error_after_failed_cycles
        self._activity(out, lg.last_cycle_at or lg.started_at, failing, now, stale)

    def _stopped(self, out: dict[str, Any], hb: dict[str, Any] | None, lg: LegacyLogState) -> None:
        hb_time = _ts(hb.get("heartbeat_at")) if hb else None
        legacy_time = lg.last_line_at
        use_hb = hb is not None and (legacy_time is None or (hb_time and hb_time >= legacy_time))
        if use_hb:
            reason = hb.get("stop_reason")
            out["last_heartbeat"] = _iso(hb_time)
            out["stop_reason"] = reason
            if isinstance(reason, str) and reason.startswith("error"):
                out["state"] = ERROR
                out["messages"].append(f"last run ended with {reason}")
            elif not hb.get("stopped"):
                out["messages"].append("last run ended without a clean stop record")
        elif lg.started_at is not None:
            out["last_heartbeat"] = _iso(lg.last_cycle_at)
            if lg.ended == "error":
                out["state"] = ERROR
                out["messages"].append(f"last run ended with an error: {lg.last_error}")
        out["messages"].append("no paper-run process holds the bot lock")


def read_sweep_v1_status(
    *,
    signals_dir: Path,
    runtime_dir: Path,
    stale_seconds: int = 300,
    clock: Callable[[], pd.Timestamp] | None = None,
) -> dict[str, Any]:
    """Read live heartbeat and ledger state of ``Sweep_Liquidity_v1`` (DEC-STRAT-009)."""
    now = (clock or _now)()
    hb_path = Path(runtime_dir) / "sweep_v1" / STATUS_FILE
    ledger_path = Path(signals_dir) / "sweep_v1" / "ledger.json"

    hb: dict[str, Any] | None = None
    messages: list[str] = []
    try:
        raw = read_json_file(hb_path)
        if isinstance(raw, dict):
            hb = raw
    except (OSError, ValueError) as exc:
        messages.append(f"sweep_v1 heartbeat unreadable ({type(exc).__name__})")

    active_signals = 0
    decided_signals = 0
    try:
        ledger = read_json_file(ledger_path)
        if isinstance(ledger, dict):
            if isinstance(ledger.get("active"), dict):
                active_signals = len(ledger["active"])
            if isinstance(ledger.get("decided"), dict):
                decided_signals = len(ledger["decided"])
    except (OSError, ValueError):
        pass

    rule_version = str((hb or {}).get("rule_version") or "SLV1-1.0")
    params_hash = (hb or {}).get("params_hash")
    timeframe = str((hb or {}).get("timeframe") or "H4")
    updated_at = _ts((hb or {}).get("updated_at"))
    started_at = _ts((hb or {}).get("started_at"))
    stopped = bool((hb or {}).get("stopped"))
    age_s = (now - updated_at).total_seconds() if updated_at is not None else None
    fresh = age_s is not None and age_s <= stale_seconds

    raw_symbols = (hb or {}).get("symbols")
    sym_list = raw_symbols if isinstance(raw_symbols, list) else []
    symbols_map: dict[str, dict[str, Any]] = {}
    last_bar_close: str | None = None
    err_count = 0
    active_count = 0
    updated_iso = _iso(updated_at)
    for item in sym_list:
        if not isinstance(item, dict) or not item.get("symbol"):
            continue
        sym = str(item["symbol"])
        st = str(item.get("status") or "OK")
        if st == "PAUSED":
            sym_state = "PAUSED"
        elif st == "ERROR":
            sym_state = "ERROR"
            err_count += 1
            active_count += 1
        else:
            sym_state = RUNNING
            active_count += 1
        bar_close = item.get("last_bar_close")
        if isinstance(bar_close, str) and (last_bar_close is None or bar_close > last_bar_close):
            last_bar_close = bar_close
        symbols_map[sym] = {
            "symbol": sym,
            "state": sym_state,
            "status": st,
            "last_cycle_status": st,
            "last_cycle_at": updated_iso,
            "last_market_data_at": updated_iso if sym_state == RUNNING else None,
            "last_bar_close": bar_close,
            "signal_id": item.get("signal_id"),
            "detail": item.get("detail"),
            "error": item.get("detail") if sym_state == "ERROR" else None,
        }

    process_alive = bool(hb is not None and not stopped and fresh)
    if process_alive:
        if active_count > 0 and err_count == active_count:
            state = ERROR
            messages.append("every Sweep_Liquidity_v1 symbol returned ERROR in the last cycle")
        else:
            state = RUNNING
    elif hb is not None and not stopped and age_s is not None:
        state = ERROR
        messages.append(f"heartbeat stale ({int(age_s)}s old); container may be stopped")
    else:
        state = STOPPED

    uptime_seconds = (
        max(0, int((now - started_at).total_seconds()))
        if process_alive and started_at is not None
        else None
    )
    registry_error = (hb or {}).get("registry_error")
    if registry_error:
        messages.append(f"registry error: {registry_error}")

    return {
        "bot": "SWEEP_V1",
        "display_name": "Sweep_Liquidity_v1",
        "version": f"Sweep_Liquidity_v1 ({rule_version})",
        "rule_version": rule_version,
        "params_hash": params_hash,
        "timeframe": timeframe,
        "checked_at": _iso(now),
        "lock": "free",
        "state": state,
        "process_alive": process_alive,
        "heartbeat_elsewhere": False,
        "control_protocol": CONTROL_PROTOCOL if process_alive else None,
        "pid": (hb or {}).get("pid"),
        "started_at": _iso(started_at),
        "uptime_seconds": uptime_seconds,
        "last_heartbeat": updated_iso,
        "heartbeat_age_seconds": None if age_s is None else round(age_s, 1),
        "last_market_data_at": updated_iso if process_alive and state == RUNNING else None,
        "cycle": (hb or {}).get("cycle"),
        "sending_enabled": (hb or {}).get("telegram_enabled"),
        "hot_reload_active": bool((hb or {}).get("hot_reload_active", False)),
        "registry_revision": (hb or {}).get("registry_revision"),
        "registry_error": registry_error,
        "feed_mode": (hb or {}).get("feed_mode") or "rest",
        "ws_stats": (hb or {}).get("ws_stats"),
        "last_h4_close": last_bar_close,
        "active_signals": active_signals,
        "decided_signals": decided_signals,
        "symbols": symbols_map,
        "messages": messages,
        "stop_reason": None,
    }


class SweepV1StatusReader:
    """BotStatusReader-compatible reader for ``Sweep_Liquidity_v1`` (DEC-STRAT-009)."""

    def __init__(
        self,
        *,
        signals_dir: Path,
        runtime_dir: Path,
        stale_seconds: int = 300,
        clock: Callable[[], pd.Timestamp] | None = None,
        lock_probe: Callable[[Path], str] = probe_lock,
        pid_check: Callable[[object], bool | None] = pid_alive,
    ) -> None:
        self.signals_dir = Path(signals_dir)
        self.runtime_dir = Path(runtime_dir)
        self.lock_path = self.signals_dir / "bot.lock"
        self.stale_seconds = stale_seconds
        self._clock = clock or _now
        self._probe = lock_probe
        self._pid_check = pid_check

    def read(self) -> dict[str, Any]:
        status = read_sweep_v1_status(
            signals_dir=self.signals_dir.parent,
            runtime_dir=self.runtime_dir.parent,
            stale_seconds=self.stale_seconds,
            clock=self._clock,
        )
        hb_pid = status.get("pid")
        hb_alive = (
            self._pid_check(hb_pid)
            if hb_pid and hb_pid != os.getpid() and status.get("state") != STOPPED
            else False
        )
        lock = self._probe(self.lock_path)
        status["lock"] = lock
        if lock == "held":
            status["process_alive"] = True
            status["control_protocol"] = CONTROL_PROTOCOL
            if status["state"] == STOPPED:
                status["state"] = RUNNING
        elif status["process_alive"] and hb_alive is True:
            status["process_alive"] = True
            status["control_protocol"] = CONTROL_PROTOCOL
        elif status["process_alive"]:
            # Heartbeat is fresh on shared volume, but lock is free and PID is not ours
            status["process_alive"] = False
            status["heartbeat_elsewhere"] = True
            status["control_protocol"] = None
            status["messages"].append(
                "heartbeat còn mới nhưng không thấy tiến trình ở container này"
            )
        else:
            status["process_alive"] = False
            status["control_protocol"] = None
        return status
