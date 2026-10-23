# Continuing DrawBot

Use this existing checkout. Cloud tasks are already isolated; do not create a Git worktree unless the user asks.

Read README.md, docs/EVALUATION_PROTOCOL.md, docs/SOURCES.md, docs/SPORTBOT_AUDIT.md and reports/RESEARCH.md before research changes. Exactly nine competitions are in scope; only EN2, FR2 and IT2 currently have verified training data. Never edit Sportbot or depend on its checkout.

Preserve raw bytes and acquisition manifests. Do not invent fixtures, scores, odds or collection timestamps. Synthetic data belongs only in isolated tests. Keep whole-date feature cutoffs; unknown kickoff zones cannot be relabelled UTC. Never fit, calibrate or choose models using the final test. Changing the research protocol requires a new documented experiment, not tuning against reported final scores.

Run `.venv/bin/python -m pytest -q` on Linux. The real-data replay test exercises normalization, fitting and forecast generation. `python -m drawbot evaluate` reproduces the frozen research protocol; use `python -m drawbot train` for a deployment refresh without reopening the final test. Do not claim calibration or profit without measured evidence. Only RESEARCH/PASS are supported.

Private SQLite ledgers, model artifacts, logs, local imports and generated forecast tables are ignored. Preserve immutable prediction revisions; record result corrections separately. All stored timestamps are UTC-aware, displayed in Africa/Lagos. Dashboard must bind to localhost.
