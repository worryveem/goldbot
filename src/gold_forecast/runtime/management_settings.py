"""Settings of the bot management layer (``configs/management.yaml``, DEC-OPS-002).

Operational values only (server binding, registry limits, heartbeat thresholds); no strategy
parameter is read or written here (ENG-14, ENG-15).
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gold_forecast.config import CONFIG_DIR, load_yaml

MANAGEMENT_CONFIG_PATH: Path = CONFIG_DIR / "management.yaml"


class ManagementConfigError(ValueError):
    """``configs/management.yaml`` is missing a value or holds an invalid one."""


def _number(section: dict[str, Any], key: str, *, minimum: float, integer: bool = False) -> Any:  # noqa: ANN401
    value = section.get(key)
    kinds = (int,) if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, kinds) or value < minimum:
        kind = "an integer" if integer else "a number"
        raise ManagementConfigError(f"management.{key} must be {kind} >= {minimum}")
    return value


def _bots(value: Any) -> tuple[str, ...]:  # noqa: ANN401
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ManagementConfigError("management.ui.bots must be a list such as [M15]")
    return tuple(dict.fromkeys(v.strip().upper() for v in value))


def is_loopback_host(host: str) -> bool:
    """True for ``localhost`` and loopback IP literals (the dashboard has no login)."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class ManagementSettings:
    """Validated ``management`` section."""

    host: str = "127.0.0.1"
    port: int = 8765
    max_body_bytes: int = 16384
    max_symbols: int = 10
    note_max_length: int = 200
    apply_registry: bool = False
    heartbeat_stale_seconds: float = 120.0
    error_after_failed_cycles: int = 3
    worker_retry_seconds: float = 300.0
    legacy_log_glob: str = "logs/paper_run_*.log"
    refresh_seconds: float = 5.0
    # DEC-OPS-003: start / stop from the dashboard
    max_running_bots: int = 1
    stop_timeout_seconds: float = 60.0
    start_check_seconds: float = 3.0
    # Inside the bot_trade container only (GOLDBOT_CONTAINER=1): the server binds the
    # container interface; the port is published on the host loopback by docker-compose.
    container: bool = False
    # Bots shown (and startable) on the dashboard; the others keep their code but stay hidden
    # (owner 2026-12-05: M15 only for now, H1 / H4 later).
    visible_bots: tuple[str, ...] = ("M15",)
    catalog_cache_seconds: float = 1800.0

    def __post_init__(self) -> None:
        if not is_loopback_host(self.host) and not self.container:
            raise ManagementConfigError(
                f"management.server.host {self.host!r} is not a loopback address: the "
                "dashboard has no login and must not be exposed"
            )
        if not 1 <= self.port <= 65535:
            raise ManagementConfigError("management.server.port must be in [1, 65535]")
        if not isinstance(self.apply_registry, bool):
            raise ManagementConfigError("management.bot.apply_registry must be true or false")
        if isinstance(self.max_running_bots, bool) or not (
            isinstance(self.max_running_bots, int) and self.max_running_bots >= 1
        ):
            raise ManagementConfigError("management.bot.max_running_bots must be an integer >= 1")
        if (
            not isinstance(self.visible_bots, tuple)
            or not self.visible_bots
            or not set(self.visible_bots) <= {"H1", "M15", "M30", "SWEEP_V1"}
        ):
            raise ManagementConfigError(
                "management.ui.bots must be a non-empty list of H1 / M15 / M30 / SWEEP_V1"
            )
        if not self.legacy_log_glob or Path(self.legacy_log_glob).is_absolute():
            raise ManagementConfigError("management.bot.legacy_log_glob must be a relative glob")

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> ManagementSettings:
        """Build from the loaded YAML (the whole file or its ``management`` section)."""
        root = config.get("management", config)
        if not isinstance(root, dict):
            raise ManagementConfigError("management section must be a mapping")
        server = root.get("server") or {}
        registry = root.get("registry") or {}
        bot = root.get("bot") or {}
        ui = root.get("ui") or {}
        for name, section in (("server", server), ("registry", registry), ("bot", bot)):
            if not isinstance(section, dict):
                raise ManagementConfigError(f"management.{name} must be a mapping")
        host = server.get("host", "127.0.0.1")
        if not isinstance(host, str):
            raise ManagementConfigError("management.server.host must be a string")
        return cls(
            host=host,
            port=_number(server, "port", minimum=1, integer=True),
            max_body_bytes=_number(server, "max_body_bytes", minimum=1024, integer=True),
            max_symbols=_number(registry, "max_symbols", minimum=1, integer=True),
            note_max_length=_number(registry, "note_max_length", minimum=0, integer=True),
            apply_registry=bot.get("apply_registry", False),
            heartbeat_stale_seconds=float(_number(bot, "heartbeat_stale_seconds", minimum=10)),
            error_after_failed_cycles=_number(
                bot, "error_after_failed_cycles", minimum=1, integer=True
            ),
            worker_retry_seconds=float(_number(bot, "worker_retry_seconds", minimum=1)),
            legacy_log_glob=str(bot.get("legacy_log_glob") or ""),
            refresh_seconds=float(_number(ui, "refresh_seconds", minimum=1)),
            max_running_bots=_number(
                {"max_running_bots": 1, **bot}, "max_running_bots", minimum=1, integer=True
            ),
            stop_timeout_seconds=float(
                _number({"stop_timeout_seconds": 60, **bot}, "stop_timeout_seconds", minimum=5)
            ),
            visible_bots=_bots(ui.get("bots", ["M15"])),
            catalog_cache_seconds=float(
                _number({"catalog_cache_seconds": 1800, **ui}, "catalog_cache_seconds", minimum=60)
            ),
            start_check_seconds=float(
                _number({"start_check_seconds": 3, **bot}, "start_check_seconds", minimum=0)
            ),
        )


def load_management_settings(path: str | Path | None = None) -> ManagementSettings:
    """Load and validate ``configs/management.yaml``."""
    return ManagementSettings.from_config(load_yaml(path or MANAGEMENT_CONFIG_PATH))
