# Phase 2 Windows fixes — 6 November 2026

The user reported **250 passed / 9 failed** on Windows with Python 3.12.10. These fixes address both causes on the existing `phase2/data-fixtures-models` branch.

## Causes and changes

Seven secondary-data tests failed before reaching the parser: their synthetic Football.TXT helper called `Path.write_text()` without an encoding. Windows used cp1252, which cannot encode the `▪` (U+25AA) round marker. The production source parser already reads UTF-8. Synthetic files now explicitly use UTF-8, as do other implicit text-file reads/writes in application metadata, tests and the plotting tool. Original provider bytes and their documented encoding rules are unchanged. A regression simulates cp1252 defaults and round-trips the marker and Unicode team names.

Two dashboard tests encountered `ConnectionAbortedError: [WinError 10053]` because early POST rejection paths sent a response and closed the socket before consuming the request body. Headers and body may arrive separately; closing with incoming bytes unread can abort the connection on Windows before the client reads the intended 400/403/404 response. The fix consumes a valid, bounded body before returning those rejections and explicitly sends `Connection: close`. It does not catch or ignore client transport failures.

Body reads require a single decimal `Content-Length`, at most the existing 16,384-byte limit, with a five-second total deadline. Truncated bodies, unsupported transfer encodings and ambiguous length headers are rejected. Invalid/unbounded framing is never drained indefinitely. Loopback binding, Host/port validation, DNS-rebinding protection and Origin checks remain enforced before any ledger action; duplicate Host/Origin headers are also rejected. Regression tests cover separately arriving body fragments, malformed framing, truncated/stalled bodies, duplicate headers and unchanged prediction history after rejection.

## Verification

Executed in Linux with Python 3.12.14:

| Check | Result |
| --- | --- |
| Complete suite: `.venv/bin/python -m pytest -q` | **281 passed in 54.69 seconds**: all original 259 plus 22 regressions; no skipped/expected failures |
| Independent dashboard suite: `tests/test_dashboard.py tests/test_phase2_dashboard.py` | **56 passed in 21.60 seconds** |
| Secondary/dashboard suites with `-X utf8=0 -X warn_default_encoding -W error::EncodingWarning` | **79 passed in 23.13 seconds** |
| Phase 1 and Phase 2 end-to-end workflow suites | **8 passed in 27.59 seconds**, including real-data replay, CLI preparation and dashboard process restart |
| New fragmented-body regressions against the old handler | All four failed, confirming the premature response; all four pass after the fix |
| Simulated cp1252 regression against the old helper | Reproduced the U+25AA `UnicodeEncodeError`; passes with explicit UTF-8 |

No prediction/model-selection logic or dependencies changed. The historical input, report, model and private-history/cache files were fingerprinted before work and checked afterward. All **148** existing files matched byte-for-byte. Test workflows use temporary reports, artifacts and databases. There is no need to retrain, refresh sources, reinstall dependencies or delete any local files for this patch.

GitHub Actions now runs both Linux/Python 3.12 and Windows/Python **3.12.10**, with `PYTHONUTF8=0` so implicit-encoding bugs are not hidden by UTF-8 mode. Native Windows results are not available from this Linux workspace; the Actions API is blocked by its network policy. Check the Windows job on GitHub or use the local commands below before treating Windows verification as complete.

## Retest in Windows Command Prompt

Stop the running dashboard with **Ctrl+C**. Open Command Prompt in the existing DrawBot repository folder and run:

```bat
git switch phase2/data-fixtures-models
git pull --ff-only origin phase2/data-fixtures-models
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe -X utf8=0 -m pytest -q tests/test_secondary_data.py tests/test_dashboard.py tests/test_phase2_dashboard.py
.venv\Scripts\python.exe -X utf8=0 -m pytest -q
.venv\Scripts\python.exe -m drawbot serve
```

Expected test totals: **79 passed** for the focused command and **281 passed** for the complete suite. The full command includes the CLI/dashboard integration tests and real historical prediction replays. `-X utf8=0` intentionally disables UTF-8 mode during retesting; no console code-page change is needed. Reopen the dashboard through your usual local address and confirm its research, schedule and history views load. Existing prediction history stays in the same `.drawbot` folder.

These commands use the existing environment and do not merge into `main`.
