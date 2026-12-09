"""Management API of the bot dashboard (transport-free: ``handle`` maps a request to JSON).

Endpoints (JSON in / out):

- ``GET  /api/overview``                   bot status + registry + per-symbol view (UI poll)
- ``GET  /api/status``                     bot status only
- ``GET  /api/symbols/catalog``            tradable USDT perpetual symbols (cached exchangeInfo)
- ``POST /api/symbols/validate``           ``{symbol}`` -> Binance exchangeInfo check
- ``POST /api/symbols``                    ``{symbol, note?, paused?, h1_anchor?, h4_anchor?,
  expected_revision}`` -> validate, register, provision when both anchors are given
- ``PATCH /api/symbols/<SYMBOL>``          ``{paused?, note?, h1_anchor?, h4_anchor?,
  expected_revision}`` (anchors only while the manifests do not exist, DOW-20)
- ``POST /api/symbols/<SYMBOL>/provision`` ``{h1_anchor?, h4_anchor?, expected_revision}``
- ``POST /api/symbols/<SYMBOL>/revalidate`` ``{expected_revision}``
- ``DELETE /api/symbols/<SYMBOL>``         ``{expected_revision}`` (files stay on disk)
- ``POST /api/bots/<TF>/start``            ``{send}`` -> start the H1 / M15 bot (DEC-OPS-003)
- ``POST /api/bots/<TF>/stop``             ``{force?}`` -> stop request, or terminate

Safety: the API edits the symbol registry, creates missing manifests from public market data
and (DEC-OPS-003) starts / stops the paper-run bot processes through ``BotController``
(refused while the bot runs, above ``max_running_bots``, without manifests). It never touches
orders, never sends Telegram itself, never reads ``.env`` and never returns a secret.
Mutations need ``X-Goldbot-Request: 1`` + JSON and a
same-origin ``Origin`` (cross-site requests are refused); the ``Host`` header must be the
loopback address the server listens on (DNS rebinding).
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

import pandas as pd

from gold_forecast.management.control import BotControlError, BotController
from gold_forecast.management.status import STOPPED, BotStatusReader
from gold_forecast.management.validation import SymbolCatalog, SymbolCheck
from gold_forecast.runtime.heartbeat import describe_error
from gold_forecast.runtime.management_settings import ManagementSettings
from gold_forecast.runtime.registry import (
    RegistryConflictError,
    RegistryError,
    RegistryStore,
    SymbolEntry,
    normalize_symbol,
    parse_anchor,
)

_log = logging.getLogger(__name__)

CSRF_HEADER = "X-Goldbot-Request"

BOT_VERSIONS: dict[str, str] = {
    "SWEEP_V1": "Sweep_Liquidity_v1 (SLV1-1.0)",
    "H1": "Dow V1.1 (H1/H4)",
    "M15": "M15 TL2 (DEC-M15-001)",
    "M30": "Trendline V1 (TLV1-1.0)",
}

Validator = Callable[[str], SymbolCheck]
Provisioner = Callable[[str, pd.Timestamp, pd.Timestamp], Mapping[str, Any]]
ManifestInfo = Callable[[str], Mapping[str, Any]]


class ProvisioningUnavailableError(RuntimeError):
    """Market data could not be reached while provisioning (retry later)."""


@dataclass(frozen=True)
class ApiResponse:
    """HTTP status + JSON body."""

    status: int
    body: dict[str, Any]


class ApiError(Exception):
    """A request refused with an HTTP status and a message for the operator."""

    def __init__(self, status: int, message: str, **extra: Any) -> None:  # noqa: ANN401
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lower = name.lower()
    for key, value in headers.items():
        if key.lower() == lower:
            return value
    return None


class ManagementApi:
    """Request handler of the dashboard (thread-safe)."""

    def __init__(
        self,
        *,
        settings: ManagementSettings,
        registry: RegistryStore,
        status_reader: BotStatusReader,
        validator: Validator,
        provisioner: Provisioner,
        manifest_info: ManifestInfo,
        primary_symbol: str,
        clock: Callable[[], pd.Timestamp] | None = None,
        controller: BotController | None = None,
        catalog: Callable[[], SymbolCatalog] | None = None,
        sweep_v1_reader: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.settings = settings
        self.registry = registry
        self.status_reader = status_reader
        self.controller = controller
        self.catalog = catalog
        self.sweep_v1_reader = sweep_v1_reader
        self._catalog_cache: tuple[pd.Timestamp, dict[str, Any]] | None = None
        self._catalog_lock = threading.Lock()
        self.validator = validator
        self.provisioner = provisioner
        self.manifest_info = manifest_info
        self.primary_symbol = primary_symbol
        self._clock = clock or _now
        self._provision_lock = threading.Lock()
        port = settings.port
        self.allowed_hosts = {
            f"{settings.host}:{port}",
            f"127.0.0.1:{port}",
            f"localhost:{port}",
            f"[::1]:{port}",
        }

    # -- entry point --------------------------------------------------------------------------

    def handle(
        self, method: str, path: str, *, headers: Mapping[str, str], body: bytes = b""
    ) -> ApiResponse:
        """Route one request; every failure becomes a JSON error (never a traceback)."""
        try:
            self._check_request(method, headers, body)
            return self._route(method.upper(), path.split("?", 1)[0], self._json(method, body))
        except (ApiError, BotControlError) as exc:
            return ApiResponse(exc.status, {"error": exc.message, **exc.extra})
        except Exception as exc:  # noqa: BLE001 - the operator gets a message, the log the trace
            _log.exception("Management API failure")
            return ApiResponse(500, {"error": f"internal error ({describe_error(exc)})"})

    def _check_request(self, method: str, headers: Mapping[str, str], body: bytes) -> None:
        host = _header(headers, "Host")
        if host not in self.allowed_hosts:
            raise ApiError(403, "Host not allowed: open the dashboard via its loopback address")
        if len(body) > self.settings.max_body_bytes:
            raise ApiError(413, "request body too large")
        if method.upper() in {"GET", "HEAD"}:
            return
        if _header(headers, CSRF_HEADER) != "1":
            raise ApiError(403, f"missing {CSRF_HEADER} header")
        origin = _header(headers, "Origin")
        if origin is not None and origin != f"http://{host}":
            raise ApiError(403, "cross-origin request refused")
        if body and not (_header(headers, "Content-Type") or "").startswith("application/json"):
            raise ApiError(415, "Content-Type must be application/json")

    @staticmethod
    def _json(method: str, body: bytes) -> dict[str, Any]:
        if method.upper() in {"GET", "HEAD"} or not body:
            return {}
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ApiError(400, "body is not valid JSON") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "body must be a JSON object")
        return data

    def _route(self, method: str, path: str, data: dict[str, Any]) -> ApiResponse:
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if parts[:1] != ["api"]:
            raise ApiError(404, "not found")
        rest = parts[1:]
        if rest == ["overview"] and method == "GET":
            return ApiResponse(200, self.overview())
        if rest == ["status"] and method == "GET":
            return ApiResponse(200, {"bot": self.status_reader.read()})
        if len(rest) == 3 and rest[0] == "bots" and method == "POST":
            return ApiResponse(200, self.bot_action(rest[1], rest[2], data))
        if rest == ["symbols", "catalog"] and method == "GET":
            return ApiResponse(200, self.symbol_catalog())
        if rest == ["symbols", "validate"] and method == "POST":
            return ApiResponse(200, self.validate(data))
        if rest == ["symbols"] and method == "POST":
            return ApiResponse(201, self.add(data))
        if len(rest) == 2 and rest[0] == "symbols":
            symbol = self._symbol(rest[1])
            if method == "PATCH":
                return ApiResponse(200, self.update(symbol, data))
            if method == "DELETE":
                return ApiResponse(200, self.remove(symbol, data))
        if len(rest) == 3 and rest[0] == "symbols" and method == "POST":
            symbol = self._symbol(rest[1])
            if rest[2] == "provision":
                return ApiResponse(200, self.provision(symbol, data))
            if rest[2] == "revalidate":
                return ApiResponse(200, self.revalidate(symbol, data))
        raise ApiError(404 if method in {"GET", "POST", "PATCH", "DELETE"} else 405, "not found")

    # -- helpers ------------------------------------------------------------------------------

    @staticmethod
    def _symbol(text: object) -> str:
        try:
            return normalize_symbol(text)
        except RegistryError as exc:
            raise ApiError(400, str(exc)) from exc

    @staticmethod
    def _revision(data: Mapping[str, Any]) -> int:
        value = data.get("expected_revision")
        if isinstance(value, bool) or not isinstance(value, int):
            raise ApiError(400, "expected_revision (integer) is required: reload and retry")
        return value

    def _read_registry(self):  # noqa: ANN202
        try:
            return self.registry.read()
        except (RegistryError, OSError) as exc:
            raise ApiError(500, f"symbol registry unreadable: {exc}") from exc

    def _mutate(self, fn: Callable[[], Any]) -> Any:  # noqa: ANN401
        try:
            return fn()
        except RegistryConflictError as exc:
            raise ApiError(409, str(exc)) from exc
        except KeyError as exc:
            raise ApiError(404, f"{exc.args[0]} is not registered") from exc
        except RegistryError as exc:
            raise ApiError(400, str(exc)) from exc
        except TimeoutError as exc:
            raise ApiError(503, "registry busy, retry") from exc

    def _anchors(self, data: Mapping[str, Any]) -> dict[str, str | None]:
        out = {}
        for key in ("h1_anchor", "h4_anchor"):
            if key in data:
                try:
                    out[key] = parse_anchor(data[key], key)
                except RegistryError as exc:
                    raise ApiError(400, str(exc)) from exc
        return out

    def _manifests_exist(self, symbol: str) -> dict[str, bool]:
        info = self.manifest_info(symbol)
        return {tf: bool((info.get(tf) or {}).get("exists")) for tf in ("H1", "H4")}

    # -- views --------------------------------------------------------------------------------

    def bots(self) -> list[dict[str, Any]]:
        """Status + control block of every bot (H1, M15, M30); only H1 without a controller."""
        if self.controller is None:
            return [
                {
                    **self.status_reader.read(),
                    "bot": "H1",
                    "version": BOT_VERSIONS["H1"],
                    "control": None,
                }
            ]
        statuses = self.controller.statuses()
        return [
            {
                **status,
                "bot": name,
                "version": BOT_VERSIONS.get(name, name),
                "control": self.controller.view(name, status, statuses),
            }
            for name, status in statuses.items()
        ]

    def symbol_catalog(self) -> dict[str, Any]:
        """USDT perpetual symbols of Binance (exchangeInfo, cached ``catalog_cache_seconds``)."""
        if self.catalog is None:
            raise ApiError(404, "symbol catalog is not available")
        with self._catalog_lock:
            now = self._clock()
            ttl = pd.Timedelta(seconds=self.settings.catalog_cache_seconds)
            if self._catalog_cache is not None and now - self._catalog_cache[0] < ttl:
                return {**self._catalog_cache[1], "cached": True}
            result = self.catalog()
            if not result.ok:
                raise ApiError(502 if result.transient else 500, result.reason or "catalog failed")
            payload = {"symbols": list(result.symbols), "fetched_at": now.isoformat()}
            self._catalog_cache = (now, payload)
            return {**payload, "cached": False}

    def bot_action(self, name: str, action: str, data: Mapping[str, Any]) -> dict[str, Any]:
        """``start`` / ``stop`` of one bot (DEC-OPS-003)."""
        if self.controller is None:
            raise ApiError(404, "bot control is not available")
        if str(name).upper() not in self.settings.visible_bots:
            raise ApiError(404, f"bot {name} chưa được bật trên dashboard (management.ui.bots)")
        if action == "start":
            unknown = set(data) - {"send"}
            if unknown:
                raise ApiError(400, f"unknown fields {sorted(unknown)}")
            return self.controller.start(name, send=data.get("send", False))
        if action == "stop":
            unknown = set(data) - {"force"}
            if unknown:
                raise ApiError(400, f"unknown fields {sorted(unknown)}")
            return self.controller.stop(name, force=data.get("force", False))
        raise ApiError(404, "not found")

    def overview(self) -> dict[str, Any]:
        """Bot status + registry + merged per-symbol state (one consistent read).

        ``bot`` is the first running bot (H1 first), else the H1 bot: the symbol rows show it."""
        every = self.bots()
        bot = next((b for b in every if b.get("process_alive")), every[0])
        shown = [b for b in every if b["bot"] in self.settings.visible_bots]
        bots = shown if self.controller is not None else every
        if not bot.get("process_alive") and shown:
            bot = shown[0]
        registry = self._read_registry()
        runtime = bot.get("symbols") or {}
        hot = bool(bot.get("hot_reload_active"))
        applied = hot and bot.get("registry_revision") == registry.revision
        symbols = []
        for entry in registry.entries:
            rt = runtime.get(entry.symbol)
            state, hint = self._effective(entry, rt, bot, hot, applied)
            symbols.append(
                {
                    **entry.to_dict(),
                    "primary": entry.symbol == self.primary_symbol,
                    "manifests": dict(self.manifest_info(entry.symbol)),
                    "runtime": rt,
                    "effective_state": state,
                    "hint": hint,
                    "bot_timeframe": bot.get("bot") if rt is not None else None,
                }
            )
        extra = [s for s in runtime if registry.get(s) is None]
        active_versions: list[dict[str, Any]] = []
        for item in every:
            if item.get("process_alive"):
                active_versions.append(
                    {
                        "bot": item.get("display_name") or item["bot"],
                        "version": item.get("version") or item["bot"],
                        "timeframe": item.get("timeframe") or item["bot"],
                        "telegram": bool(item.get("sending_enabled")),
                    }
                )
        version_label = (
            " · ".join(
                f"{a['version']} ({'Tele BẬT' if a['telegram'] else 'Dry-run'})"
                for a in active_versions
            )
            if active_versions
            else "Chưa có bot nào chạy"
        )
        return {
            "bot": bot,
            "bots": bots,
            "running_version": {
                "active": active_versions,
                "label": version_label,
            },
            "registry": {
                "revision": registry.revision,
                "updated_at": registry.updated_at,
                "stored": self.registry.exists,
                "applied_by_bot": applied,
            },
            "symbols": symbols,
            "running_not_registered": extra,
            "config": {
                "apply_registry": self.settings.apply_registry,
                "refresh_seconds": self.settings.refresh_seconds,
                "max_symbols": self.settings.max_symbols,
                "primary_symbol": self.primary_symbol,
                "max_running_bots": self.settings.max_running_bots,
                "bot_control": self.controller is not None,
            },
        }

    @staticmethod
    def _effective(
        entry: SymbolEntry,
        rt: Mapping[str, Any] | None,
        bot: Mapping[str, Any],
        hot: bool,
        applied: bool,
    ) -> tuple[str, str | None]:
        if bot.get("state") == STOPPED:
            return "STOPPED", "bot process is not running"
        if hot:
            if rt is None:
                return "PENDING", "waiting for the bot to apply the registry"
            hint = None if applied else "bot has not applied the latest change yet"
            if rt.get("state") == "ERROR" and rt.get("error"):
                hint = rt.get("error")
            elif rt.get("state") == "NEEDS_PROVISIONING":
                hint = "provision the H1/H4 manifests (anchors)"
            return str(rt.get("state") or "PENDING"), hint
        if rt is not None:
            hint = "pause applies after a restart with apply_registry" if entry.paused else None
            return str(rt.get("state") or "RUNNING"), hint
        return (
            "NOT_LOADED",
            "saved: the running bot analyses only its configured symbol (multi-symbol later)",
        )

    # -- operations ---------------------------------------------------------------------------

    def validate(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Binance exchangeInfo check of ``data.symbol`` (no registry change)."""
        symbol = self._symbol(data.get("symbol"))
        return {"check": self.validator(symbol).to_dict()}

    def _require_valid(self, symbol: str) -> SymbolCheck:
        check = self.validator(symbol)
        if not check.ok:
            raise ApiError(
                502 if check.transient else 422,
                check.reason or "invalid symbol",
                check=check.to_dict(),
            )
        return check

    def add(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Validate on Binance, register, then provision when both anchors are given."""
        symbol = self._symbol(data.get("symbol"))
        revision = self._revision(data)
        paused = data.get("paused", False)
        if not isinstance(paused, bool):
            raise ApiError(400, "paused must be true or false")
        try:
            note = self.registry.clean_note(data.get("note"))
        except RegistryError as exc:
            raise ApiError(400, str(exc)) from exc
        anchors = self._anchors(data)
        if self._read_registry().get(symbol) is not None:
            raise ApiError(409, f"{symbol} is already registered")
        check = self._require_valid(symbol)
        entry = SymbolEntry(symbol, paused=paused, note=note, validation=check.details, **anchors)
        now = self._clock()
        registry = self._mutate(
            lambda: self.registry.add(entry, expected_revision=revision, now=now)
        )
        result: dict[str, Any] = {"symbol": symbol, "revision": registry.revision}
        if entry.h1_anchor and entry.h4_anchor:
            result["provision"] = self._provision(symbol, entry.h1_anchor, entry.h4_anchor)
        return result

    def update(self, symbol: str, data: Mapping[str, Any]) -> dict[str, Any]:
        """Pause / resume, note, anchors (anchors only before provisioning)."""
        revision = self._revision(data)
        changes: dict[str, Any] = {}
        if "paused" in data:
            if not isinstance(data["paused"], bool):
                raise ApiError(400, "paused must be true or false")
            changes["paused"] = data["paused"]
        if "note" in data:
            try:
                changes["note"] = self.registry.clean_note(data["note"])
            except RegistryError as exc:
                raise ApiError(400, str(exc)) from exc
        anchors = self._anchors(data)
        if anchors:
            exist = self._manifests_exist(symbol)
            locked = [k for k in anchors if exist[k[:2].upper()]]
            if locked:
                raise ApiError(
                    409,
                    f"{', '.join(locked)}: manifest already exists and is never overwritten "
                    "(DOW-20)",
                )
            changes.update(anchors)
        unknown = set(data) - {"paused", "note", "h1_anchor", "h4_anchor", "expected_revision"}
        if unknown:
            raise ApiError(400, f"cannot change {sorted(unknown)}")
        if not changes:
            raise ApiError(400, "nothing to change")
        now = self._clock()
        registry = self._mutate(
            lambda: self.registry.update(symbol, changes, expected_revision=revision, now=now)
        )
        return {"symbol": symbol, "revision": registry.revision}

    def remove(self, symbol: str, data: Mapping[str, Any]) -> dict[str, Any]:
        """Unregister (manifests and signal ledger are kept on disk)."""
        revision = self._revision(data)
        now = self._clock()
        registry = self._mutate(
            lambda: self.registry.remove(symbol, expected_revision=revision, now=now)
        )
        return {"symbol": symbol, "revision": registry.revision}

    def revalidate(self, symbol: str, data: Mapping[str, Any]) -> dict[str, Any]:
        """Fresh exchangeInfo check, stored in the registry entry."""
        revision = self._revision(data)
        if self._read_registry().get(symbol) is None:
            raise ApiError(404, f"{symbol} is not registered")
        check = self.validator(symbol)
        if not check.ok and check.transient:
            raise ApiError(502, check.reason or "Binance unreachable", check=check.to_dict())
        validation = dict(check.details) if check.ok else {"error": check.reason}
        now = self._clock()
        registry = self._mutate(
            lambda: self.registry.update(
                symbol, {"validation": validation}, expected_revision=revision, now=now
            )
        )
        return {"symbol": symbol, "revision": registry.revision, "check": check.to_dict()}

    def provision(self, symbol: str, data: Mapping[str, Any]) -> dict[str, Any]:
        """Store the anchors (when given) and create the missing manifests."""
        revision = self._revision(data)
        entry = self._read_registry().get(symbol)
        if entry is None:
            raise ApiError(404, f"{symbol} is not registered")
        anchors = self._anchors(data)
        h1 = anchors.get("h1_anchor") or entry.h1_anchor
        h4 = anchors.get("h4_anchor") or entry.h4_anchor
        if not h1 or not h4:
            raise ApiError(400, "h1_anchor and h4_anchor (UTC) are required")
        exist = self._manifests_exist(symbol)
        changes = {
            k: v
            for k, v in (("h1_anchor", h1), ("h4_anchor", h4))
            if not exist[k[:2].upper()] and getattr(entry, k) != v
        }
        if changes:
            now = self._clock()
            registry = self._mutate(
                lambda: self.registry.update(symbol, changes, expected_revision=revision, now=now)
            )
            revision = registry.revision
        elif revision != self._read_registry().revision:
            raise ApiError(409, "registry changed: reload and retry")
        return {
            "symbol": symbol,
            "revision": revision,
            "provision": self._provision(symbol, h1, h4),
        }

    def _provision(self, symbol: str, h1: str, h4: str) -> dict[str, Any]:
        if not self._provision_lock.acquire(blocking=False):
            raise ApiError(409, "another provisioning is running, retry when it has finished")
        try:
            result = self.provisioner(symbol, pd.Timestamp(h1), pd.Timestamp(h4))
        except ProvisioningUnavailableError as exc:
            return {"ok": False, "error": describe_error(exc), "transient": True}
        except (ValueError, KeyError, RuntimeError) as exc:
            return {"ok": False, "error": describe_error(exc), "transient": False}
        finally:
            self._provision_lock.release()
        return {"ok": True, "timeframes": dict(result)}
