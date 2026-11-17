"""Dashboard settings composed from ``base.yaml``, ``models.yaml``, ``deep_learning.yaml``
and ``dashboard.yaml``.

``DashboardSettings`` keeps one source of truth: symbol, timeframe, horizons, the market
schedule (``GapRules``) and artifact paths come from the existing project configuration
(``ModelSettings`` / ``DLSettings``); ``dashboard.yaml`` only adds display and runtime
options plus two dashboard-owned folders (live data, live forecast log).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from gold_forecast.config import (
    get_path,
    load_config,
    load_dashboard_config,
    load_dl_config,
    load_feature_config,
    load_model_config,
    resolve_path,
)
from gold_forecast.data.quality import GapRules
from gold_forecast.models.deep_learning.settings import DLSettings
from gold_forecast.models.inputs import ModelSettings

# XGBoost Direct is deliberately absent: it is not offered for forecasting (fails by
# extrapolation, validation MAE ~500 USD); it stays visible in the model comparison.
MODEL_CHOICES: tuple[str, ...] = ("best_validation", "xgb_return", "lstm", "gru")
MODEL_CHOICES_WITH_NAIVE: tuple[str, ...] = (*MODEL_CHOICES, "naive")
HISTORY_FILE = "prediction_history.csv"


@dataclass(frozen=True)
class DashboardSettings:
    """Everything the dashboard services need."""

    config: dict[str, Any]
    feature_config: dict[str, Any]
    model: ModelSettings
    dl: DLSettings
    title: str = "Gold Price Prediction"
    default_model: str = "best_validation"
    default_horizon: str = "both"
    display_timezone: str = "Asia/Ho_Chi_Minh"
    show_local_time: bool = True
    price_decimals: int = 2
    default_candles: int = 200
    max_candles: int = 2000
    max_line_points: int = 5000
    allow_manual_refresh: bool = True
    stale_threshold_hours: float = 3.0
    use_market_schedule: bool = True
    save_history: bool = True
    live_data_dir: Path = Path("data/live")
    live_predictions_dir: Path = Path("artifacts/predictions/live")

    def __post_init__(self) -> None:
        if self.default_model not in MODEL_CHOICES_WITH_NAIVE:
            raise ValueError(f"dashboard.default_model must be one of {MODEL_CHOICES_WITH_NAIVE}")
        if self.default_horizon not in ("both", *(str(h) for h in self.horizons)):
            raise ValueError("dashboard.default_horizon must be 'both' or a configured horizon")
        if self.stale_threshold_hours < 0:
            raise ValueError("dashboard.data.stale_threshold_hours must be >= 0")
        if self.max_candles < 10 or self.default_candles < 10 or self.max_line_points < 100:
            raise ValueError("dashboard.charts limits are too small")
        ZoneInfo(self.display_timezone)  # raises for an unknown zone

    # ------------------------------------------------------------------ build
    @classmethod
    def from_configs(
        cls,
        config: dict[str, Any],
        model_cfg: dict[str, Any],
        dl_cfg: dict[str, Any],
        dash_cfg: dict[str, Any],
        feature_cfg: dict[str, Any] | None = None,
    ) -> DashboardSettings:
        """Build from the four YAML files (plus ``features.yaml`` for the data refresh)."""
        dash = dash_cfg.get("dashboard") or {}
        display = dash.get("display") or {}
        charts = dash.get("charts") or {}
        data = dash.get("data") or {}
        inference = dash.get("inference") or {}
        predictions = dash.get("predictions") or {}
        paths = dash_cfg.get("paths") or {}
        dl = DLSettings.from_configs(config, model_cfg, dl_cfg)
        dl = dl.with_overrides(device=str(inference.get("device", "cpu")))
        return cls(
            config=config,
            feature_config=feature_cfg or {},
            model=dl.base,
            dl=dl,
            title=str(dash.get("title", "Gold Price Prediction")),
            default_model=str(dash.get("default_model", "best_validation")),
            default_horizon=str(dash.get("default_horizon", "both")).lower(),
            display_timezone=str(display.get("timezone", "Asia/Ho_Chi_Minh")),
            show_local_time=bool(display.get("show_local_time", True)),
            price_decimals=int(display.get("price_decimals", 2)),
            default_candles=int(charts.get("default_candles", 200)),
            max_candles=int(charts.get("max_candles", 2000)),
            max_line_points=int(charts.get("max_line_points", 5000)),
            allow_manual_refresh=bool(data.get("allow_manual_refresh", True)),
            stale_threshold_hours=float(data.get("stale_threshold_hours", 3)),
            use_market_schedule=bool(data.get("use_market_schedule", True)),
            save_history=bool(predictions.get("save_history", True)),
            live_data_dir=resolve_path(paths.get("live_data_dir", "data/live")),
            live_predictions_dir=resolve_path(
                paths.get("live_predictions_dir", "artifacts/predictions/live")
            ),
        )

    @classmethod
    def load(cls) -> DashboardSettings:
        """Load from the default config files in ``configs/``."""
        return cls.from_configs(
            load_config(),
            load_model_config(),
            load_dl_config(),
            load_dashboard_config(),
            load_feature_config(),
        )

    # ------------------------------------------------------------- shortcuts
    @property
    def symbol(self) -> str:
        """Configured symbol (``data.symbol``)."""
        return self.model.symbol

    @property
    def timeframe(self) -> str:
        """Configured timeframe (``data.timeframe``)."""
        return self.model.timeframe

    @property
    def horizons(self) -> tuple[int, ...]:
        """Forecast horizons in hours (``target.horizons_hours``)."""
        return self.model.horizons

    @property
    def gap_rules(self) -> GapRules:
        """Known market closures (``quality.*`` in ``base.yaml``)."""
        return self.model.gap_rules

    @property
    def project_name(self) -> str:
        """``project.name``."""
        return str((self.config.get("project") or {}).get("name", "gold-price-prediction"))

    def path(self, key: str) -> Path:
        """A ``paths.*`` entry of ``base.yaml``, resolved."""
        return get_path(self.config, key)

    @property
    def history_path(self) -> Path:
        """CSV log of the live forecasts."""
        return self.live_predictions_dir / HISTORY_FILE

    @property
    def zero_tolerance(self) -> float:
        """Directional-accuracy tolerance shared with the evaluation steps."""
        return self.model.zero_tolerance
