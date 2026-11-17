"""Walk-forward aggregation, statistics, decision, figures and the research report.

``summarize`` turns the per-fold unit outputs into:

- ``fold_metrics``: one row per (fold, model, horizon) - status (valid / insufficient
  samples / failed / not attempted / data unavailable), MAE vs naive on the same samples,
  improvement, win, return correlations, per-fold DM (secondary);
- ``summary``: one row per (model, horizon) - valid / winning folds, win rate, **pooled**
  MAE (concatenated aligned samples of the valid folds, sample-weighted), pooled
  improvement, pooled correlation, pooled DM (segments = folds), Holm-adjusted p-value
  (exploratory, secondary models), the primary flag;
- ``common``: every model on the samples common to all models (secondary table);
- ``by_year`` / ``by_regime`` / ``leave_one_out``: stability tables.

``write_experiment_outputs`` writes these tables, ``statistics/diebold_mariano.json``,
``decision.json`` (gate of ``decision_rules``), the figures and
``reports/<id>_report.md``. Everything is derived from saved predictions; nothing is
retrained here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.eda import write_json
from gold_forecast.data.targets import PREDICTION_ORIGIN
from gold_forecast.evaluation.compare import assign_regime
from gold_forecast.models.registry import utc_now_iso
from gold_forecast.walk_forward.decision_rules import (
    CandidateEvidence,
    Decision,
    evaluate_decision,
)
from gold_forecast.walk_forward.metrics import (
    align_with_naive,
    fold_win_rate,
    grouped_metrics,
    leave_one_fold_out,
    sample_metrics,
)
from gold_forecast.walk_forward.model_factory import model_name
from gold_forecast.walk_forward.statistical_tests import diebold_mariano, holm_adjust

logger = logging.getLogger(__name__)

METRIC_COLUMNS: tuple[str, ...] = (
    "n",
    "mae",
    "naive_mae",
    "improvement_pct",
    "win",
    "return_corr_pearson",
    "return_corr_spearman",
    "dm_statistic",
    "dm_p_value",
    "dm_valid",
    "error_type",
)


@dataclass
class ExperimentSummary:
    """Tables and statistics over every fold."""

    fold_metrics: pd.DataFrame
    summary: pd.DataFrame
    aligned: pd.DataFrame
    common: pd.DataFrame
    by_year: pd.DataFrame
    by_regime: pd.DataFrame
    leave_one_out: pd.DataFrame
    dm: dict[str, dict[str, Any]]
    decision: Decision
    runtime: pd.DataFrame
    extra: dict[str, Any] = field(default_factory=dict)


def _dm(plan: Any, d: np.ndarray, horizon: int, segments: np.ndarray | None) -> Any:
    st = plan.settings.statistical_test
    return diebold_mariano(
        d,
        lags=st.hac_lags,
        horizon=horizon,
        segments=segments,
        min_samples=st.min_samples,
        distribution=st.p_value_distribution,
    )


def _regime_series(plan: Any) -> pd.Series:
    sup = plan.data.supervised
    return pd.Series(
        sup[plan.regime["feature"]].to_numpy(dtype="float64"),
        index=pd.DatetimeIndex(sup[PREDICTION_ORIGIN]),
    )


def summarize(plan: Any, statuses: dict[str, dict[str, Any]]) -> ExperimentSummary:
    """Aggregate saved unit outputs (see module docstring)."""
    from gold_forecast.walk_forward.runner import load_unit_predictions

    settings = plan.settings
    rules = settings.decision_rules
    min_corr = settings.correlation_min_samples
    regime_values = _regime_series(plan)
    trained = [s for s in plan.specs.values() if s.key != "naive"]
    rows: list[dict[str, Any]] = []
    aligned_parts: list[pd.DataFrame] = []
    runtime_rows: list[dict[str, Any]] = []
    for fold in plan.folds:
        status = statuses.get(fold.fold_id) or {}
        units = status.get("units") or {}
        for name, u in units.items():
            runtime_rows.append(
                {
                    "fold_id": fold.fold_id,
                    "unit": name,
                    "status": u.get("status"),
                    "seconds": u.get("seconds"),
                    "best_epoch": (u.get("info") or {}).get("best_epoch"),
                    "epochs_run": (u.get("info") or {}).get("epochs_run"),
                    "device": str(((u.get("info") or {}).get("device")) or ""),
                }
            )
        thresholds = status.get("regime_thresholds")
        for spec in trained:
            h = spec.horizon
            row: dict[str, Any] = {
                "fold_id": fold.fold_id,
                "fold_label": fold.label,
                "test_start": fold.test_start,
                "test_end": fold.test_end,
                "model_key": spec.key,
                "model_name": spec.name,
                "horizon": h,
                "valid": False,
                "exploratory": spec.exploratory,
            }
            naive = units.get(model_name("naive", h)) or {}
            unit = units.get(spec.name) or {}
            if not plan.available(fold.fold_id, h):
                row["status"] = "unavailable_data"
            elif not unit or not naive:
                row["status"] = "not_attempted"
            elif unit.get("status") == "failed" or naive.get("status") == "failed":
                bad = unit if unit.get("status") == "failed" else naive
                row["status"] = "failed_technical"
                row["error_type"] = bad.get("error_type")
            else:
                pred = load_unit_predictions(plan, fold.fold_id, spec.name)
                base = load_unit_predictions(plan, fold.fold_id, model_name("naive", h))
                al = align_with_naive(pred, base, fold.fold_id)
                al["model_key"] = spec.key
                m = sample_metrics(al, min_corr)
                valid = m["n"] >= rules.min_fold_samples
                dm = _dm(plan, al["loss_differential"].to_numpy(), h, None)
                row.update(m)
                row.update(
                    status="valid" if valid else "insufficient_samples",
                    valid=valid,
                    dm_statistic=dm.statistic,
                    dm_p_value=dm.p_value,
                    dm_valid=dm.valid,
                )
                if valid:
                    regime = (
                        assign_regime(regime_values.reindex(al["prediction_origin"]), thresholds)
                        if thresholds
                        else pd.Series("unknown", index=al.index)
                    )
                    al["regime"] = np.asarray(regime)
                    al["year"] = pd.DatetimeIndex(al["prediction_origin"]).year
                    aligned_parts.append(al)
            rows.append(row)
    fold_metrics = pd.DataFrame(rows)
    for col in METRIC_COLUMNS:  # folds without results still get every column
        if col not in fold_metrics.columns:
            fold_metrics[col] = False if col == "win" else np.nan
    aligned = pd.concat(aligned_parts, ignore_index=True) if aligned_parts else pd.DataFrame()
    order = {f.fold_id: i for i, f in enumerate(plan.folds)}
    if not aligned.empty:
        aligned["_fold_order"] = aligned["fold_id"].map(order)
        aligned = aligned.sort_values(["model_name", "_fold_order", "prediction_origin"])
        aligned = aligned.drop(columns="_fold_order").reset_index(drop=True)

    primary_name = plan.primary["model_name"]
    summary_rows, dm_results = [], {}
    for spec in trained:
        fm = fold_metrics[fold_metrics["model_name"] == spec.name]
        valid = fm[fm["valid"]]
        wr = fold_win_rate(list(valid["win"].astype(bool)))
        entry: dict[str, Any] = {
            "model_key": spec.key,
            "model_name": spec.name,
            "horizon": spec.horizon,
            "is_primary": spec.name == primary_name,
            "role": "primary (confirmatory)"
            if spec.name == primary_name
            else ("exploratory (LSTM)" if spec.exploratory else "secondary"),
            "scheduled_folds": len(plan.folds),
            "unavailable_folds": int((fm["status"] == "unavailable_data").sum()),
            "attempted_folds": int(
                fm["status"].isin(["valid", "insufficient_samples", "failed_technical"]).sum()
            ),
            "technical_failures": int((fm["status"] == "failed_technical").sum()),
            **wr,
        }
        part = aligned[aligned["model_name"] == spec.name] if not aligned.empty else aligned
        if len(part):
            pm = sample_metrics(part, min_corr)
            dm = _dm(
                plan, part["loss_differential"].to_numpy(), spec.horizon, part["fold_id"].to_numpy()
            )
            entry.update(
                pooled_n=pm["n"],
                pooled_mae=pm["mae"],
                pooled_naive_mae=pm["naive_mae"],
                pooled_improvement_pct=pm["improvement_pct"],
                pooled_return_corr_pearson=pm["return_corr_pearson"],
                pooled_return_corr_spearman=pm["return_corr_spearman"],
                pooled_directional_accuracy=pm["directional_accuracy"],
                mean_fold_improvement_pct=float(valid["improvement_pct"].astype(float).mean()),
                median_fold_improvement_pct=float(valid["improvement_pct"].astype(float).median()),
            )
        else:
            dm = _dm(plan, np.array([]), spec.horizon, None)
            entry.update(pooled_n=0, pooled_improvement_pct=None)
        dm_results[spec.name] = dm.to_dict()
        entry.update(
            dm_statistic=dm.statistic,
            dm_p_value=dm.p_value,
            dm_p_value_normal=dm.p_value_normal,
            dm_valid=dm.valid,
            dm_reason=dm.reason,
            dm_mean_loss_differential=dm.mean_loss_differential,
            significant=dm.significant(settings.statistical_test.alpha),
        )
        summary_rows.append(entry)
    summary = pd.DataFrame(summary_rows)
    secondary = {
        r["model_name"]: r["dm_p_value"] for r in summary_rows if r["model_name"] != primary_name
    }
    holm = holm_adjust(secondary)
    summary["holm_p_value_secondary"] = summary["model_name"].map(holm)

    prim = next((r for r in summary_rows if r["model_name"] == primary_name), None)
    if prim is None:
        evidence = CandidateEvidence(
            primary_name,
            plan.primary["horizon"],
            len(plan.folds),
            0,
            0,
            0,
            0,
            None,
            False,
            None,
            "primary candidate was not part of this run",
        )
    else:
        evidence = CandidateEvidence(
            model_name=primary_name,
            horizon=int(prim["horizon"]),
            scheduled_folds=prim["scheduled_folds"],
            attempted_folds=prim["attempted_folds"],
            technical_failures=prim["technical_failures"],
            valid_folds=prim["valid_folds"],
            winning_folds=prim["winning_folds"],
            pooled_improvement_pct=prim.get("pooled_improvement_pct"),
            dm_valid=bool(prim["dm_valid"]),
            dm_p_value=prim["dm_p_value"],
            dm_reason=prim["dm_reason"],
            unavailable_folds=prim["unavailable_folds"],
        )
    decision = evaluate_decision(rules, evidence)
    summary["decision_status"] = np.where(
        summary["is_primary"], str(decision.status), "not a decision input"
    )

    common = common_sample_table(aligned)
    by_year = _grouped(aligned, "year")
    by_regime = _grouped(aligned, "regime")
    loo = []
    for name, g in aligned.groupby("model_name") if not aligned.empty else []:
        t = leave_one_fold_out(g)
        t.insert(0, "model_name", name)
        t.insert(1, "horizon", int(g["horizon"].iloc[0]))
        loo.append(t)
    return ExperimentSummary(
        fold_metrics=fold_metrics,
        summary=summary,
        aligned=aligned,
        common=common,
        by_year=by_year,
        by_regime=by_regime,
        leave_one_out=pd.concat(loo, ignore_index=True) if loo else pd.DataFrame(),
        dm=dm_results,
        decision=decision,
        runtime=pd.DataFrame(runtime_rows),
        extra={"holm_secondary": holm},
    )


def _grouped(aligned: pd.DataFrame, by: str) -> pd.DataFrame:
    if aligned.empty:
        return pd.DataFrame()
    parts = []
    for (name, key, h), g in aligned.groupby(["model_name", "model_key", "horizon"]):
        t = grouped_metrics(g, by)
        t.insert(0, "model_name", name)
        t.insert(1, "model_key", key)
        t.insert(2, "horizon", h)
        parts.append(t)
    return pd.concat(parts, ignore_index=True)


def common_sample_table(aligned: pd.DataFrame) -> pd.DataFrame:
    """Every model on the origins shared by all models of a horizon (per fold)."""
    if aligned.empty:
        return pd.DataFrame()
    rows = []
    for h, g in aligned.groupby("horizon"):
        models = sorted(g["model_name"].unique())
        keys = None
        for _, gm in g.groupby("model_name"):
            k = set(zip(gm["fold_id"], gm["prediction_origin"], strict=True))
            keys = k if keys is None else keys & k
        if not keys:
            continue
        idx = pd.MultiIndex.from_tuples(sorted(keys), names=["fold_id", "prediction_origin"])
        for name in models:
            gm = g[g["model_name"] == name].set_index(["fold_id", "prediction_origin"])
            sub = gm.loc[idx].reset_index()
            m = sample_metrics(sub)
            rows.append(
                {
                    "horizon": h,
                    "model_name": name,
                    "n_common": m["n"],
                    "mae": m["mae"],
                    "naive_mae": m["naive_mae"],
                    "improvement_pct": m["improvement_pct"],
                    "return_corr_pearson": m["return_corr_pearson"],
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _csv(frame: pd.DataFrame, path: Path, guard: Any) -> Path:
    path = guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


def write_experiment_outputs(
    plan: Any, statuses: dict[str, dict[str, Any]], *, skip_plots: bool = False
) -> dict[str, Any]:
    """Summary tables, statistics, decision, figures and the markdown report."""
    paths = plan.paths
    g = paths.guard
    s = summarize(plan, statuses)
    _csv(s.fold_metrics, paths.summary_dir / "fold_metrics.csv", g)
    _csv(s.summary, paths.summary_dir / "summary.csv", g)
    _csv(s.common, paths.summary_dir / "common_sample_summary.csv", g)
    _csv(s.by_year, paths.summary_dir / "by_year.csv", g)
    _csv(s.by_regime, paths.summary_dir / "by_regime.csv", g)
    _csv(s.leave_one_out, paths.summary_dir / "leave_one_fold_out.csv", g)
    _csv(s.runtime, paths.summary_dir / "runtime.csv", g)
    if not s.aligned.empty:
        p = g(paths.summary_dir / "oos_aligned_predictions.parquet")
        s.aligned.to_parquet(p, index=False)
    dm_by_fold = s.fold_metrics[
        [
            c
            for c in (
                "fold_id",
                "model_name",
                "horizon",
                "n",
                "dm_statistic",
                "dm_p_value",
                "dm_valid",
            )
            if c in s.fold_metrics.columns
        ]
    ]
    _csv(dm_by_fold, paths.statistics_dir / "dm_by_fold.csv", g)
    st = plan.settings.statistical_test
    write_json(
        {
            "specification": st.__dict__,
            "loss_differential": "d_t = |actual - naive| - |actual - model| (USD/oz)",
            "hypotheses": "H0: E[d] <= 0 ; H1: E[d] > 0 (model more accurate than naive)",
            "segments": "fold test windows (no autocovariance across folds)",
            "primary_test": plan.primary["model_name"],
            "pooled": s.dm,
            "holm_adjusted_secondary": s.extra["holm_secondary"],
            "note": "per-fold DM p-values are descriptive only and never used for decisions",
        },
        g(paths.statistics_dir / "diebold_mariano.json"),
    )
    decision = {
        **s.decision.to_dict(),
        "decided_at_utc": utc_now_iso(),
        "experiment_id": plan.settings.experiment_id,
        "manifest_sha256": plan.manifest_sha256,
        "rules": plan.settings.decision_rules.__dict__,
        "deployment": "none - walk-forward never updates the production registry or dashboard",
    }
    write_json(decision, g(paths.decision))
    figures: list[Path] = []
    if not skip_plots:
        figures = write_figures(plan, s)
    write_json(
        {"summary": s.summary.to_dict(orient="records"), "figures": [str(f) for f in figures]},
        g(paths.summary_dir / "summary.json"),
    )
    report = render_report(plan, s, statuses, figures)
    out = g(paths.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    logger.info("Decision: %s (%s)", s.decision.status, "; ".join(s.decision.reasons))
    return decision


def write_figures(plan: Any, s: ExperimentSummary) -> list[Path]:
    """The ten walk-forward charts (PNG)."""
    from gold_forecast.analysis.visualization import save_figure
    from gold_forecast.walk_forward import visualization as viz

    d = plan.paths.figures_dir
    g = plan.paths.guard
    out = [save_figure(viz.plot_timeline(plan.folds, plan.periods), g(d / "01_timeline.png"))]
    fm = s.fold_metrics
    if fm.empty or s.aligned.empty:
        return out
    fm = fm.copy()
    for col in ("mae", "naive_mae", "improvement_pct", "return_corr_pearson"):
        if col not in fm.columns:
            fm[col] = np.nan
    charts = [
        ("02_mae_by_fold_xgboost.png", viz.plot_mae_by_fold, (fm, "xgboost_return")),
        ("03_mae_by_fold_gru.png", viz.plot_mae_by_fold, (fm, "gru")),
        ("04_improvement_by_fold.png", viz.plot_improvement_by_fold, (fm,)),
        (
            "05_fold_win_rate.png",
            viz.plot_win_rate,
            (s.summary, plan.settings.decision_rules.minimum_fold_win_rate),
        ),
        ("06_return_correlation_by_fold.png", viz.plot_correlation_by_fold, (fm,)),
        ("07_cumulative_loss_difference.png", viz.plot_cumulative_loss_difference, (s.aligned,)),
        ("08_performance_by_year.png", viz.plot_by_year, (s.by_year,)),
        ("09_performance_by_volatility_regime.png", viz.plot_by_regime, (s.by_regime,)),
        ("10_summary.png", viz.plot_summary, (s.summary, plan.settings.statistical_test.alpha)),
    ]
    for name, fn, args in charts:
        if name.startswith("03") and "gru" not in set(fm["model_key"]):
            continue
        if name.startswith("02") and "xgboost_return" not in set(fm["model_key"]):
            continue
        out.append(save_figure(fn(*args), g(d / name)))
    return out


# ---------------------------------------------------------------------------
# Markdown report (Vietnamese, numbers generated from the saved results)
# ---------------------------------------------------------------------------


def _f(value: Any, pattern: str = "{:.4f}", na: str = "N/A") -> str:
    if value is None:
        return na
    try:
        if not np.isfinite(float(value)):
            return na
    except (TypeError, ValueError):
        return str(value)
    return pattern.format(float(value))


def _table(frame: pd.DataFrame, columns: dict[str, tuple[str, str | None]]) -> str:
    head = "| " + " | ".join(label for label, _ in columns.values()) + " |"
    sep = "|" + "---|" * len(columns)
    lines = [head, sep]
    for _, r in frame.iterrows():
        cells = []
        for col, (_, pattern) in columns.items():
            v = r.get(col)
            cells.append(_f(v, pattern) if pattern else ("" if v is None else str(v)))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


NAMES = {"xgboost_return": "XGBoost Return", "gru": "GRU", "lstm": "LSTM"}


def _stability_text(plan: Any, s: ExperimentSummary) -> list[str]:
    lines = []
    sm = s.summary
    for _, r in sm.iterrows():
        name = f"{NAMES[r['model_key']]} {r['horizon']}H"
        lines.append(
            f"- **{name}**: thắng naive {r['win_rate_fraction']} fold hợp lệ "
            f"({_f(r.get('win_rate'), '{:.0%}')}); pooled improvement "
            f"{_f(r.get('pooled_improvement_pct'), '{:+.3f}%')}; DM p = "
            f"{_f(r.get('dm_p_value'), '{:.4f}')} ({'có' if r['significant'] else 'không'} "
            f"ý nghĩa ở alpha = {plan.settings.statistical_test.alpha})."
        )
    if not s.by_year.empty:
        lines.append("")
        lines.append("Theo năm (pooled improvement %, dấu + = tốt hơn naive):")
        for name, g in s.by_year.groupby("model_name"):
            vals = ", ".join(
                f"{int(y)}: {_f(v, '{:+.2f}%')}"
                for y, v in zip(g["year"], g["improvement_pct"], strict=True)
            )
            pos = int((g["improvement_pct"].astype(float) > 0).sum())
            lines.append(f"- {name}: {vals} ({pos}/{len(g)} năm dương)")
    if not s.leave_one_out.empty:
        lines.append("")
        lines.append("Phụ thuộc vào từng fold (pooled improvement khi bỏ lần lượt 1 fold):")
        for name, g in s.leave_one_out.groupby("model_name"):
            v = g["improvement_pct"].astype(float)
            lines.append(
                f"- {name}: từ {_f(v.min(), '{:+.3f}%')} đến {_f(v.max(), '{:+.3f}%')} "
                f"(dấu thay đổi: {'có' if (v.min() < 0 < v.max()) else 'không'})"
            )
    if not s.by_regime.empty:
        lines.append("")
        lines.append("Theo regime biến động (ATR(14)% tercile, ngưỡng fit trên history của fold):")
        for name, g in s.by_regime.groupby("model_name"):
            vals = ", ".join(
                f"{reg}: {_f(v, '{:+.2f}%')}"
                for reg, v in zip(g["regime"], g["improvement_pct"], strict=True)
            )
            lines.append(f"- {name}: {vals}")
    return lines


def render_report(
    plan: Any, s: ExperimentSummary, statuses: dict[str, dict[str, Any]], figures: list[Path]
) -> str:
    """Markdown research report (numbers only from saved results; no hand-filled value)."""
    m = plan.manifest_content
    st = plan.settings.statistical_test
    rules = plan.settings.decision_rules
    dec = s.decision
    ds = m["dataset"]
    lines = [
        f"# Walk-forward validation - {plan.settings.experiment_id}",
        "",
        f"Tạo lúc {utc_now_iso()} (UTC). Manifest SHA-256: `{plan.manifest_sha256}`.",
        "Báo cáo được sinh tự động từ các prediction out-of-sample đã lưu; không có giá trị "
        "nào được điền tay. Đây là kiểm định **lịch sử** (historical out-of-sample), không "
        "phải final holdout.",
        "",
        "## A. Thiết lập thí nghiệm",
        "",
        f"- Dataset: XAUUSD H1, version `{ds['version']}` (schema `{ds['schema_fingerprint']}`), "
        f"{ds['n_samples']} sample có nhãn, prediction origin {ds['first_origin']} → "
        f"{ds['last_origin']}.",
        "- Broker/server: MetaQuotes-Demo (xem `configs/base.yaml`, giờ server → UTC qua "
        "`Europe/Athens`).",
        f"- Expanding window, train từ {plan.settings.train_start.date()}, "
        f"{len(plan.folds)} fold x {plan.settings.fold_test_months} tháng, purge "
        f"{plan.settings.purge_hours} giờ (UTC thực), internal validation "
        f"{plan.settings.internal_validation_months} tháng cuối của history.",
        f"- Models: {', '.join(sorted(m['models']))}. Hyperparameter **cố định** (đọc từ "
        "registry Prompt #5/#6), không tuning; seed "
        f"{plan.seed}.",
        f"- Primary candidate: **{plan.primary['model_name']}** ({plan.primary['reason']}; "
        f"validation MAE {plan.primary.get('validation_mae')}).",
        f"- Decision rules (khóa trước khi chạy): ≥ {rules.minimum_valid_folds} fold hợp lệ; "
        f"win rate ≥ {rules.minimum_fold_win_rate:.0%}; DM một phía p < {rules.maximum_p_value}; "
        "pooled MAE improvement > 0.",
        f"- DM: loss tuyệt đối, HAC Newey-West Bartlett L = {st.hac_lags}, tự tương quan chỉ "
        f"trong từng fold, p-value {st.p_value_distribution}.",
        f"- Final holdout: {m['final_holdout'].get('status')} - "
        f"{m['final_holdout'].get('reason', '')}",
        "",
        "Lịch fold và việc sử dụng giai đoạn đó trước Prompt #8:",
        "",
        "| Fold | Test window | History end (excl.) | Đã dùng trước đó |",
        "|---|---|---|---|",
    ]
    for f in m["folds"]:
        lines.append(
            f"| {f['fold_id']} | {f['label']} | {f['history_end_exclusive'][:16]} | "
            f"{'; '.join(f['prior_use'])} |"
        )
    lines += ["", "## B. Kết quả từng fold", ""]
    fm = s.fold_metrics.copy()
    for col in ("n", "mae", "naive_mae", "improvement_pct", "return_corr_pearson", "dm_p_value"):
        if col not in fm.columns:
            fm[col] = None
    lines.append(
        _table(
            fm,
            {
                "fold_id": ("Fold", None),
                "fold_label": ("Period", None),
                "model_name": ("Model", None),
                "status": ("Status", None),
                "n": ("N", "{:.0f}"),
                "mae": ("MAE", "{:.4f}"),
                "naive_mae": ("Naive MAE", "{:.4f}"),
                "improvement_pct": ("Improvement %", "{:+.3f}"),
                "win": ("Win", None),
                "return_corr_pearson": ("Return corr", "{:+.4f}"),
                "dm_p_value": ("DM p (fold, phụ)", "{:.3f}"),
            },
        )
    )
    lines += ["", "## C. Kết quả thống kê (pooled, các fold hợp lệ)", ""]
    lines.append(
        _table(
            s.summary,
            {
                "model_name": ("Model", None),
                "role": ("Vai trò", None),
                "valid_folds": ("Valid folds", "{:.0f}"),
                "winning_folds": ("Wins", "{:.0f}"),
                "win_rate": ("Win rate", "{:.1%}"),
                "pooled_mae": ("Pooled MAE", "{:.4f}"),
                "pooled_naive_mae": ("Pooled naive MAE", "{:.4f}"),
                "pooled_improvement_pct": ("Improvement %", "{:+.4f}"),
                "pooled_return_corr_pearson": ("Return corr", "{:+.4f}"),
                "dm_statistic": ("DM stat", "{:+.3f}"),
                "dm_p_value": ("DM p (1 phía)", "{:.4f}"),
                "holm_p_value_secondary": ("Holm p (phụ)", "{:.4f}"),
                "decision_status": ("Decision", None),
            },
        )
    )
    lines += [
        "",
        'Diễn giải: DM p-value là kiểm định một phía H1 "model có expected absolute loss '
        'thấp hơn naive". Chỉ primary candidate là kiểm định confirmatory; các dòng khác là '
        "exploratory (Holm-adjusted p chỉ để tham khảo). Return correlation dương không đồng "
        "nghĩa với lợi nhuận giao dịch.",
    ]
    if not s.common.empty:
        lines += ["", "Bảng phụ - mọi model trên cùng tập sample chung (theo horizon):", ""]
        lines.append(
            _table(
                s.common,
                {
                    "horizon": ("H", "{:.0f}"),
                    "model_name": ("Model", None),
                    "n_common": ("N chung", "{:.0f}"),
                    "mae": ("MAE", "{:.4f}"),
                    "naive_mae": ("Naive MAE", "{:.4f}"),
                    "improvement_pct": ("Improvement %", "{:+.4f}"),
                },
            )
        )
    lines += ["", "## D. Phân tích độ ổn định", ""]
    lines += _stability_text(plan, s)
    lines += ["", "## E. Quyết định cuối cùng (áp dụng quy tắc đã đăng ký)", ""]
    lines.append(f"**{dec.status}** - primary candidate `{dec.model_name}` ({dec.horizon}H).")
    lines.append("")
    lines.append("| Điều kiện | Quan sát | Ngưỡng | Đạt |")
    lines.append("|---|---|---|---|")
    for c in dec.conditions:
        observed = _f(c.observed, "{:.4f}") if isinstance(c.observed, float) else c.observed
        mark = "✔" if c.passed else "✘"
        lines.append(f"| {c.name} | {observed} | {c.threshold} | {mark} |")
    lines.append("")
    lines += [f"- {r}" for r in dec.reasons]
    lines.append("")
    if dec.status == "PASS":
        lines.append(
            "PASS chỉ cho phép bước optimization có kiểm soát (`scripts/08_optimize_models.py`); "
            "không deploy, không đổi model của dashboard, không khẳng định lợi nhuận."
        )
    elif dec.status == "FAIL":
        lines.append(
            "FAIL: chưa đủ bằng chứng theo tiêu chí đã chốt. Không chạy hyperparameter "
            "optimization, không đổi tiêu chí, không thử thêm cấu hình để vượt ngưỡng."
        )
    else:
        lines.append(
            "INCONCLUSIVE: không kết luận PASS, cũng không kết luận về năng lực dự báo; không "
            "chạy optimization. Cần xử lý các lý do ở trên rồi đánh giá bổ sung."
        )
    total = s.runtime["seconds"].astype(float).sum() if not s.runtime.empty else 0.0
    lines += [
        "",
        "## F. Hạn chế của nghiên cứu",
        "",
        "- Dữ liệu một broker (MetaQuotes-Demo); giá/khối lượng tick khác giữa các broker, và "
        "lịch giao dịch broker đổi vào 04/2026.",
        "- Market regime thay đổi (2022 lãi suất tăng, 2024-2026 giá vàng tăng mạnh): kết quả "
        "lịch sử không đảm bảo duy trì trong tương lai.",
        "- Sai số 4H của các origin liên tiếp chồng lấn (overlapping horizons) → tự tương quan; "
        "đã xử lý bằng HAC nhưng ước lượng HAC với mẫu phụ thuộc mạnh vẫn có thể lệch.",
        "- Các fold dùng chung lịch sử (expanding) nên không độc lập; win rate không phải 14 "
        "phép thử độc lập.",
        "- Diebold-Mariano kiểm định độ chính xác *kỳ vọng* trên mẫu này; với mẫu nhỏ hoặc "
        "phụ thuộc mạnh, kích thước kiểm định có thể sai lệch (HLN correction được báo cáo "
        "phụ trong `statistics/diebold_mariano.json`).",
        "- Hyperparameter cố định đã được chọn bằng dữ liệu chồng lên các fold đầu (CV trong "
        "train split của Prompt #5, validation 2024-10→2025-10): các fold đó có selection bias "
        "thuận lợi cho model.",
        "- Các fold sau 2025-10-27 nằm trong test split đã được đánh giá ở Prompt #5/#6; "
        "**không có untouched final holdout**. Cần đánh giá prospectively trên dữ liệu mới.",
        "- MAE thấp hơn không đảm bảo lợi nhuận giao dịch (chi phí, spread, sizing không được "
        "mô hình hoá); dự án không tạo tín hiệu giao dịch.",
        "",
        "## Phụ lục",
        "",
        f"- Tổng thời gian train/predict (tổng các unit): {total / 60:.1f} phút.",
        f"- Biểu đồ: `{plan.paths.figures_dir.as_posix()}` ({len(figures)} file).",
        f"- Bảng: `{plan.paths.summary_dir.as_posix()}`; thống kê: "
        f"`{plan.paths.statistics_dir.as_posix()}`.",
        "",
    ]
    return "\n".join(lines)
