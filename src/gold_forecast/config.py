"""Configuration loading and project path resolution.

Responsibilities:
    - Locate the project root (overridable with the GOLD_FORECAST_ROOT env var).
    - Load YAML files from ``configs/``.
    - Resolve relative paths in the config against the project root using ``pathlib``.
    - Resolve the historical date range in UTC (``end_date: null`` means "now").
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


def _find_project_root() -> Path:
    """Return the project root directory.

    Uses ``GOLD_FORECAST_ROOT`` if set, otherwise assumes the ``src/`` layout:
    ``<root>/src/gold_forecast/config.py``.
    """
    override = os.getenv("GOLD_FORECAST_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


PROJECT_ROOT: Path = _find_project_root()
CONFIG_DIR: Path = PROJECT_ROOT / "configs"
BASE_CONFIG_PATH: Path = CONFIG_DIR / "base.yaml"
MODELS_CONFIG_PATH: Path = CONFIG_DIR / "models.yaml"
FEATURES_CONFIG_PATH: Path = CONFIG_DIR / "features.yaml"
DL_CONFIG_PATH: Path = CONFIG_DIR / "deep_learning.yaml"
DASHBOARD_CONFIG_PATH: Path = CONFIG_DIR / "dashboard.yaml"
WALK_FORWARD_CONFIG_PATH: Path = CONFIG_DIR / "walk_forward.yaml"
MARKET_DATA_CONFIG_PATH: Path = CONFIG_DIR / "market_data.yaml"
STRATEGY_CONFIG_PATH: Path = CONFIG_DIR / "strategy.yaml"
NOTIFY_CONFIG_PATH: Path = CONFIG_DIR / "notify.yaml"


def load_yaml(path: str | Path) -> dict[str, Any]:
    """Load a YAML file and return its content as a dict."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        content = yaml.safe_load(f) or {}
    if not isinstance(content, dict):
        raise ValueError(f"Top-level YAML content must be a mapping: {path}")
    return content


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the base configuration (defaults to ``configs/base.yaml``)."""
    return load_yaml(path or BASE_CONFIG_PATH)


def load_model_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the model hyper-parameter configuration (defaults to ``configs/models.yaml``)."""
    return load_yaml(path or MODELS_CONFIG_PATH)


def load_feature_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the feature-engineering configuration (defaults to ``configs/features.yaml``)."""
    return load_yaml(path or FEATURES_CONFIG_PATH)


def load_dl_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the LSTM / GRU configuration (defaults to ``configs/deep_learning.yaml``)."""
    return load_yaml(path or DL_CONFIG_PATH)


def load_dashboard_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the Streamlit dashboard configuration (defaults to ``configs/dashboard.yaml``)."""
    return load_yaml(path or DASHBOARD_CONFIG_PATH)


def load_walk_forward_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the walk-forward configuration (defaults to ``configs/walk_forward.yaml``)."""
    return load_yaml(path or WALK_FORWARD_CONFIG_PATH)


def load_market_data_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the Market Data Engine configuration (defaults to ``configs/market_data.yaml``)."""
    return load_yaml(path or MARKET_DATA_CONFIG_PATH)


def load_strategy_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the strategy configuration (defaults to ``configs/strategy.yaml``)."""
    return load_yaml(path or STRATEGY_CONFIG_PATH)


def load_notify_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load the Telegram notification configuration (defaults to ``configs/notify.yaml``)."""
    return load_yaml(path or NOTIFY_CONFIG_PATH)


def resolve_path(relative: str | Path) -> Path:
    """Resolve a path relative to the project root. Absolute paths are returned unchanged."""
    p = Path(relative)
    return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()


def get_path(config: dict[str, Any], key: str) -> Path:
    """Return an absolute path from the ``paths`` section of the config, e.g. ``raw_dir``."""
    try:
        return resolve_path(config["paths"][key])
    except KeyError as exc:
        raise KeyError(f"Missing 'paths.{key}' in configuration") from exc


def resolve_date_range(
    config: dict[str, Any], now: datetime | None = None
) -> tuple[datetime, datetime]:
    """Return ``(start, end)`` as timezone-aware UTC datetimes.

    ``data.end_date: null`` resolves to ``now`` (current UTC time by default).
    Naive dates in the config are interpreted as UTC.
    """
    data_cfg = config["data"]
    start = _to_utc(data_cfg["start_date"])
    end_raw = data_cfg.get("end_date")
    end = _to_utc(end_raw) if end_raw else (now or datetime.now(UTC)).astimezone(UTC)
    if start >= end:
        raise ValueError(f"start_date ({start}) must be before end_date ({end})")
    return start, end


def _to_utc(value: str | datetime) -> datetime:
    """Convert an ISO string or datetime to a timezone-aware UTC datetime."""
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def load_env(env_file: str | Path | None = None) -> None:
    """Load environment variables from ``.env`` at the project root (if present)."""
    load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
