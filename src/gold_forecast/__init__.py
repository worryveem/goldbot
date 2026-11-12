"""Gold Price Prediction - forecasting XAUUSD H1 close prices at T+1H and T+4H.

Package layout:
    config      - load YAML configuration and resolve project paths.
    data        - MT5 data collection, data quality checks, target construction.
    features    - feature engineering on closed H1 candles.
    models      - baseline, XGBoost and recurrent (LSTM / GRU) models.
    evaluation  - forecast error metrics.
    utils       - shared helpers (logging).
"""

__version__ = "0.1.0"
