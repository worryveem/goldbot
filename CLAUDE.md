# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Governance (read first)

**[AGENTS.md](AGENTS.md) is the entry point and is binding for Claude Code too.** Before coding, read it and follow its reading order: `docs/STRATEGY_RULES.md` (official strategy rules, LOCKED / PROPOSED / UNRESOLVED), `docs/ENGINEERING_RULES.md`, `docs/DECISIONS.md`, `docs/OPEN_QUESTIONS.md`, `docs/AGENT_HANDOFF.md`. This file holds no strategy rules of its own; if it ever conflicts with `docs/STRATEGY_RULES.md`, that file wins and the conflict goes into `docs/OPEN_QUESTIONS.md`. At the end of each context update `docs/AGENT_HANDOFF.md`, `docs/TEST_REPORT.md` and `docs/ROADMAP.md`.

## Project

Since 2026-11-17 (decision D-001): **Gold Trading Signal Bot** - Dow Theory + Trendline analysis of XAUUSD H1/H4, trade signals sent as Telegram notifications. The earlier research stage (below) forecast XAUUSD H1 close prices at T+1H and T+4H (baseline, XGBoost, LSTM, GRU) with data from the MetaTrader 5 Python API and a Streamlit dashboard; it is kept but not extended (D-002). Windows-first (MT5 only ships Windows wheels). Target runtime is Python 3.11.

Scope limits: never place or send orders to a broker (no MT5 trading functions, no auto-trading). Signal-only architecture is LOCKED (`docs/decisions/DEC-ARCH-002.md`, ARCH-001..008, ENG-53..57): MT5 is a read-only data source, no trading EA/scripts, all strategy logic in Python, Telegram is the official output, backtests are simulation only. Signal/BUY/SELL logic is now in scope but only as specified in `docs/STRATEGY_RULES.md` (the old "no trading signals" limit was superseded by D-001; see Q-001). Do not add Docker, FastAPI, React, databases or other infrastructure unless asked.

Language convention: the user communicates in Vietnamese and wants explanations, README and `docs/` in Vietnamese; identifiers, file names, code comments and docstrings are English.

## Status

Signal bot: Context 00 and Context 01 (Prompts #00–#02: governance, repository audit, technical spec `docs/TECHNICAL_SPEC.md`, data contracts `docs/DATA_CONTRACTS.md`, traceability `docs/RULE_TRACEABILITY.md`) completed, awaiting owner acceptance. Context 02 – Market Data Engine: Prompt #03 implemented `src/gold_forecast/market_data/` (read-only MT5 source + replay source, closed H1/H4 candles, validation with issue codes, H1/H4 sync, ATR per SWING-016 = SMA of 14 TR, quotes with status, analysis manifest; guide `docs/market_data.md`, config `configs/market_data.yaml`, design D-012 PROPOSED); Prompt #04 (test/handoff) is next. No swing / Dow / trendline / entry / risk / Telegram modules exist yet. Strategy rules V1.1 (Swing, Dow, Trendline, Entry, Risk) are LOCKED in `docs/STRATEGY_RULES.md` (DEC-SWING-001, DEC-PACK-DOW-TREND-RISK-2026-11-17); plus DEC-SWING-002 and DEC-AGENT-001 (delegated); remaining open questions (Signal/Telegram/Backtest only) are in `docs/OPEN_QUESTIONS.md`. Live alerts stay disabled until the MT5 ATR parity test passes (SWING-017). The bar grid is checked in broker server time (`quality.misaligned_to_bar_grid`, `validate_ohlcv(grid_clock=)`, `CleaningSettings.broker_clock`): H4 bars open at 00/04/08... server time, not on the UTC 4h grid; H4 is loaded directly from the broker. Keep the server-time -> UTC conversion (`BrokerClock`); MT5 bar and tick times are broker server time (Q-092 closed by DEC-AGENT-001). Current state and next step: `docs/AGENT_HANDOFF.md`; plan: `docs/ROADMAP.md`.

Research stage (finished; walk-forward `wf_v1` decision = FAIL, so `08_optimize_models.py` stays locked). Stages 1-3b are done: infrastructure (`config.py`, `utils/logger.py`, `targets.target_column_name()`), step 01 data collection (`data/mt5_client.py`, `data/quality.py`, `data/storage.py`, `data/collect.py`, `scripts/01_collect_data.py`; guide `docs/data_collection.md`) step 02a cleaning + EDA (`data/cleaning.py`, `analysis/{statistics,eda,visualization}.py`, `scripts/02_eda.py`, `notebooks/01_xauusd_eda.ipynb`; `docs/eda_report.md`) and step 02b features + targets + split (`features/*.py`, `data/{targets,splits,dataset,preprocessing}.py`, `scripts/02_build_dataset.py`, `notebooks/02_feature_engineering.ipynb`, `configs/features.yaml`; `docs/feature_engineering.md`) and stage 4 baseline + XGBoost (`models/{baseline,inputs,xgboost_model,tuning,training,registry,inference}.py`, `evaluation/{metrics,compare,evaluate,visualization}.py`, `scripts/03_train.py`, `scripts/04_evaluate.py`, `notebooks/03_xgboost_training.ipynb`; `docs/xgboost_training.md`). Result of the 2026-11-13 run: the naive baseline was selected for both horizons (XGBoost return models slightly worse, direct-close models fail by extrapolation). The final test evaluation has been recorded (`artifacts/metrics/xgboost/test_evaluation_record.json`), so `03_train.py` refuses to retrain without `--retrain-after-test` — do not bypass it silently. Stage 5 LSTM/GRU is done (`models/deep_learning/`, `evaluation/compare_dl.py`, `scripts/05_train_dl.py`, `scripts/06_evaluate_dl.py`, `notebooks/04_deep_learning.ipynb`, `configs/deep_learning.yaml`; `docs/deep_learning.md`): GRU was selected on validation for both horizons (+0.06% / +0.26% vs naive, not significant) and was ~0.01% worse than naive on test; its test evaluation is recorded too (`artifacts/metrics/deep_learning/test_evaluation_record.json`, same retrain lock via `--retrain-after-test`). Sequence windows count bars and may cross only known closures (the longest gap-free run is 23 bars because of the daily break). Stage 6 Streamlit dashboard is done (`app/streamlit_app.py` + `app/views/` + `app/components/`; logic in `src/gold_forecast/dashboard/`, Streamlit-free; `configs/dashboard.yaml`, `.streamlit/config.toml`; `docs/dashboard.md`): forecasts call `predict_latest(..., models=, loader=)` / `predict_latest_dl(..., models=, checkpoint_loader=)`, best model = recorded validation selection (never test), live forecasts are logged to `artifacts/predictions/live/prediction_history.csv` (only `status == ok`, idempotent id), and the manual refresh writes `data/raw` + `data/live/` only - never `data/interim`, `data/processed` (splits) or models. Stage 7 walk-forward is done (`walk_forward/` package, `scripts/07_walk_forward.py`, `scripts/08_optimize_models.py`, `configs/walk_forward.yaml`, `notebooks/05_walk_forward_analysis.ipynb`; `docs/walk_forward_validation.md`): 14 expanding folds, fixed configs read from the existing registries, everything written under `artifacts/walk_forward/` only (protected files SHA-256 checked before/after). The experiment manifest is locked by content hash: a changed method needs a new `--experiment-id`, never an edit of the locked manifest or the decision rules. `08_optimize_models.py` refuses unless the recorded decision is PASS; there is no untouched final holdout (the Prompt #4 test split was already evaluated).

When implementing placeholders: do not generate fake data, fake CSVs, or tests that only exist to pass. Spec tests for unimplemented functions use `xfail(raises=NotImplementedError, strict=True)` (and `xfail_strict = true` is set globally) — once the function works the test XPASSes and fails, so remove the marker as part of the implementation.

## Commands

```powershell
py -3.11 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -e ".[dev,mt5]"        # extras: dev, mt5, dashboard (streamlit), dl (torch), all
pytest                              # all tests
pytest tests/test_targets.py::test_target_column_name_convention   # single test
ruff check .                        # lint
ruff format .                       # format (CI-style check: ruff format --check .)
python scripts/01_collect_data.py [--config path]   # pipeline steps 01 -> 04
python scripts/02_eda.py [--check-only] [--skip-plots]   # cleaning + EDA -> data/interim, artifacts/{reports,figures}/eda
python scripts/02_build_dataset.py [--check-only] [--skip-plots]   # features + targets + split -> data/processed
python scripts/03_train.py [--check-only] [--no-tune] [--horizon 1]   # baseline + XGBoost -> artifacts/models/xgboost (never reads test)
python scripts/04_evaluate.py [--test] [--latest] [--skip-plots]   # validation report; --test = one-time final test; --latest = forecast JSON
python scripts/05_train_dl.py [--check-only] [--tune] [--model lstm|gru|all] [--horizon 1]   # LSTM/GRU (needs torch; CUDA build for GPU)
python scripts/06_evaluate_dl.py [--test] [--latest] [--skip-plots]   # same protocol as 04, common-sample comparison
python -m streamlit run app/streamlit_app.py   # from the project root (needs .[dashboard], .[dl] for LSTM/GRU)
python scripts/07_walk_forward.py --check-only|--dry-run|--run|--resume|--report-only   # walk-forward (artifacts/walk_forward only)
python scripts/08_optimize_models.py   # refused unless the walk-forward decision is PASS
python scripts/10_market_data.py [--symbol XAUUSDm] [--bars N] [--sync]   # signal bot market data: spec, closed H1/H4, ATR, quote (read-only; --sync updates data/raw)
```

The package must be installed (`pip install -e .`) for tests and scripts to import `gold_forecast`; there is no `sys.path` hacking.

## Architecture

File-based pipeline; each step reads the previous step's output so steps can be re-run independently:

`01_collect_data` (MT5 → `data/raw/`) → `02_eda` (cleaning → `data/interim/<stem>_cleaned.parquet`; EDA → `artifacts/reports/eda/`, `artifacts/figures/eda/`) → `02_build_dataset` (reads `data/interim/`; features + targets + split → `data/processed/`, schema `data/processed/<stem>_feature_schema.json`, reports `artifacts/reports/features/`) → `03_train` (→ `artifacts/models/`) → `04_evaluate` (→ `artifacts/metrics/`, `artifacts/figures/`) → `05_train_dl` / `06_evaluate_dl` (→ `artifacts/models/{lstm,gru}/`, `artifacts/models/deep_learning_registry.json`, `artifacts/{metrics,predictions,figures}/deep_learning/`; reads the saved XGBoost predictions for the common-sample comparison) → Streamlit (`app/`) reads `data/` and `artifacts/`; it writes only the live forecast log and, on a manual refresh, `data/raw` + `data/live/`.

Logic lives in `src/gold_forecast/`; `scripts/` are thin entry points. `docs/architecture.md` has the full design.

Configuration:
- `configs/base.yaml` (data, quality, cleaning, eda, target, split, paths, logging), `configs/features.yaml` (feature parameters only - horizons/split stay in base.yaml), `configs/models.yaml` (naive/XGBoost hyper-parameters + shared `evaluation` options) `configs/deep_learning.yaml` (LSTM/GRU only; seed, horizons and evaluation options are not repeated there) and `configs/dashboard.yaml` (display/runtime options + `paths.live_data_dir` / `live_predictions_dir`) are loaded as plain dicts via `load_config()` / `load_feature_config()` / `load_model_config()` / `load_dl_config()` / `load_dashboard_config()`.
- `quality.daily_break_hours: [16, 17]` / `weekly_close_hour: 16` cover the broker's schedule change of April 2026 (break 16:00-18:00 New York, Friday close 16:00; before: 17:00-18:00 and 17:00). Gap rules only *classify* missing bars.
- Always resolve paths through `config.get_path(config, "raw_dir")` / `resolve_path()`; `PROJECT_ROOT` is derived from the src layout (`parents[2]` of `config.py`) and can be overridden with `GOLD_FORECAST_ROOT`.
- `data.end_date: null` means "now"; use `resolve_date_range()` which returns tz-aware UTC datetimes.
- MT5 credentials come from `.env` (template `.env.example`) via `load_env()`; all optional (default: attach to the logged-in terminal).
- Raw candles in memory: UTC `DatetimeIndex` named `time` (ns), columns `quality.REQUIRED_COLUMNS` (prices float64, volumes int64). On disk: `data/raw/<symbol>_<tf>.{parquet,csv,meta.json}`; read them with `storage.load_candles()` / `read_parquet()` / `read_csv()`. Metadata identity mismatch (broker server, symbol, broker clock, schema) blocks incremental merges.
- Cleaning reads raw rows as stored (`storage.read_*_table`, no de-dup) so duplicates/conflicts are visible; prices are never repaired or filled; outliers are flagged only; any blocking error means `data/interim/` is not written. EDA statistics use the full sample (description only) and must not leak into model inputs. Plotting uses Matplotlib `Figure` objects (no `pyplot` state) with seaborn/plotly imported lazily.
- Server -> UTC conversion goes through `mt5_client.BrokerClock` (`data.broker_timezone` + `data.broker_time_offset_hours`); `null` refuses to collect. Unit tests mock MT5 with `tests/fakes.py::FakeMT5`; real-terminal tests are marked `mt5_live` and run only with `pytest --run-mt5`.

Optional heavy deps (`MetaTrader5`, `torch`, `streamlit`) must be imported lazily inside functions so core modules import with only base dependencies — `test_project_structure.py` imports every core module to enforce this (and imports the torch-free deep learning modules with `torch` blocked). LSTM and GRU live in `models/deep_learning/` and share `base.RecurrentRegressor` (`GoldLSTM` / `GoldGRU` only set `cell_type`); `settings`, `dataset`, `checkpoints` and `evaluation/compare_dl.py` must stay importable without torch.

## Time-series invariants (must hold in all future code)

- Every timestamp is tz-aware UTC. MT5 returns bar times in broker *server* time (often UTC+2/+3 with DST), not UTC; `data.broker_timezone` / `broker_time_offset_hours` must be verified (`--check-only`) before converting.
- Drop the still-forming last candle (`closed_candles_only`).
- Never forward-fill prices across weekends/market breaks (`fill_missing_bars: false`); gaps are detected and reported instead.
- `time` = candle open time; `prediction_origin = time + 1h`. Targets are aligned by clock time (`target.alignment: clock`): `target_close_{h}h(t)` = close of the candle opening at t + h hours, unavailable (NaN, `target_available_{h}h = False`) unless every candle t+1h..t+h exists. Do not use row-based `shift(-h)`. Column names come from the helpers in `data/targets.py`.
- Models must select inputs via the saved schema (`feature_columns` / `feature_sets`), never "all numeric columns": target values, target times and availability flags live in the same files. Filter rows with `use_{h}h` per horizon. Feature windows/lags count bars, not hours (`elapsed_hours_lag_n` gives the real distance); 1h returns across gaps are NaN.
- Splits are chronological on `prediction_origin`, never shuffled; samples within `split.purge_gap_hours >= max(horizons)` before each boundary are purged. Canonical processed data stays unscaled; scaling goes through `data/preprocessing.TrainOnlyScaler` (refuses non-train rows). Features use only bars with open time <= t (right-aligned windows); scalers fit on train only; test set is used once for final reporting.
- Seed everything from `project.random_seed`.

## Conventions

- Every Python file in `src/`, `scripts/`, `app/` needs a module docstring (enforced by a test).
- Ruff: line length 100, `target-version = "py311"`, rules `E,F,W,I,B,UP,N,SIM`. ML-style capital `X` arguments use `# noqa: N803`; scripts are exempt from `N999` because of the `01_` prefixes.
- Generated data (`*.csv`, `*.parquet`) and model artifacts are gitignored; keep the `.gitkeep` files.
