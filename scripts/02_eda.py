"""Step 2a - Clean raw XAUUSD H1 candles and run the exploratory data analysis (EDA).

Flow:
    data/raw/<stem>.parquet (CSV fallback) + <stem>.meta.json      (read-only)
    -> clean_candles: schema, missing values, duplicates, OHLC rules, gaps, outlier flags
    -> artifacts/reports/eda/data_quality.json (+ gaps.csv, outlier_candidates.csv)
    -> data/interim/<stem>_cleaned.parquet (+ .meta.json)    only if no blocking error
    -> run_eda -> artifacts/reports/eda/statistics.json + tables/*.csv
    -> artifacts/figures/eda/*.png (+ interactive candlestick .html)

Nothing in data/raw/ is modified. No targets, features or models are built here
(that is scripts/02_build_dataset.py and later steps).

Usage:
    python scripts/02_eda.py                       # full run
    python scripts/02_eda.py --check-only          # quality report on screen, writes nothing
    python scripts/02_eda.py --skip-plots          # no figures
    python scripts/02_eda.py --input data/raw/xauusd_h1.csv --output-dir artifacts
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from gold_forecast.analysis.eda import EdaSettings, run_eda, save_eda_outputs, write_json
from gold_forecast.config import get_path, load_config, resolve_path
from gold_forecast.data.cleaning import (
    CleaningError,
    CleaningResult,
    CleaningSettings,
    clean_candles,
    load_raw_input,
    save_cleaned_dataset,
)
from gold_forecast.utils.logger import get_logger, log_duration


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None, help="Path to base YAML config")
    parser.add_argument(
        "--input", default=None, help="Raw .parquet/.csv file (default: data/raw/<stem>.parquet)"
    )
    parser.add_argument(
        "--symbol", default=None, help="Expected symbol in the metadata (default: data.symbol)"
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Base directory for reports/eda and figures/eda (default: artifacts/)",
    )
    parser.add_argument("--skip-plots", action="store_true", help="Do not render figures")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Only check the data and print the quality report; write nothing",
    )
    return parser.parse_args()


def output_dirs(config: dict, output_dir: str | None) -> tuple[Path, Path]:
    """Return ``(report_dir, figure_dir)`` for the EDA artifacts."""
    if output_dir:
        base = resolve_path(output_dir)
        return base / "reports" / "eda", base / "figures" / "eda"
    return get_path(config, "reports_dir") / "eda", get_path(config, "figures_dir") / "eda"


def save_quality_outputs(result: CleaningResult, report_dir: Path) -> list[Path]:
    """Write the cleaning report and its detail tables."""
    report_dir.mkdir(parents=True, exist_ok=True)
    written = [write_json(result.report.to_dict(), report_dir / "data_quality.json")]
    if not result.gaps.empty:
        gaps = result.gaps.copy()
        for col in ("gap_start", "gap_end"):
            gaps[col] = gaps[col].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        gaps.to_csv(report_dir / "gaps.csv", index=False, lineterminator="\n")
        written.append(report_dir / "gaps.csv")
    if not result.outliers.empty:
        cand = result.outlier_candidates.copy()
        cand.index = cand.index.strftime("%Y-%m-%dT%H:%M:%SZ")
        cand.to_csv(report_dir / "outlier_candidates.csv", lineterminator="\n")
        written.append(report_dir / "outlier_candidates.csv")
    return written


def print_key_statistics(stats: dict) -> None:
    ov, ret, vol = stats["overview"], stats["returns"]["hourly_return"], stats["volatility"]
    print("\n=== EDA summary (from the cleaned data) ===")
    print(f"Candles         : {ov['n_candles']:,} ({ov['start_utc']} -> {ov['end_utc']})")
    print(f"Span            : {ov['span_years']:.2f} years, gaps: {ov['n_gaps']}")
    print(
        f"Close (USD/oz)  : min {ov['close_min']:,.2f}  max {ov['close_max']:,.2f}  "
        f"mean {ov['close_mean']:,.2f}  median {ov['close_median']:,.2f}  "
        f"std {ov['close_std']:,.2f}"
    )
    print(
        f"1h returns      : n={ret['count']:,}  mean {ret['mean']:.5%}  std {ret['std']:.4%}  "
        f"skew {ret['skewness']:.2f}  excess kurtosis {ret['excess_kurtosis']:.1f}"
    )
    print(
        f"Up / down hours : {ret['sign_frequency']['positive']:.2%} / "
        f"{ret['sign_frequency']['negative']:.2%}"
    )
    print(f"Hourly vol      : {vol['overall_hourly_volatility']:.4%} per hour (not annualised)")
    for row in vol["yearly"]:
        print(f"  {row['year']}: {row['volatility']:.4%}  (n={row['n_returns']:,})")


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    level = config["logging"]["level"]
    get_logger("gold_forecast", level)
    logger = get_logger("eda", level)

    try:
        settings = CleaningSettings.from_config(config, symbol=args.symbol)
        eda_settings = EdaSettings.from_config(config)
    except (KeyError, ValueError) as exc:
        logger.error("Invalid configuration: %s", exc)
        return 1
    report_dir, figure_dir = output_dirs(config, args.output_dir)

    try:
        raw = load_raw_input(
            get_path(config, "raw_dir"), settings.symbol, settings.timeframe, args.input
        )
        with log_duration(logger, "Cleaning"):
            result = clean_candles(raw.table, settings, raw.metadata, raw.source)
    except (FileNotFoundError, ValueError, OSError) as exc:
        logger.error("%s", exc)
        return 1

    print("\n=== Data quality / cleaning report ===")
    print(f"Source          : {raw.source} ({raw.file_format})")
    for line in result.report.summary_lines():
        print(f"  {line}")

    if args.check_only:
        print("\n--check-only: nothing was written.")
        return 0 if result.report.passed else 1

    try:
        for path in save_quality_outputs(result, report_dir):
            logger.info("Saved %s", path)
        if not result.report.passed:
            logger.error(
                "Blocking data problems - cleaned dataset and EDA NOT exported. See %s",
                report_dir / "data_quality.json",
            )
            return 1
        save_cleaned_dataset(result, get_path(config, "interim_dir"))

        with log_duration(logger, "EDA"):
            eda = run_eda(result.data, eda_settings, result.gaps, settings.bar)
            save_eda_outputs(eda, report_dir)
        if not args.skip_plots:
            from gold_forecast.analysis.visualization import generate_eda_figures

            with log_duration(logger, "Figures"):
                figures = generate_eda_figures(
                    result.data,
                    eda.tables,
                    eda.features,
                    result.outliers,
                    figure_dir,
                    candlestick_bars=eda_settings.candlestick_bars,
                    dpi=eda_settings.figure_dpi,
                )
            logger.info("Saved %d figure(s) to %s", len(figures), figure_dir)
    except CleaningError as exc:
        logger.error("%s", exc)
        return 1
    except (OSError, ValueError) as exc:
        logger.error("Failed while writing outputs: %s", exc)
        return 1

    print_key_statistics(eda.statistics)
    print(f"\nReports : {report_dir}")
    if not args.skip_plots:
        print(f"Figures : {figure_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
