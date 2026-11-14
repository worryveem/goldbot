"""Dashboard services: everything the Streamlit app needs, without importing Streamlit.

The modules here hold the dashboard's business logic (data sources, model catalogue,
forecasting, live forecast log, model comparison, manual data refresh) as plain
functions and dataclasses, so they are unit-testable and import with the core
dependencies only. ``app/`` contains the Streamlit presentation layer and adds caching.

Nothing in this package trains a model, reads the test split for selection or sends a
trading order.
"""
