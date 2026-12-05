"""Persisted symbol registry of the bot (DEC-OPS-002): ``<paths.runtime_dir>/symbols.json``.

The registry lists the Binance USDⓈ-M symbols the paper run watches, each with its
operator state (paused / active), a note, the operator-chosen manifest anchors (DOW-20) and
the last exchangeInfo validation. It holds no strategy parameter.

Writers (the management dashboard) go through ``RegistryStore.mutate``: one inter-process
lock, optimistic concurrency on ``revision`` (a stale editor gets ``RegistryConflictError``)
and an atomic write. The bot only reads it. When the file does not exist, the registry is the
configured symbol alone (``default_symbol``), i.e. exactly the single-symbol behaviour.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.runtime.files import InterProcessLock, atomic_write_json, read_json_file

REGISTRY_SCHEMA = "goldbot.symbol_registry/1"
REGISTRY_FILE = "symbols.json"
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{2,30}$")
_ISO = "%Y-%m-%dT%H:%M:%SZ"
_CONTROL = re.compile(r"[\x00-\x1f\x7f  ]")


class RegistryError(ValueError):
    """The registry file or a requested change is invalid."""


class RegistryConflictError(RegistryError):
    """The registry changed since the editor read it (stale ``expected_revision``)."""


def normalize_symbol(text: object) -> str:
    """Upper-case exchange symbol; ``RegistryError`` unless it matches ``[A-Z0-9]{2,30}``."""
    if not isinstance(text, str):
        raise RegistryError("symbol must be a string")
    symbol = text.strip().upper()
    if not SYMBOL_PATTERN.match(symbol):
        raise RegistryError(f"symbol {text!r} is not a valid exchange symbol ([A-Z0-9]{{2,30}})")
    return symbol


def parse_anchor(value: object, name: str) -> str | None:
    """Normalize a UTC anchor to ``YYYY-MM-DDTHH:MM:SSZ``; ``None`` / ``""`` = not set.

    The text must carry an explicit offset (``Z`` or ``+00:00``...) - a naive time is refused
    (every timestamp is UTC, ENG-20)."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise RegistryError(f"{name} must be an ISO-8601 string")
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError) as exc:
        raise RegistryError(f"{name} {value!r} is not an ISO-8601 time") from exc
    if ts is pd.NaT or ts.tzinfo is None:
        raise RegistryError(f"{name} {value!r} must carry a UTC offset (e.g. ...Z)")
    return ts.tz_convert("UTC").strftime(_ISO)


def utc_iso(ts: pd.Timestamp) -> str:
    """``YYYY-MM-DDTHH:MM:SSZ`` of a tz-aware timestamp."""
    return ts.tz_convert("UTC").strftime(_ISO)


def _clean_note(value: object, max_length: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise RegistryError("note must be a string")
    note = value.strip()
    if _CONTROL.search(note):
        raise RegistryError("note must be a single line without control characters")
    if len(note) > max_length:
        raise RegistryError(f"note is longer than {max_length} characters")
    return note


@dataclass(frozen=True)
class SymbolEntry:
    """One registered symbol (operator state; the runtime state lives in the heartbeat)."""

    symbol: str
    paused: bool = False
    note: str = ""
    h1_anchor: str | None = None
    h4_anchor: str | None = None
    added_at: str | None = None
    updated_at: str | None = None
    validation: Mapping[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """JSON view."""
        return {
            "symbol": self.symbol,
            "paused": self.paused,
            "note": self.note,
            "h1_anchor": self.h1_anchor,
            "h4_anchor": self.h4_anchor,
            "added_at": self.added_at,
            "updated_at": self.updated_at,
            "validation": None if self.validation is None else dict(self.validation),
        }

    @classmethod
    def from_dict(cls, raw: object, *, note_max_length: int = 200) -> SymbolEntry:
        """Strict parse of one stored entry."""
        if not isinstance(raw, Mapping):
            raise RegistryError("registry entry must be an object")
        unknown = set(raw) - set(cls.__dataclass_fields__)
        if unknown:
            raise RegistryError(f"registry entry has unknown keys {sorted(unknown)}")
        paused = raw.get("paused", False)
        if not isinstance(paused, bool):
            raise RegistryError("paused must be true or false")
        validation = raw.get("validation")
        if validation is not None and not isinstance(validation, Mapping):
            raise RegistryError("validation must be an object or null")
        stamps = {}
        for key in ("added_at", "updated_at"):
            stamps[key] = parse_anchor(raw.get(key), key)
        return cls(
            symbol=normalize_symbol(raw.get("symbol")),
            paused=paused,
            note=_clean_note(raw.get("note"), note_max_length),
            h1_anchor=parse_anchor(raw.get("h1_anchor"), "h1_anchor"),
            h4_anchor=parse_anchor(raw.get("h4_anchor"), "h4_anchor"),
            validation=None if validation is None else dict(validation),
            **stamps,
        )


@dataclass(frozen=True)
class SymbolRegistry:
    """Ordered, duplicate-free list of ``SymbolEntry`` with a monotonically rising revision."""

    revision: int = 0
    updated_at: str | None = None
    entries: tuple[SymbolEntry, ...] = field(default=())

    def __post_init__(self) -> None:
        if isinstance(self.revision, bool) or not isinstance(self.revision, int):
            raise RegistryError("revision must be an integer")
        if self.revision < 0:
            raise RegistryError("revision must be >= 0")
        names = [e.symbol for e in self.entries]
        if len(names) != len(set(names)):
            raise RegistryError("registry lists a symbol twice")

    @property
    def symbols(self) -> tuple[str, ...]:
        """Registered symbols in registry order."""
        return tuple(e.symbol for e in self.entries)

    @property
    def active_symbols(self) -> tuple[str, ...]:
        """Symbols the bot should run (not paused)."""
        return tuple(e.symbol for e in self.entries if not e.paused)

    def get(self, symbol: str) -> SymbolEntry | None:
        """Entry of ``symbol`` or ``None``."""
        for entry in self.entries:
            if entry.symbol == symbol:
                return entry
        return None

    def content_hash(self) -> str:
        """Hash of the entries (what the bot compares to detect a change)."""
        text = json.dumps([e.to_dict() for e in self.entries], sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        """JSON view (the stored file)."""
        return {
            "schema": REGISTRY_SCHEMA,
            "revision": self.revision,
            "updated_at": self.updated_at,
            "symbols": [e.to_dict() for e in self.entries],
        }

    @classmethod
    def from_dict(cls, raw: object, *, note_max_length: int = 200) -> SymbolRegistry:
        """Strict parse of the stored file (a tampered / foreign file is refused)."""
        if not isinstance(raw, Mapping):
            raise RegistryError("registry file must hold a JSON object")
        if raw.get("schema") != REGISTRY_SCHEMA:
            raise RegistryError(f"registry schema {raw.get('schema')!r} != {REGISTRY_SCHEMA!r}")
        symbols = raw.get("symbols")
        if not isinstance(symbols, list):
            raise RegistryError("registry symbols must be a list")
        return cls(
            revision=raw.get("revision"),  # type: ignore[arg-type]
            updated_at=parse_anchor(raw.get("updated_at"), "updated_at"),
            entries=tuple(
                SymbolEntry.from_dict(s, note_max_length=note_max_length) for s in symbols
            ),
        )


Mutation = Callable[[SymbolRegistry], tuple[SymbolEntry, ...]]


class RegistryStore:
    """File store of the registry (``directory/symbols.json`` + ``symbols.json.lock``)."""

    def __init__(
        self,
        directory: str | Path,
        *,
        default_symbol: str,
        max_symbols: int = 10,
        note_max_length: int = 200,
        lock_timeout: float = 10.0,
    ) -> None:
        self.directory = Path(directory)
        self.default_symbol = normalize_symbol(default_symbol)
        self.max_symbols = max_symbols
        self.note_max_length = note_max_length
        self.lock_timeout = lock_timeout

    @property
    def path(self) -> Path:
        """The registry file."""
        return self.directory / REGISTRY_FILE

    @property
    def exists(self) -> bool:
        """True once a registry has been written (otherwise the default applies)."""
        return self.path.is_file()

    def default(self) -> SymbolRegistry:
        """Registry used while no file exists: the configured symbol alone, active."""
        return SymbolRegistry(0, None, (SymbolEntry(self.default_symbol),))

    def read(self) -> SymbolRegistry:
        """Current registry; ``RegistryError`` for an invalid file (never silently replaced)."""
        try:
            raw = read_json_file(self.path)
        except ValueError as exc:
            raise RegistryError(f"{self.path} is not valid JSON: {exc}") from exc
        if raw is None:
            return self.default()
        return SymbolRegistry.from_dict(raw, note_max_length=self.note_max_length)

    def clean_note(self, value: object) -> str:
        """Validated note text (length and characters)."""
        return _clean_note(value, self.note_max_length)

    def mutate(
        self, change: Mutation, *, expected_revision: int | None, now: pd.Timestamp
    ) -> SymbolRegistry:
        """Apply ``change`` under the lock and write revision + 1 atomically.

        ``expected_revision`` must equal the stored revision (``RegistryConflictError``
        otherwise); ``None`` skips the check (internal callers only)."""
        with InterProcessLock(self.directory / f"{REGISTRY_FILE}.lock", timeout=self.lock_timeout):
            current = self.read()
            if expected_revision is not None and expected_revision != current.revision:
                raise RegistryConflictError(
                    f"registry revision is {current.revision}, not {expected_revision}: "
                    "reload and retry"
                )
            entries = change(current)
            if len(entries) > self.max_symbols:
                raise RegistryError(f"at most {self.max_symbols} symbols (management.registry)")
            updated = SymbolRegistry(current.revision + 1, utc_iso(now), tuple(entries))
            atomic_write_json(self.path, updated.to_dict())
            return updated

    # -- operations ---------------------------------------------------------------------------

    def add(
        self,
        entry: SymbolEntry,
        *,
        expected_revision: int | None,
        now: pd.Timestamp,
    ) -> SymbolRegistry:
        """Append a new symbol (``RegistryError`` when it is already registered)."""
        stamp = utc_iso(now)
        new = replace(entry, added_at=stamp, updated_at=stamp)

        def change(reg: SymbolRegistry) -> tuple[SymbolEntry, ...]:
            if reg.get(new.symbol) is not None:
                raise RegistryError(f"{new.symbol} is already registered")
            return (*reg.entries, new)

        return self.mutate(change, expected_revision=expected_revision, now=now)

    def update(
        self,
        symbol: str,
        changes: Mapping[str, Any],
        *,
        expected_revision: int | None,
        now: pd.Timestamp,
    ) -> SymbolRegistry:
        """Change ``paused`` / ``note`` / anchors / ``validation`` of a registered symbol."""
        allowed = {"paused", "note", "h1_anchor", "h4_anchor", "validation"}
        unknown = set(changes) - allowed
        if unknown:
            raise RegistryError(f"cannot change {sorted(unknown)}")

        def change(reg: SymbolRegistry) -> tuple[SymbolEntry, ...]:
            if reg.get(symbol) is None:
                raise KeyError(symbol)
            out = []
            for e in reg.entries:
                if e.symbol == symbol:
                    e = replace(e, **dict(changes), updated_at=utc_iso(now))
                out.append(e)
            return tuple(out)

        return self.mutate(change, expected_revision=expected_revision, now=now)

    def remove(
        self, symbol: str, *, expected_revision: int | None, now: pd.Timestamp
    ) -> SymbolRegistry:
        """Unregister ``symbol`` (its manifests and signal store stay on disk)."""

        def change(reg: SymbolRegistry) -> tuple[SymbolEntry, ...]:
            if reg.get(symbol) is None:
                raise KeyError(symbol)
            return tuple(e for e in reg.entries if e.symbol != symbol)

        return self.mutate(change, expected_revision=expected_revision, now=now)
