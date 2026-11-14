"""Dashboard data layer: source resolution, loading, freshness, cache keys (SYNTHETIC data)."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime

import pandas as pd
import pytest

from fakes import make_dashboard_settings, make_random_walk_candles
from gold_forecast.dashboard import data_service as ds
from gold_forecast.data.dataset import read_frame, write_frame
from gold_forecast.data.quality import GapRules
from gold_forecast.data.storage import write_metadata, write_parquet

# Schedule of base.yaml since April 2026: break 16:00-18:00 New York, Friday close 16:00.
RULES = GapRules("America/New_York", (16, 17), 16, 18)
WED_10 = pd.Timestamp("2026-11-11 10:00", tz="UTC")  # Wednesday, 05:00 New York


# ---------------------------------------------------------------------------
# Freshness
# ---------------------------------------------------------------------------


def test_freshness_fresh_delayed_stale() -> None:
    fresh = ds.assess_freshness(WED_10, datetime(2026, 11, 11, 11, 30, tzinfo=UTC), RULES, 3)
    assert fresh.status == ds.FRESH and fresh.missing_expected_bars == 0
    assert fresh.last_candle_close == WED_10 + pd.Timedelta(hours=1)

    delayed = ds.assess_freshness(WED_10, datetime(2026, 11, 11, 13, 5, tzinfo=UTC), RULES, 3)
    assert delayed.status == ds.DELAYED and delayed.missing_expected_bars == 2  # 11:00, 12:00
    assert not delayed.is_stale

    stale = ds.assess_freshness(WED_10, datetime(2026, 11, 11, 20, 0, tzinfo=UTC), RULES, 3)
    assert stale.status == ds.STALE and stale.is_stale
    assert stale.label == "Stale Data"
    assert stale.missing_expected_bars == 9  # 11:00 .. 19:00 UTC, all trading hours


def test_freshness_does_not_count_known_closures() -> None:
    # Last bar before the weekly close: Friday 15:00 New York = 20:00 UTC (November, EST).
    friday_last = pd.Timestamp("2026-11-13 20:00", tz="UTC")
    saturday = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
    f = ds.assess_freshness(friday_last, saturday, RULES, 3)
    assert f.status == ds.FRESH and f.missing_expected_bars == 0
    assert f.market_now == "weekend"
    # Daily break (16:00-18:00 New York = 21:00-23:00 UTC) is not counted either.
    before_break = pd.Timestamp("2026-11-11 20:00", tz="UTC")
    f = ds.assess_freshness(before_break, datetime(2026, 11, 11, 23, 10, tzinfo=UTC), RULES, 0)
    assert f.status == ds.FRESH
    # Without the schedule the same hours count as missing.
    f = ds.assess_freshness(friday_last, saturday, RULES, 3, use_schedule=False)
    assert f.status == ds.STALE


def test_freshness_real_case_of_this_project() -> None:
    # Data ending Friday 05:00 UTC, looked at on Saturday: 15 trading hours are missing.
    f = ds.assess_freshness(
        pd.Timestamp("2026-11-13 05:00", tz="UTC"),
        datetime(2026, 11, 14, 9, 0, tzinfo=UTC),
        RULES,
        3,
    )
    assert f.status == ds.STALE and f.missing_expected_bars == 15
    assert f.expected_last_open == pd.Timestamp("2026-11-13 20:00", tz="UTC")


def test_freshness_no_data_and_clock_mismatch() -> None:
    now = datetime(2026, 11, 11, 10, 30, tzinfo=UTC)
    assert ds.assess_freshness(None, now, RULES, 3).status == ds.NO_DATA
    # A candle opening at 10:00 has not closed at 10:30: never treated as closed.
    f = ds.assess_freshness(WED_10, now, RULES, 3)
    assert f.status == ds.CLOCK_MISMATCH and f.is_stale


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


def test_missing_dataset_falls_back_to_research_and_reports_missing(tmp_path) -> None:
    settings = make_dashboard_settings(tmp_path)
    res = ds.resolve_data_files(settings)
    assert res.files.source == ds.SOURCE_RESEARCH
    with pytest.raises(ds.DataUnavailableError):
        ds.load_candles(res.files.candles)
    with pytest.raises(ds.DataUnavailableError):
        ds.load_frame(res.files.inference_ready)
    info = ds.describe_source(res, None)
    assert info.n_candles == 0 and info.last_candle is None


def _project_with_cleaned(tmp_path, synthetic_project):
    root = tmp_path / "proj"
    shutil.copytree(synthetic_project, root)
    settings = make_dashboard_settings(root)
    candles = make_random_walk_candles(days=120, seed=11)
    files = ds.research_files(settings)
    write_parquet(candles, files.candles)
    write_metadata(
        {
            "data_end_utc": f"{candles.index[-1]:%Y-%m-%dT%H:%M:%SZ}",
            "source_metadata": {"broker_server": "Test-Server", "broker_company": "Test Ltd"},
        },
        files.candles_metadata,
    )
    return settings, candles


def _write_live(settings, candles, fingerprint: str) -> None:
    research, live = ds.research_files(settings), ds.live_files(settings)
    settings.live_data_dir.mkdir(parents=True)
    write_parquet(candles, live.candles)
    shutil.copy(research.candles_metadata, live.candles_metadata)
    write_frame(read_frame(research.features), live.features)
    inference = read_frame(research.inference_ready)
    write_frame(inference, live.inference_ready)
    record = {
        "status": "success",
        "symbol": settings.symbol,
        "timeframe": settings.timeframe,
        "schema_fingerprint": fingerprint,
        "inference_last_candle_utc": f"{inference.index[-1]:%Y-%m-%dT%H:%M:%SZ}",
        "refreshed_at_utc": "2030-01-01T00:00:00Z",
    }
    ds.live_record_path(settings).write_text(json.dumps(record), encoding="utf-8")


def test_research_source_loads_candles_and_metadata(tmp_path, synthetic_project) -> None:
    settings, candles = _project_with_cleaned(tmp_path, synthetic_project)
    res = ds.resolve_data_files(settings)
    assert res.files.source == ds.SOURCE_RESEARCH
    loaded = ds.load_candles(res.files.candles)
    pd.testing.assert_frame_equal(loaded, candles, check_freq=False)
    info = ds.describe_source(res, loaded)
    assert info.broker_server == "Test-Server" and info.n_candles == len(candles)
    subset = ds.load_frame(res.files.features, ["close", "ema_20", "not_a_column"])
    assert list(subset.columns) == ["close", "ema_20"]
    assert str(subset.index.tz) == "UTC"


def test_live_source_used_only_when_valid(tmp_path, synthetic_project) -> None:
    settings, candles = _project_with_cleaned(tmp_path, synthetic_project)
    fingerprint = ds.trained_schema_fingerprint(settings)
    assert fingerprint
    _write_live(settings, candles, fingerprint)
    assert ds.resolve_data_files(settings).files.source == ds.SOURCE_LIVE

    # Schema differs from the trained one -> ignored, research used, reason given.
    record = json.loads(ds.live_record_path(settings).read_text(encoding="utf-8"))
    ds.live_record_path(settings).write_text(
        json.dumps({**record, "schema_fingerprint": "0000"}), encoding="utf-8"
    )
    res = ds.resolve_data_files(settings)
    assert res.files.source == ds.SOURCE_RESEARCH
    assert any("schema" in n for n in res.notes)

    # Inference file no longer matching its record (interrupted refresh) -> ignored.
    ds.live_record_path(settings).write_text(json.dumps(record), encoding="utf-8")
    live = ds.live_files(settings)
    write_frame(read_frame(live.inference_ready).iloc[:-1], live.inference_ready)
    assert ds.resolve_data_files(settings).files.source == ds.SOURCE_RESEARCH

    # Failed refresh record -> ignored.
    ds.live_record_path(settings).write_text(
        json.dumps({**record, "status": "failed"}), encoding="utf-8"
    )
    assert ds.resolve_data_files(settings).files.source == ds.SOURCE_RESEARCH


def test_file_signature_changes_when_file_changes(tmp_path) -> None:
    """Cache keys are file signatures: a rewritten dataset is never served from cache."""
    path = tmp_path / "x.parquet"
    assert ds.file_signature(path) is None
    candles = make_random_walk_candles(days=3)
    write_parquet(candles, path)
    first = ds.file_signature(path)
    write_parquet(candles.iloc[:-5], path)
    second = ds.file_signature(path)
    assert first is not None and second is not None and first != second
    files = ds.DataFiles(ds.SOURCE_RESEARCH, path, tmp_path / "f", tmp_path / "i")
    before = files.signature()
    write_parquet(candles, path)
    assert files.signature() != before


def test_window_returns_only_real_rows() -> None:
    candles = make_random_walk_candles(days=7)
    end = candles.index[-1]
    view = ds.window(candles, end=end, hours=48)
    assert view.index.max() == end
    assert view.index.min() > end - pd.Timedelta(hours=48)
    assert view.index.isin(candles.index).all()  # nothing filled in the 22:00 / weekend gaps
    assert len(view) < 48
