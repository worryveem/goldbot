"""End-to-end dataset build on SYNTHETIC TEST DATA: schema, outputs, immutability."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fakes import make_random_walk_candles
from gold_forecast.data.dataset import (
    DatasetError,
    DatasetSettings,
    build_dataset,
    output_paths,
    read_frame,
    save_dataset,
)
from gold_forecast.data.storage import write_parquet


@pytest.fixture(scope="module")
def candles() -> pd.DataFrame:
    return make_random_walk_candles(days=140, seed=3)


@pytest.fixture(scope="module")
def built(candles: pd.DataFrame):
    return build_dataset(candles, DatasetSettings())


def test_all_checks_pass(built) -> None:
    failed = [c for c in built.checks if not c["passed"]]
    assert not failed, failed
    names = {c["check"] for c in built.checks}
    assert {"target_alignment", "no_lookahead_recompute", "chronological_order"} <= names


def test_no_target_or_metadata_in_feature_columns(built) -> None:
    schema = built.schema
    forbidden = set(schema.target_columns + schema.target_metadata_columns)
    assert not forbidden & set(schema.feature_columns)
    assert not any(c.startswith(("target_", "use_")) for c in schema.feature_columns)
    assert "prediction_origin" not in schema.feature_columns
    for name in ("all", "scale_free"):
        assert not forbidden & set(schema.feature_sets[name])
    assert not any(
        i.scale == "price_level"
        for i in schema.feature_infos
        if i.name in schema.feature_sets["scale_free"]
    )


def test_feature_matrix_is_numeric_without_inf(built) -> None:
    matrix = built.supervised[built.schema.feature_columns]
    assert (matrix.dtypes == "float64").all()
    assert not np.isinf(matrix.to_numpy()).any()
    assert matrix[built.schema.required_features].notna().all().all()


def test_warmup_rows_excluded_and_counted(built, candles) -> None:
    assert built.feature_summary["warmup_rows"] == 199  # EMA 200
    assert built.supervised.index[0] == candles.index[199]
    assert built.stage_counts["not_feature_complete"] == len(candles) - len(built.supervised)


def test_inference_dataset_keeps_latest_candles(built, candles) -> None:
    assert built.inference_ready.index[-1] == candles.index[-1]
    last = built.supervised.loc[candles.index[-1]]
    assert not last["target_available_1h"] and not last["target_available_4h"]
    assert not any(c.startswith("target_") for c in built.inference_ready.columns)
    assert built.inference_ready[built.schema.required_features].notna().all().all()


def test_splits_share_one_schema(built) -> None:
    cols = [list(f.columns) for f in built.split.frames().values()]
    assert cols[0] == cols[1] == cols[2]
    for frame in built.split.frames().values():
        assert built.schema.validate(frame, "split") == []
        assert len(frame) > 0


def test_split_rows_have_a_usable_label(built) -> None:
    for frame in built.split.frames().values():
        assert (frame["use_1h"] | frame["use_4h"]).all()


def test_save_and_reload(built, tmp_path: Path) -> None:
    written = save_dataset(built, tmp_path / "processed", tmp_path / "reports")
    paths = output_paths(tmp_path / "processed", "XAUUSD", "H1")
    assert all(p.is_file() for p in paths.values())
    for name in ("feature_schema", "feature_summary", "target_summary", "split_summary"):
        assert (tmp_path / "reports" / f"{name}.json").is_file()
    train = read_frame(paths["train"])
    pd.testing.assert_frame_equal(train, built.split.train, check_freq=False)
    schema = json.loads(paths["schema"].read_text(encoding="utf-8"))
    assert schema["feature_columns"] == built.schema.feature_columns
    assert schema["fingerprint"] == built.schema.fingerprint
    assert len(written) >= 11


def test_save_refuses_when_a_check_failed(built, tmp_path: Path) -> None:
    built.checks.append({"check": "simulated_failure", "passed": False, "detail": "test"})
    try:
        with pytest.raises(DatasetError):
            save_dataset(built, tmp_path / "p", tmp_path / "r")
        assert not (tmp_path / "p").exists()
    finally:
        built.checks.pop()


def test_build_does_not_modify_candles_or_cleaned_file(candles, tmp_path: Path) -> None:
    cleaned = tmp_path / "interim" / "xauusd_h1_cleaned.parquet"
    write_parquet(candles, cleaned)
    digest = hashlib.sha256(cleaned.read_bytes()).hexdigest()
    before = candles.copy(deep=True)
    built = build_dataset(candles, DatasetSettings(), lookahead=False)
    save_dataset(built, tmp_path / "processed", tmp_path / "reports")
    pd.testing.assert_frame_equal(candles, before)
    assert hashlib.sha256(cleaned.read_bytes()).hexdigest() == digest


def test_settings_from_project_configs() -> None:
    from gold_forecast.config import load_config, load_feature_config

    settings = DatasetSettings.from_configs(load_config(), load_feature_config())
    assert settings.horizons_hours == (1, 4)
    assert settings.require_contiguous
    assert settings.split.purge_gap_hours >= 4
