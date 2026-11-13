"""Build the modelling datasets: features + targets + chronological split + reports.

``build_dataset(candles, settings)`` (candles = cleaned data from ``data/interim/``):

    build_features            causal feature block with per-feature metadata
    feature_complete          every *required* feature present (warm-up excluded)
    make_targets              clock-aligned targets, contiguous horizon, as_of check
    supervised                feature-complete rows + targets + target metadata
    inference_ready           feature-complete rows, no target needed (latest candles kept)
    split_dataset             chronological split with purge (data/splits.py)
    checks                    schema, target alignment, look-ahead recomputation

Column roles are fixed by ``DatasetSchema``: models must select ``schema.feature_columns``
(or a named feature set) explicitly, never "all numeric columns" - target values, target
times and availability flags live in the same files and would leak the future.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.statistics import describe_series
from gold_forecast.data.quality import GapRules, bar_duration
from gold_forecast.data.splits import (
    SplitResult,
    SplitSettings,
    split_dataset,
    split_summary,
)
from gold_forecast.data.storage import atomic_write, dataset_stem
from gold_forecast.data.targets import (
    PREDICTION_ORIGIN,
    UNAVAILABLE_REASONS,
    make_targets,
    target_available_column_name,
    target_column_name,
    target_metadata_columns,
    target_return_column_name,
    target_time_column_name,
    target_value_columns,
    unavailability_reasons,
)
from gold_forecast.features.base import GROUP_DESCRIPTIONS, FeatureInfo
from gold_forecast.features.build_features import FeatureSettings, build_features

logger = logging.getLogger(__name__)

SOURCE_COLUMNS: tuple[str, ...] = (
    "open",
    "high",
    "low",
    "close",
    "tick_volume",
    "spread",
    "real_volume",
)
FEATURE_COMPLETE = "feature_complete"
TIME_COLUMN = "time"  # candle open time (= candle_open_time); index of every frame


class DatasetError(RuntimeError):
    """Raised when the built dataset fails a blocking check."""


# ---------------------------------------------------------------------------
# Settings and schema
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DatasetSettings:
    """Everything ``build_dataset`` needs."""

    symbol: str = "XAUUSD"
    timeframe: str = "H1"
    horizons_hours: tuple[int, ...] = (1, 4)
    price_column: str = "close"
    require_contiguous: bool = True
    features: FeatureSettings = field(default_factory=FeatureSettings)
    split: SplitSettings = field(default_factory=SplitSettings)
    gap_rules: GapRules = field(default_factory=GapRules)
    random_seed: int = 42

    @property
    def bar(self) -> pd.Timedelta:
        """Bar length of the timeframe."""
        return bar_duration(self.timeframe)

    @classmethod
    def from_configs(cls, config: dict[str, Any], features_cfg: dict[str, Any]) -> DatasetSettings:
        """Build from ``base.yaml`` and ``features.yaml``."""
        target = config["target"]
        if target.get("alignment", "clock") != "clock":
            raise ValueError("Only clock-aligned targets are supported (target.alignment: clock)")
        return cls(
            symbol=config["data"]["symbol"],
            timeframe=config["data"]["timeframe"],
            horizons_hours=tuple(int(h) for h in target["horizons_hours"]),
            price_column=target.get("price_column", "close"),
            require_contiguous=bool(target.get("require_contiguous_hours", True)),
            features=FeatureSettings.from_config(features_cfg),
            split=SplitSettings.from_config(config),
            gap_rules=GapRules.from_config(config.get("quality", {}) or {}),
            random_seed=int(config.get("project", {}).get("random_seed", 42)),
        )


@dataclass
class DatasetSchema:
    """Column roles of the processed datasets (saved as ``feature_schema.json``)."""

    schema_version: int
    symbol: str
    timeframe: str
    horizons_hours: tuple[int, ...]
    feature_infos: list[FeatureInfo]
    target_columns: list[str]
    target_metadata_columns: list[str]
    feature_settings: dict[str, Any] = field(default_factory=dict)

    @property
    def feature_columns(self) -> list[str]:
        """All model input columns, in a fixed order."""
        return [i.name for i in self.feature_infos]

    @property
    def required_features(self) -> list[str]:
        """Features that must be present (non-NaN) in every usable row."""
        return [i.name for i in self.feature_infos if not i.nullable]

    @property
    def nullable_features(self) -> list[str]:
        """Features where NaN is a documented value (time gap / undefined division)."""
        return [i.name for i in self.feature_infos if i.nullable]

    @property
    def feature_sets(self) -> dict[str, list[str]]:
        """Named subsets chosen from feature definitions only (never from target results).

        ``all``: every feature. ``scale_free``: drops USD price-level features, which
        drift with the price level (the test period trades far above the train range).
        """
        return {
            "all": self.feature_columns,
            "scale_free": [i.name for i in self.feature_infos if i.scale != "price_level"],
        }

    @property
    def fingerprint(self) -> str:
        """Short hash of version + ordered feature names (detects schema drift)."""
        payload = json.dumps([self.schema_version, self.feature_columns]).encode()
        return hashlib.sha256(payload).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable schema."""
        return {
            "schema_version": self.schema_version,
            "fingerprint": self.fingerprint,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "index": {
                "name": TIME_COLUMN,
                "meaning": "candle open time (candle_open_time), UTC",
            },
            "prediction_origin": "candle close time = time + 1 bar; features use data up to it",
            "horizons_hours": list(self.horizons_hours),
            "n_features": len(self.feature_columns),
            "feature_columns": self.feature_columns,
            "required_features": self.required_features,
            "nullable_features": self.nullable_features,
            "feature_sets": self.feature_sets,
            "features": [i.to_dict() for i in self.feature_infos],
            "target_columns": self.target_columns,
            "target_metadata_columns": self.target_metadata_columns,
            "never_use_as_features": self.target_columns + self.target_metadata_columns,
            "feature_settings": self.feature_settings,
        }

    def validate(self, frame: pd.DataFrame, kind: str) -> list[str]:
        """Problems of ``frame`` for ``kind`` in {features, supervised, inference, split}."""
        errors: list[str] = []
        leaked = set(self.feature_columns) & set(self.target_columns + self.target_metadata_columns)
        if leaked:
            errors.append(f"Target columns listed as features: {sorted(leaked)}")
        missing = [c for c in self.feature_columns if c not in frame.columns]
        if missing:
            return errors + [f"{kind}: missing feature columns {missing[:5]}..."]
        if not isinstance(frame.index, pd.DatetimeIndex) or str(frame.index.tz) != "UTC":
            errors.append(f"{kind}: index must be a UTC DatetimeIndex")
        matrix = frame[self.feature_columns]
        non_float = [c for c in matrix.columns if matrix[c].dtype != "float64"]
        if non_float:
            errors.append(f"{kind}: non-float64 feature columns {non_float[:5]}")
        values = matrix.to_numpy(dtype="float64")
        if np.isinf(values).any():
            errors.append(f"{kind}: infinite values in features")
        if kind != "features":
            req_nan = frame[self.required_features].isna().sum()
            req_nan = req_nan[req_nan > 0]
            if len(req_nan):
                errors.append(f"{kind}: NaN in required features {req_nan.to_dict()}")
        if kind in ("supervised", "split"):
            absent = [c for c in self.target_columns if c not in frame.columns]
            if absent:
                errors.append(f"{kind}: missing target columns {absent}")
        return errors


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


@dataclass
class BuiltDataset:
    """All products of ``build_dataset``."""

    features: pd.DataFrame
    supervised: pd.DataFrame
    inference_ready: pd.DataFrame
    split: SplitResult
    schema: DatasetSchema
    feature_summary: dict[str, Any] = field(default_factory=dict)
    target_summary: dict[str, Any] = field(default_factory=dict)
    split_summary: dict[str, Any] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stage_counts: dict[str, int] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        """True when every check passed."""
        return all(c["passed"] for c in self.checks)


def feature_complete_mask(frame: pd.DataFrame, infos: list[FeatureInfo]) -> pd.Series:
    """True where every required (non-nullable) feature is present."""
    required = [i.name for i in infos if not i.nullable]
    return frame[required].notna().all(axis=1).rename(FEATURE_COMPLETE)


def build_dataset(
    candles: pd.DataFrame, settings: DatasetSettings | None = None, *, lookahead: bool = True
) -> BuiltDataset:
    """Build features, targets, datasets and the split. ``candles`` is not modified."""
    settings = settings or DatasetSettings()
    bar = settings.bar
    block = build_features(candles, settings.features, bar)
    infos = block.infos
    schema = DatasetSchema(
        schema_version=settings.features.schema_version,
        symbol=settings.symbol,
        timeframe=settings.timeframe,
        horizons_hours=settings.horizons_hours,
        feature_infos=infos,
        target_columns=target_value_columns(settings.horizons_hours, settings.price_column),
        target_metadata_columns=target_metadata_columns(settings.horizons_hours),
        feature_settings=settings.features.to_dict(),
    )
    complete = feature_complete_mask(block.frame, infos)

    # Features file: origin + source OHLCV + features + completeness flag (no targets).
    feature_only = [c for c in block.names if c not in SOURCE_COLUMNS]
    features = pd.concat(
        [
            pd.DataFrame({PREDICTION_ORIGIN: candles.index + bar}, index=candles.index),
            candles[list(SOURCE_COLUMNS)].astype({"tick_volume": "float64", "spread": "float64"}),
            block.frame[feature_only],
            complete,
        ],
        axis=1,
    )

    with_targets = make_targets(
        candles[[settings.price_column]],
        settings.horizons_hours,
        settings.price_column,
        bar=bar,
        require_contiguous=settings.require_contiguous,
    )
    target_cols = schema.target_columns + schema.target_metadata_columns[1:]
    supervised_all = pd.concat(
        [features[[PREDICTION_ORIGIN]], block.frame, with_targets[target_cols]], axis=1
    )
    supervised = supervised_all[complete.to_numpy()].copy()
    supervised[FEATURE_COMPLETE] = True
    inference_ready = features.loc[complete.to_numpy(), [PREDICTION_ORIGIN, *block.names]].copy()

    split = split_dataset(supervised, settings.split)
    built = BuiltDataset(features, supervised, inference_ready, split, schema)
    built.stage_counts = _stage_counts(candles, complete, supervised, split, settings)
    built.feature_summary = feature_summary(block.frame, infos, candles, complete, supervised)
    built.target_summary = target_summary(candles, with_targets, complete, settings)
    built.split_summary = split_summary(split, settings.split)

    built.checks += [
        {
            "check": f"schema_{kind}",
            "passed": not errs,
            "detail": "; ".join(errs)
            or "feature columns present, float64, no Inf"
            + ("" if kind == "features" else ", no NaN in required features"),
        }
        for kind, frame in (
            ("features", features),
            ("supervised", supervised),
            ("inference", inference_ready),
            *((f"split_{n}", f) for n, f in split.frames().items()),
        )
        for errs in [schema.validate(frame, kind.split("_")[0])]
    ]
    built.checks += split.checks
    built.checks.append(target_alignment_check(candles, with_targets, settings))
    if lookahead:
        cutoffs = [
            split.boundaries.validation_start - bar,
            split.boundaries.test_start - bar,
        ]
        built.checks.append(lookahead_check(candles, settings, block.frame, cutoffs))
    built.warnings = _warnings(built, settings)
    return built


def _stage_counts(
    candles: pd.DataFrame,
    complete: pd.Series,
    supervised: pd.DataFrame,
    split: SplitResult,
    settings: DatasetSettings,
) -> dict[str, int]:
    counts = {
        "cleaned_candles": len(candles),
        "feature_complete": int(complete.sum()),
        "not_feature_complete": int((~complete).sum()),
    }
    for h in settings.horizons_hours:
        counts[f"labelled_{h}h"] = int(supervised[target_available_column_name(h)].sum())
    counts["labelled_any"] = len(split.assignment)
    counts["purged"] = int((split.assignment == "purged").sum())
    for name, frame in split.frames().items():
        counts[name] = len(frame)
    return counts


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def target_alignment_check(
    candles: pd.DataFrame, with_targets: pd.DataFrame, settings: DatasetSettings, n: int = 2000
) -> dict[str, Any]:
    """Re-derive targets of random rows by direct timestamp lookup and compare."""
    rng = np.random.default_rng(settings.random_seed)
    close = candles[settings.price_column].astype("float64")
    times = set(candles.index)
    rows = rng.choice(len(candles), size=min(n, len(candles)), replace=False)
    mismatches = 0
    bar = settings.bar
    for h in settings.horizons_hours:
        got_close = with_targets[target_column_name(h, settings.price_column)].to_numpy()
        got_flag = with_targets[target_available_column_name(h)].to_numpy(dtype=bool)
        got_time = pd.DatetimeIndex(with_targets[target_time_column_name(h)])
        needed = range(1, h + 1) if settings.require_contiguous else [h]
        for pos in rows:
            t = candles.index[pos]
            ok = all(t + k * bar in times for k in needed)
            expected = float(close.loc[t + h * bar]) if ok else np.nan
            got = got_close[pos]
            same = (np.isnan(expected) and np.isnan(got)) or expected == got
            if not same or got_flag[pos] != ok or got_time[pos] != t + bar + h * bar:
                mismatches += 1
    return {
        "check": "target_alignment",
        "passed": mismatches == 0,
        "detail": f"{len(rows)} random rows x {len(settings.horizons_hours)} horizons re-derived "
        f"by timestamp lookup (target candle open = t + h, all candles t+1..t+h present); "
        f"{mismatches} mismatch(es)",
    }


def lookahead_check(
    candles: pd.DataFrame,
    settings: DatasetSettings,
    full_features: pd.DataFrame,
    cutoffs: list[pd.Timestamp],
) -> dict[str, Any]:
    """Recompute features on data truncated at each cutoff; earlier rows must not change."""
    details = []
    worst = 0.0
    changed_total = 0
    for cutoff in cutoffs:
        truncated = candles[candles.index <= cutoff]
        partial = build_features(truncated, settings.features, settings.bar).frame
        reference = full_features.loc[partial.index]
        a, b = partial.to_numpy(dtype="float64"), reference.to_numpy(dtype="float64")
        same_nan = np.isnan(a) == np.isnan(b)
        diff = np.where(np.isnan(a) | np.isnan(b), 0.0, np.abs(a - b))
        changed = int((~same_nan).sum() + (diff > 1e-9 * (1 + np.abs(b))).sum())
        worst = max(worst, float(diff.max()) if diff.size else 0.0)
        changed_total += changed
        details.append(f"cutoff {cutoff:%Y-%m-%d %H:%M}Z: {len(partial)} rows, {changed} changed")
    return {
        "check": "no_lookahead_recompute",
        "passed": changed_total == 0,
        "detail": "features recomputed on candles truncated at the split boundaries; "
        + "; ".join(details)
        + f"; max |diff| = {worst:.3g}",
    }


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def missing_by_reason(
    frame: pd.DataFrame, infos: list[FeatureInfo], candles: pd.DataFrame
) -> dict[str, dict[str, int]]:
    """Per feature: NaN counts split into warm-up / time_gap / undefined_division / unexplained."""
    flat = (candles["high"] == candles["low"]).to_numpy()
    out: dict[str, dict[str, int]] = {}
    for info in infos:
        isna = frame[info.name].isna().to_numpy()
        first_valid = int(np.argmax(~isna)) if (~isna).any() else len(isna)
        interior = isna.copy()
        interior[:first_valid] = False
        counts = {"warmup": first_valid, "time_gap": 0, "undefined_division": 0, "unexplained": 0}
        if interior.any():
            if info.nan_reason == "undefined_division":
                counts["undefined_division"] = int((interior & flat).sum())
                counts["unexplained"] = int((interior & ~flat).sum())
                if info.group == "rolling":  # zero std / range over a window, not a flat bar
                    counts["undefined_division"] += counts["unexplained"]
                    counts["unexplained"] = 0
            elif info.gap_aware:
                counts["time_gap"] = int(interior.sum())
            else:
                counts["unexplained"] = int(interior.sum())
        out[info.name] = counts
    return out


def feature_summary(
    frame: pd.DataFrame,
    infos: list[FeatureInfo],
    candles: pd.DataFrame,
    complete: pd.Series,
    supervised: pd.DataFrame,
) -> dict[str, Any]:
    """Feature list, groups, NaN by reason, warm-up and descriptive statistics."""
    missing = missing_by_reason(frame, infos, candles)
    n = len(frame)
    first_complete = int(np.argmax(complete.to_numpy())) if complete.any() else n
    incomplete_after = (~complete.to_numpy())[first_complete:]
    per_feature = []
    for info in infos:
        stats = describe_series(supervised[info.name], quantiles=(0.01, 0.5, 0.99))
        per_feature.append(
            {
                **info.to_dict(),
                "missing_total": int(frame[info.name].isna().sum()),
                "missing_ratio": float(frame[info.name].isna().mean()) if n else 0.0,
                "missing_by_reason": missing[info.name],
                "missing_in_supervised": int(supervised[info.name].isna().sum()),
                "stats_supervised": {
                    k: stats.get(k) for k in ("count", "mean", "std", "min", "max", "quantiles")
                },
            }
        )
    groups: dict[str, Any] = {}
    for info in infos:
        g = groups.setdefault(
            info.group, {"description": GROUP_DESCRIPTIONS[info.group], "features": []}
        )
        g["features"].append(info.name)
    for g in groups.values():
        g["n_features"] = len(g["features"])
    unexplained = {k: v["unexplained"] for k, v in missing.items() if v["unexplained"]}
    return {
        "n_features": len(infos),
        "n_required": sum(not i.nullable for i in infos),
        "n_nullable": sum(i.nullable for i in infos),
        "groups": groups,
        "rows_total": n,
        "warmup_rows": first_complete,
        "max_declared_warmup_bars": max(i.warmup_bars for i in infos),
        "incomplete_rows_after_warmup": int(incomplete_after.sum()),
        "feature_complete_rows": int(complete.sum()),
        "unexplained_missing": unexplained,
        "features": per_feature,
        "note": "Statistics describe the whole supervised dataset (all splits) for "
        "documentation only; any preprocessing must be fitted on train.",
    }


def target_summary(
    candles: pd.DataFrame,
    with_targets: pd.DataFrame,
    complete: pd.Series,
    settings: DatasetSettings,
) -> dict[str, Any]:
    """Target availability and unavailability reasons per horizon, plus return statistics."""
    out: dict[str, Any] = {
        "definition": {
            "target_close_h": "close of the candle opening at t + h hours (t = candle open time)",
            "target_return_h": "target_close_h / close_t - 1",
            "target_time_h": "prediction_origin + h hours (close time of the target candle)",
            "require_contiguous_hours": settings.require_contiguous,
            "alignment": "UTC clock timestamps (no row shift)",
        },
        "horizons": {},
    }
    mask = complete.to_numpy()
    for h in settings.horizons_hours:
        avail = with_targets[target_available_column_name(h)].to_numpy(dtype=bool)
        reasons = unavailability_reasons(
            candles,
            h,
            bar=settings.bar,
            require_contiguous=settings.require_contiguous,
            rules=settings.gap_rules,
        )
        reason_all = reasons.value_counts().to_dict()
        reason_complete = reasons[mask].value_counts().to_dict()
        ret = with_targets[target_return_column_name(h)][avail & mask]
        out["horizons"][f"{h}h"] = {
            "rows_total": len(candles),
            "available_total": int(avail.sum()),
            "available_ratio_total": float(avail.mean()),
            "feature_complete_rows": int(mask.sum()),
            "available_feature_complete": int((avail & mask).sum()),
            "unavailable_feature_complete": int((~avail & mask).sum()),
            "unavailable_by_reason_all_rows": {
                r: int(reason_all.get(r, 0)) for r in UNAVAILABLE_REASONS
            },
            "unavailable_by_reason_feature_complete": {
                r: int(reason_complete.get(r, 0)) for r in UNAVAILABLE_REASONS
            },
            "target_return_stats": describe_series(ret),
        }
    return out


def _warnings(built: BuiltDataset, settings: DatasetSettings) -> list[str]:
    warnings = []
    for check in built.checks:
        if not check["passed"]:
            warnings.append(f"FAILED check {check['check']}: {check['detail']}")
    if built.feature_summary.get("unexplained_missing"):
        warnings.append(
            f"Unexplained NaN in features: {built.feature_summary['unexplained_missing']}"
        )
    incomplete = built.feature_summary.get("incomplete_rows_after_warmup", 0)
    if incomplete:
        warnings.append(
            f"{incomplete} row(s) after warm-up lack a required feature (too few valid 1h "
            "returns in a window) and are excluded"
        )
    train, test = built.split.train, built.split.test
    if len(train) and len(test):
        if test["close"].min() > train["close"].max():
            warnings.append(
                f"Test close range ({test['close'].min():,.2f}-{test['close'].max():,.2f}) lies "
                f"entirely above the train range (max {train['close'].max():,.2f}): price-level "
                "features / targets cannot be learned by extrapolation (trees); prefer "
                "target_return_* and the scale_free feature set"
            )
        ratio = test["return_1h"].std() / train["return_1h"].std()
        if ratio > 1.3 or ratio < 1 / 1.3:
            warnings.append(
                f"1h-return volatility of test / train = {ratio:.2f}: regime shift between splits"
            )
    return warnings


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def output_paths(processed_dir: Path, symbol: str, timeframe: str) -> dict[str, Path]:
    """Locations of every processed file."""
    stem = dataset_stem(symbol, timeframe)
    splits = processed_dir / "splits"
    return {
        "features": processed_dir / f"{stem}_features.parquet",
        "supervised": processed_dir / f"{stem}_supervised.parquet",
        "inference_ready": processed_dir / f"{stem}_inference_ready.parquet",
        "schema": processed_dir / f"{stem}_feature_schema.json",
        "train": splits / "train.parquet",
        "validation": splits / "validation.parquet",
        "test": splits / "test.parquet",
    }


def write_frame(frame: pd.DataFrame, path: Path) -> Path:
    """Write a frame to Parquet with the ``time`` index as the first column (atomic)."""
    table = frame.reset_index(names=TIME_COLUMN)
    atomic_write(path, lambda tmp: table.to_parquet(tmp, engine="pyarrow", index=False))
    return path


def read_frame(path: Path) -> pd.DataFrame:
    """Read a frame written by ``write_frame`` (``time`` back to a UTC index)."""
    table = pd.read_parquet(path, engine="pyarrow")
    frame = table.set_index(TIME_COLUMN)
    frame.index = pd.DatetimeIndex(frame.index).tz_convert("UTC").as_unit("ns")
    return frame


def save_dataset(built: BuiltDataset, processed_dir: Path, report_dir: Path) -> list[Path]:
    """Write datasets, schema and the four JSON reports. Refuses if a check failed."""
    from gold_forecast.analysis.eda import write_json

    if not built.passed:
        failed = [c["check"] for c in built.checks if not c["passed"]]
        raise DatasetError(f"Not saving: failed checks {failed}")
    paths = output_paths(processed_dir, built.schema.symbol, built.schema.timeframe)
    written = [
        write_frame(built.features, paths["features"]),
        write_frame(built.supervised, paths["supervised"]),
        write_frame(built.inference_ready, paths["inference_ready"]),
    ]
    for name, frame in built.split.frames().items():
        written.append(write_frame(frame, paths[name]))
    schema = built.schema.to_dict()
    written.append(write_json(schema, paths["schema"]))
    report_dir.mkdir(parents=True, exist_ok=True)
    written += [
        write_json(schema, report_dir / "feature_schema.json"),
        write_json(
            {
                **built.feature_summary,
                "warnings": built.warnings,
                "stage_counts": built.stage_counts,
            },
            report_dir / "feature_summary.json",
        ),
        write_json(built.target_summary, report_dir / "target_summary.json"),
        write_json(
            {**built.split_summary, "all_checks": built.checks, "warnings": built.warnings},
            report_dir / "split_summary.json",
        ),
    ]
    for p in written:
        logger.info("Saved %s", p)
    return written
