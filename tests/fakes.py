"""Test doubles for the MetaTrader5 API and small hand-built candle frames.

``FakeMT5`` mimics the part of the MetaTrader5 module used by ``MT5Client``. Rates are
stored with *server-clock* epoch seconds, exactly like the real terminal, so tests
exercise the UTC <-> server time conversion. This is test-only data, never used by the
production pipeline.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Sequence
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

MT5_RATE_DTYPE = np.dtype(
    [
        ("time", "<i8"),
        ("open", "<f8"),
        ("high", "<f8"),
        ("low", "<f8"),
        ("close", "<f8"),
        ("tick_volume", "<u8"),
        ("spread", "<i4"),
        ("real_volume", "<u8"),
    ]
)


def make_rates(server_times: Sequence[str] | pd.DatetimeIndex, base: float = 2000.0) -> np.ndarray:
    """Structured array like ``copy_rates_range`` output, for naive server-clock times."""
    times = pd.DatetimeIndex(server_times)
    assert times.tz is None, "server times are naive wall-clock values"
    rates = np.zeros(len(times), dtype=MT5_RATE_DTYPE)
    epoch = (times - pd.Timestamp("1970-01-01")) // pd.Timedelta(seconds=1)
    rates["time"] = np.asarray(epoch, dtype="int64")
    steps = np.arange(len(times))
    rates["open"] = base + steps * 0.37 + 0.123
    rates["close"] = rates["open"] + 0.25
    rates["high"] = np.maximum(rates["open"], rates["close"]) + 1.11
    rates["low"] = np.minimum(rates["open"], rates["close"]) - 0.99
    rates["tick_volume"] = 100 + steps
    rates["spread"] = 12
    rates["real_volume"] = 0
    return rates


def make_candles(utc_times: Sequence[str] | pd.DatetimeIndex, base: float = 2000.0) -> pd.DataFrame:
    """Canonical candles (UTC index named ``time``) with valid, distinct OHLC values."""
    # freq=None: stored/loaded data never carries a frequency, so fixtures must not either.
    index = pd.DatetimeIndex(pd.to_datetime(utc_times, utc=True), name="time", freq=None)
    index = index.as_unit("ns")
    steps = np.arange(len(index))
    open_ = base + steps * 0.37 + 0.123
    close = open_ + 0.25
    return pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) + 1.11,
            "low": np.minimum(open_, close) - 0.99,
            "close": close,
            "tick_volume": (100 + steps).astype("int64"),
            "spread": np.full(len(index), 12, dtype="int64"),
            "real_volume": np.zeros(len(index), dtype="int64"),
        },
        index=index,
    )


def make_random_walk_candles(
    start: str = "2024-01-08 00:00",
    days: int = 21,
    seed: int = 7,
    base: float = 2000.0,
    hourly_sigma: float = 0.002,
) -> pd.DataFrame:
    """SYNTHETIC TEST DATA: canonical H1 candles from a seeded random walk.

    Weekends (Saturday, Sunday UTC) and a daily 22:00 UTC break are left out so tests see
    realistic gaps. Never used outside the test suite and never shown as market data.
    """
    rng = np.random.default_rng(seed)
    hours = pd.date_range(start, periods=days * 24, freq="1h", tz="UTC")
    hours = hours[(hours.day_of_week < 5) & (hours.hour != 22)]
    index = pd.DatetimeIndex(hours, name="time", freq=None).as_unit("ns")
    log_ret = rng.normal(0.0, hourly_sigma, len(index))
    close = base * np.exp(np.cumsum(log_ret))
    open_ = np.concatenate([[base], close[:-1]])
    spread_hi = np.abs(rng.normal(0.0, hourly_sigma / 2, len(index))) * close
    spread_lo = np.abs(rng.normal(0.0, hourly_sigma / 2, len(index))) * close
    return pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) + spread_hi,
            "low": np.minimum(open_, close) - spread_lo,
            "close": close,
            "tick_volume": rng.integers(500, 5000, len(index)).astype("int64"),
            "spread": rng.integers(0, 30, len(index)).astype("int64"),
            "real_volume": np.zeros(len(index), dtype="int64"),
        },
        index=index,
    )


# Symbol properties returned by ``FakeMT5.symbol_info`` unless overridden (test values only).
DEFAULT_SYMBOL_PROPS: dict[str, Any] = {
    "digits": 2,
    "point": 0.01,
    "trade_tick_size": 0.01,
    "trade_tick_value": 1.0,
    "trade_contract_size": 100.0,
    "currency_base": "XAU",
    "currency_profit": "USD",
    "spread": 12,
    "spread_float": True,
    "chart_mode": 0,  # SYMBOL_CHART_MODE_BID
    "path": r"Metals\XAUUSD",
    "description": "Gold vs US Dollar",
}
IPC_LOST = (-10004, "No IPC connection")


class FakeMT5:
    """Minimal fake of the MetaTrader5 module. Records calls for assertions.

    Rates can be given per timeframe constant (``rates_by_timeframe``); ``tick`` is the
    attribute dict returned by ``symbol_info_tick``; ``connection_lost = True`` makes every
    call fail like a dead terminal (``None`` + IPC error) until ``initialize`` succeeds
    again with ``restore_on_initialize``.
    """

    TIMEFRAME_M1 = 1
    TIMEFRAME_M5 = 5
    TIMEFRAME_M15 = 15
    TIMEFRAME_M30 = 30
    TIMEFRAME_H1 = 16385
    TIMEFRAME_H4 = 16388
    TIMEFRAME_D1 = 16408

    def __init__(
        self,
        rates: np.ndarray | None = None,
        *,
        symbols: Sequence[str] = ("XAUUSD",),
        visible: bool = True,
        init_ok: bool = True,
        error: tuple[int, str] = (1, "Success"),
        server: str = "TestBroker-Demo",
        tick_time: int | None = None,
        ticks_missing_first: int = 0,
        rates_return_none: bool = False,
        rates_by_timeframe: dict[int, np.ndarray] | None = None,
        symbol_props: dict[str, Any] | None = None,
        tick: dict[str, Any] | None = None,
        connection_lost: bool = False,
        restore_on_initialize: bool = True,
    ) -> None:
        self.rates = rates if rates is not None else np.zeros(0, dtype=MT5_RATE_DTYPE)
        self.rates_by_timeframe = dict(rates_by_timeframe or {})
        self.symbol_props = {**DEFAULT_SYMBOL_PROPS, **(symbol_props or {})}
        self.tick = tick
        self.connection_lost = connection_lost
        self.restore_on_initialize = restore_on_initialize
        self.from_pos_calls: list[tuple[str, int, int, int]] = []
        self.symbols = list(symbols)
        self.visible = visible
        self.init_ok = init_ok
        self.error = error
        self.server = server
        self.tick_time = tick_time
        self.ticks_missing_first = ticks_missing_first
        self.tick_calls = 0
        self.rates_return_none = rates_return_none
        self.init_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.shutdown_calls = 0
        self.selected: list[str] = []
        self.range_calls: list[tuple[datetime, datetime]] = []

    # connection
    def initialize(self, *args: Any, **kwargs: Any) -> bool:
        self.init_calls.append((args, kwargs))
        if self.init_ok and self.restore_on_initialize:
            self.connection_lost = False
        return self.init_ok

    def shutdown(self) -> None:
        self.shutdown_calls += 1

    def last_error(self) -> tuple[int, str]:
        return IPC_LOST if self.connection_lost else self.error

    def account_info(self) -> SimpleNamespace:
        return SimpleNamespace(company="Test Broker Ltd", server=self.server, trade_mode=0)

    def terminal_info(self) -> SimpleNamespace | None:
        if self.connection_lost:
            return None
        return SimpleNamespace(build=5000, connected=True, maxbars=100_000, company="Test Broker")

    # symbols
    def symbol_info(self, name: str) -> SimpleNamespace | None:
        if self.connection_lost or name not in self.symbols:
            return None
        return SimpleNamespace(name=name, visible=self.visible, select=True, **self.symbol_props)

    def symbol_select(self, name: str, enable: bool) -> bool:
        self.selected.append(name)
        return True

    def symbols_get(self, group: str = "*") -> tuple[SimpleNamespace, ...]:
        return tuple(
            SimpleNamespace(name=s)
            for s in self.symbols
            if fnmatch.fnmatch(s.upper(), group.upper())
        )

    def symbol_info_tick(self, name: str) -> SimpleNamespace | None:
        self.tick_calls += 1
        if self.connection_lost:
            return None
        if self.tick_calls <= self.ticks_missing_first:  # symbol just selected: no tick yet
            return None
        if self.tick is not None:
            return SimpleNamespace(**self.tick)
        return SimpleNamespace(time=self.tick_time) if self.tick_time else None

    # rates
    def copy_rates_range(
        self, symbol: str, timeframe: int, date_from: datetime, date_to: datetime
    ) -> np.ndarray | None:
        assert date_from.tzinfo is not None and date_to.tzinfo is not None
        self.range_calls.append((date_from, date_to))
        if self.rates_return_none or self.connection_lost:
            return None
        rates = self.rates_by_timeframe.get(timeframe, self.rates)
        lo, hi = int(date_from.timestamp()), int(date_to.timestamp())
        mask = (rates["time"] >= lo) & (rates["time"] <= hi)
        return rates[mask]

    def copy_rates_from_pos(
        self, symbol: str, timeframe: int, start_pos: int, count: int
    ) -> np.ndarray | None:
        """Latest ``count`` bars ending ``start_pos`` bars before the newest one."""
        self.from_pos_calls.append((symbol, timeframe, start_pos, count))
        if self.rates_return_none or self.connection_lost:
            return None
        rates = self.rates_by_timeframe.get(timeframe, self.rates)
        end = len(rates) - start_pos
        return rates[max(0, end - count) : max(0, end)]


def make_model_settings(root, **overrides):
    """SYNTHETIC TEST SETUP: ``ModelSettings`` for a temporary project tree, tiny fast models."""
    from gold_forecast.data.quality import GapRules
    from gold_forecast.models.inputs import ModelSettings, TuningSettings

    params = {
        "n_estimators": 25,
        "max_depth": 3,
        "learning_rate": 0.1,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "min_child_weight": 1,
        "reg_alpha": 0.0,
        "reg_lambda": 1.0,
        "objective": "reg:squarederror",
        "tree_method": "hist",
        "n_jobs": 1,
    }
    kwargs = dict(
        symbol="XAUUSD",
        timeframe="H1",
        horizons=(1, 4),
        random_seed=42,
        processed_dir=root / "data" / "processed",
        models_dir=root / "artifacts" / "models",
        metrics_dir=root / "artifacts" / "metrics",
        figures_dir=root / "artifacts" / "figures",
        predictions_dir=root / "artifacts" / "predictions",
        gap_rules=GapRules(),
        default_params=params,
        tuning=TuningSettings(
            enabled=True,
            n_iter=2,
            cv_splits=2,
            cv_min_train_fraction=0.5,
            n_validation_candidates=2,
            param_distributions={"max_depth": [2, 3], "n_estimators": [15, 30]},
        ),
    )
    kwargs.update(overrides)
    return ModelSettings(**kwargs)


def make_dl_settings(root, **overrides):
    """SYNTHETIC TEST SETUP: ``DLSettings`` with tiny CPU networks for a temporary project.

    The synthetic candles skip 22:00 UTC daily and whole weekends (UTC); the gap rules
    below classify those as known closures in both EST and EDT so windows can cross them.
    """
    from gold_forecast.data.quality import GapRules
    from gold_forecast.models.deep_learning.settings import (
        ArchConfig,
        DLSettings,
        DLTuningConfig,
        TrainConfig,
    )

    base = make_model_settings(
        root, gap_rules=GapRules(daily_break_hours=(17, 18), weekly_open_hour=20)
    )
    kwargs = dict(
        base=base,
        device="cpu",
        sequence_length=8,
        sequence_lengths=(6, 8),
        train=TrainConfig(epochs=3, batch_size=32, patience=2, scheduler_patience=1),
        arch={
            "lstm": ArchConfig(hidden_size=8, num_layers=1, dropout=0.0),
            "gru": ArchConfig(hidden_size=8, num_layers=1, dropout=0.0),
        },
        tuning=DLTuningConfig(
            enabled=False,
            max_trials=2,
            stages={"sequence_length": {"sequence_length": [6, 8]}},
        ),
    )
    kwargs.update(overrides)
    return DLSettings(**kwargs)


def make_dashboard_settings(root, dl_settings=None, **overrides):
    """SYNTHETIC TEST SETUP: ``DashboardSettings`` for a temporary project tree.

    Every path is absolute under ``root`` (live data in ``root/data/live``, forecast log in
    ``root/artifacts/predictions/live``); models / gap rules come from ``make_dl_settings``.
    """
    from pathlib import Path

    from gold_forecast.config import load_config, load_feature_config
    from gold_forecast.dashboard.settings import DashboardSettings

    root = Path(root)
    dl = dl_settings or make_dl_settings(root)
    config = load_config()
    config["paths"] = {key: str(root / rel) for key, rel in config["paths"].items()}
    rules = dl.base.gap_rules
    config["quality"] = {
        **config["quality"],
        "market_timezone": rules.market_timezone,
        "daily_break_hours": list(rules.daily_break_hours),
        "weekly_close_hour": rules.weekly_close_hour,
        "weekly_open_hour": rules.weekly_open_hour,
    }
    kwargs = dict(
        config=config,
        feature_config=load_feature_config(),
        model=dl.base,
        dl=dl,
        live_data_dir=root / "data" / "live",
        live_predictions_dir=root / "artifacts" / "predictions" / "live",
    )
    kwargs.update(overrides)
    return DashboardSettings(**kwargs)
