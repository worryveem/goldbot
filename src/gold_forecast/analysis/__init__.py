"""Exploratory analysis of cleaned candles: statistics, EDA tables and charts.

Modules:
    statistics     - pure numerical helpers (gap-aware returns, robust scores, ACF, volatility).
    eda            - EDA tables and the JSON statistics report.
    visualization  - Matplotlib / Seaborn / Plotly charts (libraries imported lazily).

Everything here describes the *whole* dataset and is for research only. Any statistic that
is later reused by a model (scaling, thresholds) must be re-fitted on the training split.
"""
