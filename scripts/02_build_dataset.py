"""Step 2b - Build features, targets and the chronological train/validation/test split.

Flow:
    data/interim/<stem>_cleaned.parquet + .meta.json (read-only, from scripts/02_eda.py)
    -> validate metadata + quality.validate_ohlcv
    -> build_features (price action, trend, momentum, volatility, lag, rolling, time)
    -> make_targets (target_close / target_return at T+1h, T+4h on the UTC timeline)
    -> feature_complete (warm-up excluded) -> supervised + inference_ready datasets
    -> split_dataset (chronological, purge before each boundary)
    -> checks: schema, target alignment, look-ahead recomputation, split leakage
    -> data/processed/<stem>_{features,supervised,inference_ready}.parquet
       data/processed/<stem>_feature_schema.json, data/processed/splits/*.parquet
       artifacts/reports/features/*.json (+ figures in artifacts/figures/features/)

Nothing is trained, scaled or tuned here. MT5 is never contacted; raw/interim files are
only read. Existing outputs with the same names are replaced atomically; other files in
the output folders are left alone.

Usage:
    python scripts/02_build_dataset.py
    python scripts/02_build_dataset.py --check-only     # validate input/config, write nothing
    python scripts/02_build_dataset.py --skip-plots
    python scripts/02_build_dataset.py --config configs/base.yaml --features-config <yaml>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from gold_forecast.config import get_path, load_config, load_feature_config
from gold_forecast.data.cleaning import cleaned_dataset_path, metadata_path_for
from gold_forecast.data.dataset import (
    BuiltDataset,
    DatasetError,
    DatasetSettings,
    build_dataset,
    output_paths,
    save_dataset,
)
from gold_forecast.data.quality import validate_ohlcv
from gold_forecast.data.storage import read_metadata, read_parquet
from gold_forecast.utils.logger import get_logger, log_duration


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Base YAML config (configs/base.yaml)")
    parser.add_argument(
        "--features-config", default=None, help="Feature YAML config (configs/features.yaml)"
    )
    parser.add_argument(
        "--input", default=None, help="Cleaned Parquet (default: data/interim/<stem>_cleaned)"
    )
    parser.add_argument("--skip-plots", action="store_true", help="Do not render figures")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate input and configuration and print the plan; write nothing",
    )
    return parser.parse_args()


def check_input_metadata(meta: dict | None, settings: DatasetSettings) -> list[str]:
    """Blocking problems with the cleaned dataset's provenance."""
    if meta is None:
        return ["Cleaned dataset has no .meta.json; re-run python scripts/02_eda.py"]
    problems = []
    expected = {
        "symbol": settings.symbol,
        "timeframe": settings.timeframe,
        "timezone": "UTC",
        "stage": "interim/cleaned",
    }
    for key, value in expected.items():
        if meta.get(key) != value:
            problems.append(f"metadata {key}={meta.get(key)!r}, expected {value!r}")
    return problems


def print_summary(built: BuiltDataset) -> None:
    sc, schema = built.stage_counts, built.schema
    print("\n=== Dataset build summary ===")
    print(f"Cleaned candles      : {sc['cleaned_candles']:,}")
    print(
        f"Feature complete     : {sc['feature_complete']:,} "
        f"(warm-up {built.feature_summary['warmup_rows']}, incomplete after warm-up "
        f"{built.feature_summary['incomplete_rows_after_warmup']})"
    )
    print(
        f"Features             : {len(schema.feature_columns)} "
        f"({len(schema.required_features)} required, {len(schema.nullable_features)} nullable; "
        f"scale_free set: {len(schema.feature_sets['scale_free'])}); "
        f"schema v{schema.schema_version} {schema.fingerprint}"
    )
    for h, info in built.target_summary["horizons"].items():
        reasons = info["unavailable_by_reason_feature_complete"]
        print(
            f"Target {h:<3}           : {info['available_feature_complete']:,} available / "
            f"{info['feature_complete_rows']:,} feature-complete rows; unavailable {reasons}"
        )
    split = built.split_summary
    print(
        f"Split boundaries     : validation from {split['boundaries']['validation_start_origin']}, "
        f"test from {split['boundaries']['test_start_origin']} (prediction_origin); "
        f"purged {split['purged_samples']}"
    )
    for name, info in split["splits"].items():
        usable = ", ".join(f"{h}h={info[f'n_usable_{h}h']:,}" for h in built.schema.horizons_hours)
        print(
            f"  {name:<10}: {info['n_samples']:>6,} samples ({info['share_of_labelled']:.1%}) "
            f"{info.get('first_candle_open')} -> {info.get('last_candle_open')}; usable {usable}"
        )
    print("Checks:")
    for check in built.checks:
        print(f"  [{'PASS' if check['passed'] else 'FAIL'}] {check['check']}: {check['detail']}")
    for warning in built.warnings:
        print(f"WARNING: {warning}")


def save_figures(built: BuiltDataset, candles, figure_dir: Path, dpi: int) -> list[Path]:
    from gold_forecast.analysis import visualization as viz

    frame = built.features
    jobs = {
        "01_close_ema.png": lambda: viz.plot_price_with_emas(frame, last_bars=24 * 30),
        "02_rsi.png": lambda: viz.plot_indicator(
            frame, "rsi_14", "RSI 14", last_bars=24 * 30, levels=(30, 70)
        ),
        "03_macd.png": lambda: viz.plot_macd(frame, last_bars=24 * 30),
        "04_atr.png": lambda: viz.plot_indicator(
            frame, "atr_14_pct", "ATR 14 / close", percent=True
        ),
        "05_target_returns.png": lambda: viz.plot_target_returns(
            built.supervised, built.schema.horizons_hours
        ),
        "06_feature_correlation.png": lambda: viz.plot_correlation_heatmap(
            built.split.train[built.schema.feature_sets["scale_free"][:25]].corr(),
            title="Correlation of selected scale-free features (train split only)",
        ),
        "07_split_timeline.png": lambda: viz.plot_split_timeline(candles, built.split),
        "08_missing_by_reason.png": lambda: viz.plot_missing_by_reason(built.feature_summary),
    }
    written = []
    for name, make in jobs.items():
        written.append(viz.save_figure(make(), figure_dir / name, dpi=dpi))
    return written


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    level = config["logging"]["level"]
    get_logger("gold_forecast", level)
    logger = get_logger("build_dataset", level)

    try:
        settings = DatasetSettings.from_configs(config, load_feature_config(args.features_config))
    except (KeyError, ValueError, FileNotFoundError) as exc:
        logger.error("Invalid configuration: %s", exc)
        return 1

    interim_dir = get_path(config, "interim_dir")
    source = (
        Path(args.input)
        if args.input
        else cleaned_dataset_path(interim_dir, settings.symbol, settings.timeframe)
    )
    if not source.is_file():
        logger.error(
            "Cleaned dataset not found: %s. Create it first: python scripts/02_eda.py", source
        )
        return 1
    meta = read_metadata(metadata_path_for(source))
    problems = check_input_metadata(meta, settings)
    candles = read_parquet(source)
    quality = validate_ohlcv(candles, bar=settings.bar, rules=settings.gap_rules)
    problems += [f"quality: {msg}" for msg in quality.errors]
    logger.info("Loaded %d cleaned candles from %s", len(candles), source)
    if problems:
        for p in problems:
            logger.error("%s", p)
        return 1

    processed_dir = get_path(config, "processed_dir")
    report_dir = get_path(config, "reports_dir") / "features"
    figure_dir = get_path(config, "figures_dir") / "features"
    if args.check_only:
        print("\n=== Check only (nothing built or written) ===")
        print(f"Input           : {source} ({len(candles):,} candles, quality PASS)")
        print(f"Range (UTC)     : {candles.index[0]} -> {candles.index[-1]}")
        print(
            f"Horizons        : {list(settings.horizons_hours)} h, contiguous="
            f"{settings.require_contiguous}"
        )
        print(f"Split           : {settings.split}")
        print(f"Features        : {json.dumps(settings.features.to_dict())}")
        for name, path in output_paths(processed_dir, settings.symbol, settings.timeframe).items():
            print(f"Would write     : {name:<16} {path}")
        print(f"Reports         : {report_dir}")
        return 0

    try:
        with log_duration(logger, "Dataset build"):
            built = build_dataset(candles, settings)
        print_summary(built)
        save_dataset(built, processed_dir, report_dir)
        if not args.skip_plots:
            dpi = int((config.get("eda") or {}).get("figure_dpi", 130))
            with log_duration(logger, "Figures"):
                figures = save_figures(built, candles, figure_dir, dpi)
            logger.info("Saved %d figure(s) to %s", len(figures), figure_dir)
    except DatasetError as exc:
        logger.error("%s", exc)
        return 1
    except (OSError, ValueError) as exc:
        logger.error("Dataset build failed: %s", exc)
        return 1
    print(f"\nDatasets : {processed_dir}")
    print(f"Reports  : {report_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
