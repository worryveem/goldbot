"""Fair comparison of LSTM / GRU with the naive baseline and XGBoost (same samples only).

LSTM / GRU lose samples that XGBoost keeps (a window needs ``L`` valid past bars), and two
recurrent models with different sequence lengths keep different samples. Comparing MAEs
over different sample sets is meaningless, so per horizon:

1. take the **intersection** of the ``prediction_origin`` values of every model compared;
2. check that all models agree on ``target_time``, ``current_close`` and ``actual_close``
   at those origins (same source / broker / target definition) - otherwise raise;
3. restrict every prediction frame to the intersection and **recompute** all metrics there
   (XGBoost predictions are read from the files written in steps 03 / 04 - never refitted;
   the naive forecast is recomputed exactly: ``predicted_close = current_close``).

``compare_models`` (Prompt #5) then refuses any frame whose samples differ, so a mismatch
cannot slip through.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.evaluation.compare import compare_models, model_key, model_key_rank
from gold_forecast.models.registry import baseline_name, read_predictions

logger = logging.getLogger(__name__)

REFERENCE_KEYS: tuple[str, ...] = ("xgb_direct", "xgb_return")


def naive_from(frame: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Persistence forecast on exactly the rows of ``frame``."""
    out = frame.copy()
    out["predicted_close"] = out["current_close"].astype("float64")
    out["predicted_return"] = 0.0
    out["error"] = out["predicted_close"] - out["actual_close"]
    out["absolute_error"] = out["error"].abs()
    out["model_name"] = baseline_name(horizon)
    out["objective"] = "persistence"
    return out


def load_reference_predictions(
    paths: Any, horizons: Iterable[int], split: str
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Saved XGBoost prediction files of ``split`` (missing files are reported, not faked)."""
    frames, notes = {}, []
    for h in horizons:
        for key in REFERENCE_KEYS:
            name = f"{key}_{h}h"
            path = paths.reference_predictions(name, split)
            if not path.is_file():
                notes.append(f"{name}: no saved {split} predictions ({path}); not compared")
                continue
            frame = read_predictions(path)
            if set(frame["split"].unique()) != {split}:
                raise ValueError(f"{path}: rows of another split")
            frames[name] = frame
    return frames, notes


def common_samples(
    frames: dict[str, pd.DataFrame],
) -> tuple[dict[str, pd.DataFrame], dict[int, dict[str, Any]]]:
    """Restrict frames to the per-horizon intersection of prediction origins."""
    by_h: dict[int, dict[str, pd.DataFrame]] = {}
    for name, f in frames.items():
        hs = f["horizon"].unique()
        if len(hs) != 1:
            raise ValueError(f"{name}: prediction frame mixes horizons")
        by_h.setdefault(int(hs[0]), {})[name] = f
    out: dict[str, pd.DataFrame] = {}
    report: dict[int, dict[str, Any]] = {}
    for h, group in sorted(by_h.items()):
        common: pd.DatetimeIndex | None = None
        for f in group.values():
            origins = pd.DatetimeIndex(f["prediction_origin"])
            common = origins if common is None else common.intersection(origins)
        assert common is not None
        common = common.sort_values()
        if len(common) == 0:
            raise ValueError(f"{h}h: the compared models share no sample")
        reference = None
        for name, f in group.items():
            sub = f.set_index(pd.DatetimeIndex(f["prediction_origin"])).loc[common]
            sub = sub.reset_index(drop=True)
            if reference is None:
                reference = sub
            else:
                for col in ("target_time", "current_close", "actual_close"):
                    a, b = reference[col], sub[col]
                    same = (
                        pd.DatetimeIndex(a).equals(pd.DatetimeIndex(b))
                        if col == "target_time"
                        else np.allclose(a.to_numpy(float), b.to_numpy(float), rtol=0, atol=1e-9)
                    )
                    if not same:
                        raise ValueError(
                            f"{h}h: {name} disagrees with the other models on {col}; "
                            "models were not built from the same data"
                        )
            out[name] = sub
        report[h] = {
            "n_common": len(common),
            "first_origin": str(common.min()),
            "last_origin": str(common.max()),
            "n_own": {name: len(f) for name, f in group.items()},
            "dropped_from_own": {name: len(f) - len(common) for name, f in group.items()},
        }
    return out, report


def compare_on_common_samples(
    dl_frames: dict[str, pd.DataFrame],
    reference_frames: dict[str, pd.DataFrame],
    zero_tolerance: float = 0.0,
) -> tuple[pd.DataFrame, list[pd.DataFrame], dict[int, dict[str, Any]]]:
    """Comparison table (naive + XGBoost + LSTM / GRU) on the common samples per horizon."""
    frames = {**reference_frames, **dl_frames}
    aligned, report = common_samples(frames)
    predictions = []
    for h in sorted(report):
        group = {n: f for n, f in aligned.items() if int(f["horizon"].iloc[0]) == h}
        predictions.append(naive_from(next(iter(group.values())), h))
        predictions += sorted(
            group.values(), key=lambda f: model_key_rank(model_key(f["model_name"].iloc[0]))
        )
    comparison = compare_models(predictions, zero_tolerance)
    return comparison, predictions, report
