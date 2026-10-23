# Verification record — 23 October 2026

Executed in Linux with Python 3.12.14. These are observed results, not suggested commands.

| Command or check | Actual result |
| --- | --- |
| `bash setup.sh` | Exit 0: pinned installation, editable package installation, cached-data validation, fixed-protocol evaluation and the then-current 161-test suite succeeded. |
| `.venv/bin/python -m pytest -q` after final application/test changes | **166 passed in 18.65 seconds**. No skipped or expected-failure tests. |
| `.venv/bin/python -m drawbot prepare` | 7,595 unique accepted historical matches; coverage and exclusion reports written. |
| `.venv/bin/python -m drawbot evaluate` | 1,720 training / 1,812 validation / 1,168 final-test eligible fixtures; baseline retained; Brier 0.2048580841, binary log loss 0.5999498166. Fixed deterministic reruns reproduced those metrics; no test-based tuning. |
| `.venv/bin/python -m drawbot train` | Existing selected baseline and unchanged dataset hash retained without reopening model selection or the final test. |
| Real historical end-to-end test | Normalized real Championship history before 1 May 2021, fitted models/artifact, forecast real held-out fixtures by source date, checked bounds and invariance to held-out result changes. No invented historical kickoff timestamps. |
| `.venv/bin/python -m drawbot serve` and internal HTTP requests | `/`, `/api/research`, `/api/predictions`, `/api/performance` returned HTTP 200; measured baseline/test sample and nine-league coverage present; empty fixture/value arrays valid. CLI process startup/restart additionally exercised twice in tests. |
| Update tests | Whole-dataset staging validation, rejected cross-source changes, network failures, HTTP 304, unchanged bodies, integrity errors and rollback on ordinary promotion failures passed. Optional running-process refresh tested with mocked I/O; no new source data invented. |
| Source integrity | All 20 acquired result files match their manifests in the working tree and Git index. All 20 hashes also match a `core.autocrlf=true` checkout export. `.gitattributes` prevents raw-byte newline normalization. |
| `.venv/bin/python -m pip check` | No broken requirements. |
| `.venv/bin/python -m compileall -q drawbot` | Exit 0. |
| `python tools/plot_reliability.py` | Generated standalone Matplotlib reliability SVG using the actual final-test calibration tables. Plotting is optional and outside core app dependencies. |
| Dashboard JavaScript `node --check` | Passed. |
| Sportbot reference | Read-only clone still clean at `18e0ff6732f602828badba5a21ad9c1c4e0c0436`; no changes or pushes to Sportbot. |

The test suite covers parsing, explicit seasons, stages, identity/aliases, duplicates, completion and full-time scores, missing data, future/same-date leakage, distribution tails and Dixon–Coles normalization, classifier determinism, calibration boundaries, odds/overround/EV, immutable revisions, VOID/deduplicated settlements, unsupported inputs, empty workflows, source refreshes and the real-data forecast workflow. Synthetic values are confined to isolated tests.

Historical bookmaker diagnostics use 496 priced validation matches. The normalized market Brier (0.189077) is marginally lower than DrawBot's (0.189201). Final test has no usable historical prices. Quote timestamps are unknown: executable betting returns remain null. The paper closing-price scenario and its wide date-block uncertainty are documented separately; no advantage or profitability is established.

Not verified: running the batch scripts on a real Windows PC; a fresh published cloud-task restoration; six pending leagues; a current fixture/bookmaker feed or current forecast accuracy. The retained snapshot is stale for current forecasts, so numerical live predictions are withheld until reliable results are refreshed. GitHub publication is verified separately by comparing the pushed remote branch with the local commit; cloud-environment publication is a separate user action.
