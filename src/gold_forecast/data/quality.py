"""Data quality checks for OHLCV candle data.

Canonical in-memory format of raw candles (used by every function here):
    - index: ``DatetimeIndex`` named ``time``, timezone-aware **UTC**, candle *open* time,
      sorted ascending, unique;
    - columns, in this order: open, high, low, close (float64),
      tick_volume, spread, real_volume (int64).

Responsibilities:
    - Normalise column order / dtypes and the UTC index (sort, de-duplicate).
    - Keep only closed candles (``open_time + bar_length <= now``).
    - Detect gaps between consecutive candles and classify them as expected
      (weekend, daily break) or unclassified. Gaps are reported, never filled.
    - Build a ``QualityReport`` that separates blocking errors from warnings.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

TIME_COLUMN = "time"
REQUIRED_COLUMNS: tuple[str, ...] = (
    "open",
    "high",
    "low",
    "close",
    "tick_volume",
    "spread",
    "real_volume",
)
PRICE_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close")
NON_NEGATIVE_COLUMNS: tuple[str, ...] = ("tick_volume", "spread", "real_volume")
COLUMN_DTYPES: dict[str, str] = {
    **dict.fromkeys(PRICE_COLUMNS, "float64"),
    **dict.fromkeys(NON_NEGATIVE_COLUMNS, "int64"),
}

# Bar length per MT5 timeframe name.
TIMEFRAME_MINUTES: dict[str, int] = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
}

ONE_HOUR = pd.Timedelta(hours=1)

GAP_COLUMNS = ["gap_start", "gap_end", "gap_hours", "missing_bars", "category"]


class ServerClock(Protocol):
    """Anything that maps UTC timestamps to the broker's server wall-clock.

    Implemented by ``mt5_client.BrokerClock`` (kept as a protocol here to avoid an import
    cycle: ``mt5_client`` depends on this module).
    """

    def utc_index_to_server(self, utc_times: pd.DatetimeIndex) -> pd.DatetimeIndex:
        """Return naive server wall-clock times for UTC timestamps."""
        ...


class QualityError(ValueError):
    """Raised when data fails blocking quality checks. Carries the full report."""

    def __init__(self, report: QualityReport) -> None:
        super().__init__("Data quality validation failed: " + "; ".join(report.errors))
        self.report = report


def bar_duration(timeframe: str) -> pd.Timedelta:
    """Return the bar length of an MT5 timeframe name such as ``"H1"``."""
    try:
        return pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe.upper()])
    except KeyError as exc:
        supported = ", ".join(TIMEFRAME_MINUTES)
        raise ValueError(f"Unsupported timeframe {timeframe!r}; supported: {supported}") from exc


def misaligned_to_bar_grid(
    index: pd.DatetimeIndex, bar: pd.Timedelta, clock: ServerClock | None = None
) -> np.ndarray:
    """Boolean mask of open times that are not on the broker's bar grid.

    MT5 bars are aligned on the broker **server** clock: an H4 bar opens at 00/04/08...
    server time, which is 22:00Z/02:00Z... (UTC+2) or 21:00Z/01:00Z... (UTC+3), so an
    H4 grid must be checked in server time (ENG-25, DEC-PACK §5). With ``clock`` the
    check is done in server time for every bar length; without it the UTC grid is used,
    which is only meaningful for bars of one hour or less (whole-hour broker offsets).
    """
    idx = pd.DatetimeIndex(index)
    if clock is None:
        return np.asarray(idx != idx.floor(bar))
    server = clock.utc_index_to_server(idx)
    return np.asarray(server != server.floor(bar))


def empty_candles() -> pd.DataFrame:
    """Return an empty frame in the canonical format (typed columns, UTC index)."""
    index = pd.DatetimeIndex([], tz="UTC", name=TIME_COLUMN).as_unit("ns")
    return pd.DataFrame(
        {col: pd.Series(dtype=dtype) for col, dtype in COLUMN_DTYPES.items()}, index=index
    )


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with exactly the required columns, in canonical order and dtype.

    Extra columns are dropped. Volume columns are cast to int64 only when that is
    lossless (no NaN); otherwise they are left as float so validation can flag them.
    """
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    out = df.loc[:, list(REQUIRED_COLUMNS)].copy()
    for col in PRICE_COLUMNS:
        out[col] = out[col].astype("float64")
    for col in NON_NEGATIVE_COLUMNS:
        if not out[col].isna().any():
            out[col] = out[col].astype("int64")
    return out


def ensure_utc_index(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with a sorted, de-duplicated, UTC ``DatetimeIndex`` named ``time``.

    - A ``time`` column is moved to the index if present.
    - Naive timestamps are rejected: the time zone is never guessed.
    - Duplicated timestamps keep the **last** occurrence (deterministic: callers
      concatenate ``[old, new]`` so newer data wins) and are logged.
    """
    out = df.set_index(TIME_COLUMN) if TIME_COLUMN in df.columns else df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        raise ValueError("Candle data must be indexed by a DatetimeIndex (or have a 'time' column)")
    if out.index.tz is None:
        raise ValueError("Timestamps are timezone-naive; refusing to guess their time zone")
    # One resolution everywhere (pandas 3 infers s/us/ns from the input) so frames from
    # MT5, CSV and Parquet compare and merge exactly.
    out.index = out.index.tz_convert("UTC").as_unit("ns")
    out.index.name = TIME_COLUMN
    out = out.sort_index(kind="mergesort")  # stable: keeps input order among equal keys
    dup = out.index.duplicated(keep="last")
    if dup.any():
        logger.warning(
            "Dropping %d duplicated timestamp(s), keeping the last occurrence", dup.sum()
        )
        out = out[~dup]
    return out


def drop_unclosed_candles(
    df: pd.DataFrame, now: datetime, bar: pd.Timedelta = ONE_HOUR
) -> pd.DataFrame:
    """Drop candles whose expected close time (open time + bar length) is after ``now``.

    This is not "drop the last row": during a market break the last row is already
    closed and must be kept.
    """
    if now.tzinfo is None:
        raise ValueError("'now' must be timezone-aware (UTC)")
    now_ts = pd.Timestamp(now).tz_convert("UTC")
    closed = (df.index + bar) <= now_ts
    if (~closed).any():
        logger.info("Dropping %d candle(s) that are not closed yet at %s", (~closed).sum(), now_ts)
    return df[closed]


# ---------------------------------------------------------------------------
# Gap detection
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GapRules:
    """Known market closures, expressed in ``market_timezone`` local time.

    ``continuous=True`` describes a 24/7 market (Binance crypto, Q-108): there is no
    closure, so every missing bar is ``unclassified`` (a data gap, never expected).
    """

    market_timezone: str = "America/New_York"
    daily_break_hours: tuple[int, ...] = (17,)
    weekly_close_hour: int = 17  # Friday
    weekly_open_hour: int = 18  # Sunday
    continuous: bool = False

    @classmethod
    def always_open(cls) -> GapRules:
        """24/7 market without sessions (Q-108): no weekend, no daily break, UTC."""
        return cls(market_timezone="UTC", daily_break_hours=(), continuous=True)

    @classmethod
    def from_config(cls, quality_cfg: dict[str, Any]) -> GapRules:
        """Build rules from the ``quality`` section of ``base.yaml`` (defaults if absent)."""
        default = cls()
        return cls(
            market_timezone=quality_cfg.get("market_timezone", default.market_timezone),
            daily_break_hours=tuple(
                quality_cfg.get("daily_break_hours", default.daily_break_hours)
            ),
            weekly_close_hour=quality_cfg.get("weekly_close_hour", default.weekly_close_hour),
            weekly_open_hour=quality_cfg.get("weekly_open_hour", default.weekly_open_hour),
        )

    def categorize(self, times: pd.DatetimeIndex) -> np.ndarray:
        """Per-timestamp category of bar open times that are missing from the data.

        Returns an array of ``"weekend"``, ``"daily_break"`` or ``"unclassified"``.
        """
        if self.continuous:
            return np.full(len(times), "unclassified")
        local = pd.DatetimeIndex(times).tz_convert(self.market_timezone)
        dow, hour = local.day_of_week, local.hour
        in_weekend = (
            ((dow == 4) & (hour >= self.weekly_close_hour))
            | (dow == 5)
            | ((dow == 6) & (hour < self.weekly_open_hour))
        )
        in_daily_break = np.isin(hour, self.daily_break_hours)
        return np.where(
            in_weekend, "weekend", np.where(in_daily_break, "daily_break", "unclassified")
        )

    def classify(self, missing: pd.DatetimeIndex) -> str:
        """Classify a gap from the open times of the bars that are missing in it."""
        categories = self.categorize(missing)
        if len(missing) and bool(np.all(categories != "unclassified")):
            return "weekend" if bool(np.any(categories == "weekend")) else "daily_break"
        return "unclassified"


def detect_gaps(
    df: pd.DataFrame, expected_freq: str | pd.Timedelta = "1h", rules: GapRules | None = None
) -> pd.DataFrame:
    """Return one row per gap between consecutive candles.

    Columns: ``gap_start`` (last candle before the gap), ``gap_end`` (first candle after),
    ``gap_hours`` (distance between the two open times), ``missing_bars`` and
    ``category`` (``weekend`` | ``daily_break`` | ``unclassified``).
    ``df`` must have a sorted, unique UTC index.
    """
    rules = rules or GapRules()
    freq = pd.Timedelta(expected_freq)
    idx = df.index
    if len(idx) < 2:
        return pd.DataFrame(columns=GAP_COLUMNS)
    deltas = idx[1:] - idx[:-1]
    positions = np.flatnonzero(deltas > freq)
    rows = []
    for pos in positions:
        start, end = idx[pos], idx[pos + 1]
        missing = pd.date_range(start + freq, end - freq, freq=freq)
        rows.append(
            {
                "gap_start": start,
                "gap_end": end,
                "gap_hours": (end - start) / pd.Timedelta(hours=1),
                "missing_bars": len(missing),
                "category": rules.classify(missing),
            }
        )
    return pd.DataFrame(rows, columns=GAP_COLUMNS)


# ---------------------------------------------------------------------------
# Validation report
# ---------------------------------------------------------------------------


@dataclass
class QualityReport:
    """Result of ``validate_ohlcv``. ``errors`` block the pipeline, ``warnings`` do not."""

    n_rows: int = 0
    start: pd.Timestamp | None = None
    end: pd.Timestamp | None = None
    n_duplicates: int = 0
    is_sorted: bool = True
    nan_inf_counts: dict[str, int] = field(default_factory=dict)
    n_non_positive_prices: int = 0
    n_ohlc_violations: int = 0
    negative_counts: dict[str, int] = field(default_factory=dict)
    n_unclosed: int = 0
    n_misaligned: int = 0
    gap_counts: dict[str, int] = field(default_factory=dict)
    n_long_unclassified_gaps: int = 0
    gap_examples: list[dict[str, Any]] = field(default_factory=list)
    valid_ratio: float = 0.0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """True when there is no blocking error."""
        return not self.errors

    @property
    def n_gaps(self) -> int:
        """Total number of gaps, all categories."""
        return sum(self.gap_counts.values())

    def raise_if_failed(self) -> None:
        """Raise ``QualityError`` if any blocking error was found."""
        if not self.passed:
            raise QualityError(self)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable summary."""
        return {
            "passed": self.passed,
            "n_rows": self.n_rows,
            "start_utc": _iso(self.start),
            "end_utc": _iso(self.end),
            "n_duplicates": self.n_duplicates,
            "is_sorted": self.is_sorted,
            "nan_inf_counts": self.nan_inf_counts,
            "n_non_positive_prices": self.n_non_positive_prices,
            "n_ohlc_violations": self.n_ohlc_violations,
            "negative_counts": self.negative_counts,
            "n_unclosed": self.n_unclosed,
            "n_misaligned": self.n_misaligned,
            "gap_counts": self.gap_counts,
            "n_long_unclassified_gaps": self.n_long_unclassified_gaps,
            "gap_examples": self.gap_examples,
            "valid_ratio": self.valid_ratio,
            "errors": self.errors,
            "warnings": self.warnings,
            "notes": self.notes,
        }

    def summary_lines(self) -> list[str]:
        """Human-readable summary (no raw data)."""
        lines = [
            f"Result          : {'PASS' if self.passed else 'FAIL'}",
            f"Candles         : {self.n_rows}",
            f"Range (UTC)     : {_iso(self.start)} -> {_iso(self.end)}",
            f"Duplicates      : {self.n_duplicates}",
            f"NaN/Inf values  : {sum(self.nan_inf_counts.values())}",
            f"OHLC violations : {self.n_ohlc_violations}",
            f"Gaps            : {self.n_gaps} {self.gap_counts}",
            f"Valid rows      : {self.valid_ratio:.4%}",
        ]
        lines += [f"ERROR   : {msg}" for msg in self.errors]
        lines += [f"WARNING : {msg}" for msg in self.warnings]
        lines += [f"NOTE    : {msg}" for msg in self.notes]
        if self.gap_examples:
            lines.append("Gap examples (unclassified first):")
            lines += [
                f"  {g['gap_start']} -> {g['gap_end']} ({g['gap_hours']:g} h, {g['category']})"
                for g in self.gap_examples
            ]
        return lines


def validate_ohlcv(
    df: pd.DataFrame,
    *,
    bar: pd.Timedelta = ONE_HOUR,
    now: datetime | None = None,
    rules: GapRules | None = None,
    max_unexpected_gap_hours: float = 3,
    max_examples: int = 10,
    grid_clock: ServerClock | None = None,
) -> QualityReport:
    """Run all quality checks without modifying ``df`` and return a report.

    Blocking errors: empty data, missing columns, non-UTC/naive index, duplicated or
    unsorted timestamps, NaN/Inf, non-positive prices, OHLC inconsistencies, negative
    volume/spread, unclosed candles (when ``now`` is given), timestamps not aligned to
    the bar length. Warnings: unclassified gaps, zero tick volume. ``real_volume == 0``
    is normal for XAUUSD CFDs and only noted.

    The bar-grid check runs in broker server time when ``grid_clock`` is given (needed
    for H4, see ``misaligned_to_bar_grid``); without it, it runs on the UTC grid for bars
    of one hour or less and is skipped (with a note) for longer bars.
    """
    report = QualityReport(n_rows=len(df))
    if df.empty:
        report.errors.append("DataFrame is empty: no candles")
        return report
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        report.errors.append(f"Missing required columns: {missing}")
        return report
    if not isinstance(df.index, pd.DatetimeIndex):
        report.errors.append("Index is not a DatetimeIndex")
        return report
    if df.index.tz is None:
        report.errors.append("Timestamps are timezone-naive (must be UTC)")
        return report
    if str(df.index.tz) != "UTC":
        report.errors.append(f"Timestamps are in {df.index.tz}, not UTC")

    idx = df.index.tz_convert("UTC")
    report.start, report.end = idx.min(), idx.max()

    duplicated = idx.duplicated(keep="first")
    report.n_duplicates = int(duplicated.sum())
    report.is_sorted = bool(idx.is_monotonic_increasing)
    if report.n_duplicates:
        report.errors.append(f"{report.n_duplicates} duplicated timestamp(s)")
    if not report.is_sorted:
        report.errors.append("Timestamps are not sorted ascending")

    values = df[list(REQUIRED_COLUMNS)].apply(pd.to_numeric, errors="coerce").astype("float64")
    not_finite = ~np.isfinite(values)
    report.nan_inf_counts = {c: int(n) for c, n in not_finite.sum().items() if n}
    if report.nan_inf_counts:
        report.errors.append(f"NaN/Inf/non-numeric values: {report.nan_inf_counts}")

    o, h, lo, c = (values[col] for col in PRICE_COLUMNS)
    non_positive = (values[list(PRICE_COLUMNS)] <= 0).any(axis=1)
    report.n_non_positive_prices = int(non_positive.sum())
    if report.n_non_positive_prices:
        report.errors.append(f"{report.n_non_positive_prices} row(s) with price <= 0")

    ohlc_bad = (h < pd.concat([o, c, lo], axis=1).max(axis=1)) | (
        lo > pd.concat([o, c, h], axis=1).min(axis=1)
    )
    report.n_ohlc_violations = int(ohlc_bad.sum())
    if report.n_ohlc_violations:
        report.errors.append(
            f"{report.n_ohlc_violations} row(s) violate high >= max(o,c,l) / low <= min(o,c,h)"
        )

    negative = values[list(NON_NEGATIVE_COLUMNS)] < 0
    report.negative_counts = {col: int(n) for col, n in negative.sum().items() if n}
    if report.negative_counts:
        report.errors.append(f"Negative volume/spread values: {report.negative_counts}")

    row_invalid = not_finite.any(axis=1) | non_positive | ohlc_bad | negative.any(axis=1)
    row_invalid = row_invalid.to_numpy() | duplicated

    if now is not None:
        unclosed = (idx + bar) > pd.Timestamp(now).tz_convert("UTC")
        report.n_unclosed = int(unclosed.sum())
        if report.n_unclosed:
            report.errors.append(f"{report.n_unclosed} candle(s) not closed yet at {now}")
        row_invalid |= unclosed

    if grid_clock is not None or bar <= pd.Timedelta(hours=1):
        misaligned = misaligned_to_bar_grid(idx, bar, grid_clock)
        report.n_misaligned = int(misaligned.sum())
        if report.n_misaligned:
            report.errors.append(
                f"{report.n_misaligned} timestamp(s) not aligned to the {bar} grid "
                "(wrong broker time zone offset?)"
            )
        row_invalid |= misaligned
    else:
        report.notes.append(
            f"Bar-grid check skipped for {bar} bars: needs the broker clock (grid_clock)"
        )

    report.valid_ratio = float(1.0 - row_invalid.mean())

    if report.n_duplicates == 0 and report.is_sorted:
        _add_gap_findings(
            report, df.set_axis(idx), bar, rules, max_unexpected_gap_hours, max_examples
        )
    else:
        report.notes.append("Gap detection skipped because timestamps are not sorted/unique")

    zero_tick = int((values["tick_volume"] == 0).sum())
    if zero_tick:
        report.warnings.append(f"{zero_tick} candle(s) with tick_volume == 0")
    if (values["real_volume"] == 0).all():
        report.notes.append("real_volume is 0 for all candles (normal for XAUUSD CFD feeds)")
    return report


def _add_gap_findings(
    report: QualityReport,
    df: pd.DataFrame,
    bar: pd.Timedelta,
    rules: GapRules | None,
    max_unexpected_gap_hours: float,
    max_examples: int,
) -> None:
    gaps = detect_gaps(df, bar, rules)
    report.gap_counts = {k: int(v) for k, v in gaps["category"].value_counts().items()}
    unclassified = gaps[gaps["category"] == "unclassified"]
    long_unclassified = unclassified[unclassified["gap_hours"] > max_unexpected_gap_hours]
    report.n_long_unclassified_gaps = len(long_unclassified)
    if len(unclassified):
        report.warnings.append(
            f"{len(unclassified)} unclassified gap(s) (holidays, broker outages or missing "
            f"history - not filled); {len(long_unclassified)} longer than "
            f"{max_unexpected_gap_hours} h"
        )
    examples = pd.concat(
        [
            unclassified.sort_values("gap_hours", ascending=False),
            gaps[gaps["category"] != "unclassified"].sort_values("gap_hours", ascending=False),
        ]
    ).head(max_examples)
    report.gap_examples = [
        {
            "gap_start": _iso(row.gap_start),
            "gap_end": _iso(row.gap_end),
            "gap_hours": float(row.gap_hours),
            "missing_bars": int(row.missing_bars),
            "category": row.category,
        }
        for row in examples.itertuples(index=False)
    ]


def _iso(ts: pd.Timestamp | datetime | None) -> str | None:
    """ISO 8601 UTC string with a ``Z`` suffix, or None."""
    if ts is None:
        return None
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
