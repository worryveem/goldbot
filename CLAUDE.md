# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Research project forecasting XAUUSD H1 close prices at T+1H and T+4H (baseline, XGBoost, LSTM, GRU), with data from the MetaTrader 5 Python API and a Streamlit dashboard. Windows-first (MT5 only ships Windows wheels). Target runtime is Python 3.11.

Scope limits: no trading signals, BUY/SELL logic or order placement. Do not add Docker, FastAPI, React, databases or other infrastructure unless asked.

Language convention: the user communicates in Vietnamese and wants explanations, README and `docs/` in Vietnamese; identifiers, file names, code comments and docstrings are English.

## Status

Stages 1-3a are done: infrastructure (`config.py`, `utils/logger.py`, `targets.target_column_name()`), step 01 data collection (`data/mt5_client.py`, `data/quality.py`, `data/storage.py`, `data/collect.py`, `scripts/01_collect_data.py`; guide `docs/data_collection.md`) and step 02a cleaning + EDA (`data/cleaning.py`, `analysis/{statistics,eda,visualization}.py`, `scripts/02_eda.py`, `notebooks/01_xauusd_eda.ipynb`; methods and real findings in `docs/eda_report.md`). Everything else raises `NotImplementedError` naming the roadmap step that will implement it; scripts `02_build_dataset`, 03, 04 load config, log, then raise. Next step: features + targets + split (`02_build_dataset` reads `data/interim/<stem>_cleaned.parquet`).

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
streamlit run app/streamlit_app.py
```

The package must be installed (`pip install -e .`) for tests and scripts to import `gold_forecast`; there is no `sys.path` hacking.

## Architecture

File-based pipeline; each step reads the previous step's output so steps can be re-run independently:

`01_collect_data` (MT5 → `data/raw/`) → `02_eda` (cleaning → `data/interim/<stem>_cleaned.parquet`; EDA → `artifacts/reports/eda/`, `artifacts/figures/eda/`) → `02_build_dataset` (reads `data/interim/`; features + targets + split → `data/processed/`) → `03_train` (→ `artifacts/models/`) → `04_evaluate` (→ `artifacts/metrics/`, `artifacts/figures/`) → Streamlit reads `data/` and `artifacts/` only.

Logic lives in `src/gold_forecast/`; `scripts/` are thin entry points. `docs/architecture.md` has the full design.

Configuration:
- `configs/base.yaml` (data, quality, target, split, paths, logging) and `configs/models.yaml` (hyper-parameters) are loaded as plain dicts via `gold_forecast.config.load_config()` / `load_model_config()`.
- Always resolve paths through `config.get_path(config, "raw_dir")` / `resolve_path()`; `PROJECT_ROOT` is derived from the src layout (`parents[2]` of `config.py`) and can be overridden with `GOLD_FORECAST_ROOT`.
- `data.end_date: null` means "now"; use `resolve_date_range()` which returns tz-aware UTC datetimes.
- MT5 credentials come from `.env` (template `.env.example`) via `load_env()`; all optional (default: attach to the logged-in terminal).
- Raw candles in memory: UTC `DatetimeIndex` named `time` (ns), columns `quality.REQUIRED_COLUMNS` (prices float64, volumes int64). On disk: `data/raw/<symbol>_<tf>.{parquet,csv,meta.json}`; read them with `storage.load_candles()` / `read_parquet()` / `read_csv()`. Metadata identity mismatch (broker server, symbol, broker clock, schema) blocks incremental merges.
- Cleaning reads raw rows as stored (`storage.read_*_table`, no de-dup) so duplicates/conflicts are visible; prices are never repaired or filled; outliers are flagged only; any blocking error means `data/interim/` is not written. EDA statistics use the full sample (description only) and must not leak into model inputs. Plotting uses Matplotlib `Figure` objects (no `pyplot` state) with seaborn/plotly imported lazily.
- Server -> UTC conversion goes through `mt5_client.BrokerClock` (`data.broker_timezone` + `data.broker_time_offset_hours`); `null` refuses to collect. Unit tests mock MT5 with `tests/fakes.py::FakeMT5`; real-terminal tests are marked `mt5_live` and run only with `pytest --run-mt5`.

Optional heavy deps (`MetaTrader5`, `torch`, `streamlit`) must be imported lazily inside functions so core modules import with only base dependencies — `test_project_structure.py` imports every core module to enforce this. LSTM and GRU share one module (`models/lstm_model.py`) selected by `cell_type`.

## Time-series invariants (must hold in all future code)

- Every timestamp is tz-aware UTC. MT5 returns bar times in broker *server* time (often UTC+2/+3 with DST), not UTC; `data.broker_timezone` / `broker_time_offset_hours` must be verified (`--check-only`) before converting.
- Drop the still-forming last candle (`closed_candles_only`).
- Never forward-fill prices across weekends/market breaks (`fill_missing_bars: false`); gaps are detected and reported instead.
- Targets are aligned by clock time (`target.alignment: clock`): `target_close_{h}h(t) = close at t + h hours`, NaN (row dropped) if that bar doesn't exist. Do not use row-based `shift(-h)`. Column names come from `target_column_name()`.
- Splits are chronological, never shuffled, with `split.purge_gap_hours >= max(horizons)` between train/validation/test. Features use only bars with open time <= t (right-aligned windows); scalers fit on train only; test set is used once for final reporting.
- Seed everything from `project.random_seed`.

## Conventions

- Every Python file in `src/`, `scripts/`, `app/` needs a module docstring (enforced by a test).
- Ruff: line length 100, `target-version = "py311"`, rules `E,F,W,I,B,UP,N,SIM`. ML-style capital `X` arguments use `# noqa: N803`; scripts are exempt from `N999` because of the `01_` prefixes.
- Generated data (`*.csv`, `*.parquet`) and model artifacts are gitignored; keep the `.gitkeep` files.
