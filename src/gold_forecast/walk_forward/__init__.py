"""Walk-forward validation (Prompt #8): expanding folds, fixed configurations, DM test, gate.

Modules (all importable without torch; recurrent training imports torch lazily):

- ``config``            settings from ``configs/walk_forward.yaml`` (protocol guards)
- ``fold_generator``    expanding-window fold schedule with purge boundaries
- ``data_preparation``  read-only data loading and per-fold role frames (leakage checks)
- ``model_factory``     frozen hyper-parameters (read from the existing registries) and
                        per-fold fit / predict (naive, XGBoost Return, GRU, LSTM)
- ``metrics``           aligned metrics vs naive, win rate, correlations, pooled tables
- ``statistical_tests`` Diebold-Mariano with a segmented Newey-West variance, Holm
- ``decision_rules``    pre-registered PASS / FAIL / INCONCLUSIVE gate
- ``optimizer``         optimization gate (only after PASS, never on the holdout)
- ``runner``            manifest lock, integrity snapshots, resumable fold loop
- ``visualization``     the ten walk-forward charts
- ``report``            summary tables, decision file and markdown report

Everything is written under ``artifacts/walk_forward/``; production models, registries
and the dashboard selection are never modified.
"""
