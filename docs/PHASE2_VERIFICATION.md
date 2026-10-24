# Phase 2 verification — 24 October 2026

Executed on Linux/Python 3.12.14. The user separately confirmed successful Phase 1 Windows installation, dashboard startup and all original 166 tests. Phase 2 native Windows execution was not available in this machine.

| Executed command/check | Observed result |
| --- | --- |
| `.venv/bin/python -m pytest -q` after all code changes | **259 passed in 42.00 seconds**. No skipped/expected-failure tests. Includes all 166 original tests. |
| `bash setup.sh` | Exit 0: pinned installation, Phase 2 preparation/history refresh and the then-current 258 tests passed. Final cache-warning regression subsequently added and full 259-test suite passed. |
| `.venv/bin/python -m drawbot phase2-prepare` | 10,815 unique verified-season history rows; nine-competition coverage report generated separately. |
| `.venv/bin/python -m drawbot phase2-evaluate` | Exit 0. Frozen protocol: 4,310 initial training, 1,259 selection, 637 calibration-fitting, 631 calibration-decision and 1,212 new test rows. Deterministic direct/API and CLI executions reproduced the same model-selection and probability metrics; no changes were tuned against either final test. |
| `.venv/bin/python -m drawbot phase2-train` | Existing baseline/identity calibration and frozen coefficients retained. History references verified without selection/test reopening. |
| `.venv/bin/python -m drawbot update --retrain` | Six current/previous-season source requests verified unchanged; 24 scheduled target-league entries cached; no cache loss; original data/report/model artifacts unchanged. |
| `.venv/bin/python -m drawbot fixtures` | Verified cache read without network access. Clock timezone remains undocumented rather than invented. |
| `.venv/bin/python -m drawbot predict --phase2 --upcoming` | Exit 0; 0 numerical forecasts saved, 24 schedule entries withheld because kickoff timezone is unverified. Empty value rankings are intentional. |
| Real-data end-to-end regression | Parsed real sources, constructed same-date-safe features, fitted classifiers using pre-July-2023 data, saved a trusted separate artifact, forecast real 20 October 2026 Championship fixtures from prior history, and verified held-out score perturbations cannot alter forecasts. No historical kickoff timestamp was invented. |
| Fresh dashboard process / internal HTTP requests | `/`, `/api/research`, `/api/fixtures`, `/api/history`, `/api/performance`, `/api/predictions`: HTTP 200. Actual Phase 2 1,212-match research and 24 PASS schedule entries present. Existing ledger views and local-only security checks passed. |
| Dashboard JavaScript `node --check` | Exit 0. |
| `.venv/bin/python -m pip check` / `compileall` | No broken requirements; compilation passed. |
| `python tools/plot_reliability.py --phase2` | Separate standalone reliability SVG generated from actual Phase 2 test calibration tables. |
| Preservation checks | All 48 tracked Phase 1 raw/report files match `data/phase1_fingerprints.json`. All 52 original local raw/report/model artifacts also match the pre-work private fingerprint record. No original model file, report or raw input changed. |
| Source provenance | 27 immutable primary CSV versions with hashes; secondary original/derived artifact labels, pinned commits, hashes, attribution and extraction procedures retained. PyArrow is optional for rebuilding country slices, not an application dependency. |

The match-specific pooled logistic had selection Brier 0.201219 versus baseline 0.202210, but failed the predeclared minimum/paired-bootstrap evidence gate. Identity calibration was retained because the separately evaluated sigmoid change failed its validation gate. New-test baseline Brier/log loss: 0.205407/0.600997. The normalized bookmaker benchmark scores 0.204331 Brier on the same 1,212 priced test fixtures; exact quote times are unknown, so executable returns remain unreported. No BET recommendations or edge are established.

The 18,081 country-top-division archive rows lacking verified season/stage metadata are excluded from training. Serie C Group A has only one partial stale season and no independent Phase 2 validation. Both Argentine competitions remain pending exact-division source verification. Result publication times and historical administrative corrections cannot be fully reconstructed from modern archives. Some new-test dates had entered Phase 1 deployment history; this is not a pristine prospective trial.

GitHub delivery is verified separately by comparing the development branch's remote commit and a fresh clone. Main must not be merged or rewritten without the user's approval. No fresh cloud-environment publication/restoration is claimed.
