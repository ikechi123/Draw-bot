# Architecture and reproducibility

DrawBot is one Python package with NumPy, pandas, SciPy and scikit-learn. The dashboard uses Python's HTTP server and browser HTML/CSS/JavaScript; private records use SQLite. No service outside this repository is a runtime dependency. The nine-competition scope is declared in `drawbot/leagues.py`.

## Pipeline

1. `data.acquire()` retrieves the three initial competitions from OpenFootball. Normal acquisition uses a pinned source commit; refresh checks the current public revision. Cached files are checked against adjacent SHA256 manifests. A failed or invalid refresh leaves the verified prior file available; changed raw versions are archived.
2. `data.load_matches()` parses explicit regular-season regulation-time results, applies reviewed team aliases, verifies the two retained Championship CSVs against the equivalent JSON fixtures, rejects conflicting duplicates, and builds one row per fixture. It writes coverage and exclusion reports.
3. `models.build_features()` produces strictly pre-date features. All fixtures on one source calendar date are forecast before any result from that date updates a team or league state. Source clock times without zones are never relabelled as precise UTC kickoff times.
4. `research.run_research()` follows the frozen chronological protocol, compares a fixed candidate set, writes measured evaluation/calibration reports, and creates a deployment artifact.
5. `research.predict_fixtures()` verifies the artifact against the current dataset, withholds stale/cold-start forecasts, and predicts explicitly imported fixtures. The CLI saves eligible forecasts before kickoff.
6. `PredictionStore` preserves immutable forecast revisions in a private SQLite ledger; settlements and settlement events are separate. Odds rankings are computed separately from probability modelling.

Raw acquisition manifests record source URL, retrieval time, byte count, SHA256/data version, competition and season. The Sportbot-derived files additionally identify their fixed source commit and provider URL. Original provider download times and exact bookmaker quote timestamps remain unknown. Raw files retain their acquired bytes; the provider CSVs stored by Git use LF line endings, as documented in the audit.

## Match identity and scope

Normalized rows contain `match_id`, league, explicit source season, date, home/away names, regulation scores, optional decimal H/D/A prices, odds scenario, source path and source-quality flags. Fixture identifiers hash the league, calendar date, normalized home and away identities. Rescheduling to another date changes that identifier and requires review rather than a guessed cross-date merge.

Team normalization is deliberately conservative: Unicode/whitespace normalization plus an explicitly reviewed alias table. No fuzzy team join is accepted. Season bounds are metadata, including an extended 2019–20 window for pandemic disruption. Group/stage identity is not inferred from a familiar team name. Playoffs, playouts, ambiguous stages and flagged results are excluded from the initial regular-season research target.

## Fixed model candidates

| Candidate | Definition |
| --- | --- |
| League baseline | Expanding prior-date league draw frequency with Beta(8.4, 21.6) smoothing. |
| Independent Poisson | Ridge-regularized team attack and defence effects fitted jointly to weighted goals; separate empirical home/away goal intercepts account for home advantage and opponent strength. Four-year history, 365-day half-life, monthly pre-date refits, ridge 10. Draw probability uses the exact infinite equal-score sum. |
| Dixon–Coles variant | The same goal rates with a fixed low-score adjustment, rho = −0.05; a tested candidate rather than a claim of fitted dependence. |
| Pooled logistic | Standardized pre-match features, league indicators, unweighted regularized logistic regression, C = 1. |
| League logistic | Separate regularized logistic classifiers for the three verified leagues; insufficient training falls back conservatively. |

Features include the league draw baseline, expected home/away goals, total and absolute scoring gap, Elo gap with home advantage, long-run attack/defence rates, a decayed recent goal-difference gap, home/away scoring rates, experience and league indicators. Team scoring is shrunk toward historical league rates; Elo starts at a fixed prior. These constants are statistical priors, not observed injuries or tactical evidence. They were fixed before comparison.

The selected v1 candidate is the league baseline. Goal-based expected scores and low-score contributions remain diagnostics: they are not a decomposition of the selected baseline probability. No injury, lineup, standings-incentive, head-to-head, travel or weather feature was fabricated. Partial pooling and additional interactions remain untested extensions.

## Evaluation and artifacts

See [EVALUATION_PROTOCOL.md](EVALUATION_PROTOCOL.md) for exact boundaries and the predeclared simplicity gate. Feature states expand chronologically; classifier transformations are fitted only to their training partition. Validation selects the candidate. Pre-test data refits classifier coefficients, then final-test coefficients stay frozen. Historical score states continue to update strictly before prediction dates, reflecting a walk-forward process.

Outputs include probability-specific Brier/log loss, league/season/month subsets, probability-band reliability with Wilson intervals, date-block bootstrap uncertainty, source exclusions and sample counts. A good aggregate mean is not sufficient evidence of league-level calibration. No calibration transform was fitted using the final test.

`reports/model.pkl` stores the chosen candidate, fitted deployment classifiers, feature schema, protocol ID, dataset hash, model version and training cutoff. It is ignored by Git and reproduced locally. `refresh_artifact(matches, path)` refits the existing choice without new selection or test evaluation, preserves the original selection dataset hash, and rejects incompatible artifacts or historical rollback. Unchanged data avoids a redundant refit. Pickle is trusted-local-only; it is not an interchange format for uploads.

Principal APIs:

```python
matches = drawbot.data.load_matches(raw_dir, report_dir)
report = drawbot.research.run_research(matches, outdir)
forecasts = drawbot.research.predict_fixtures(matches, fixtures, artifact_path)
store = drawbot.storage.PredictionStore(database_path)
store.save(prediction)
store.settle(fixture_id, hg, ag, status="SETTLED")
```

Fixtures require a supported league, verified team identities, explicit season and timezone-aware kickoff. Predictions with insufficient history or league data older than 60 days are `PASS` with no numerical forecast; they are reported as withheld rather than stored as invented probabilities.

## Prices, ledger and dashboard

Probability models do not consume bookmaker prices. Odds helpers compute break-even `1 / odds`, edge `p − 1 / odds`, expected return `p × odds − 1`, and normalized full H/D/A market probabilities. Break-even and margin-adjusted market probabilities are distinct.

Manual prices require finite decimal odds greater than one, a bookmaker, and a timezone-aware collection timestamp no later than forecast generation and before kickoff. The value ranking additionally checks price freshness and the original probability's freshness, separately, each at most 24 hours. Updating a price does not refresh an old probability. Rankings may be empty; `BET` is unsupported.

`PredictionStore.save()` validates fixture identity and chronological pre-kickoff revisions. Repeated identical writes are idempotent. Private JSON payloads preserve model/feature references. Result updates leave original forecasts untouched and retain settlement events. Performance uses one latest eligible forecast per fixture, separates VOID records and labels one-unit returns as hypothetical research results.

The dashboard binds only to loopback, rejects cross-origin writes, avoids injecting user text as HTML, and loads no third-party web assets. It reads measured historical reports independently of private forecast history. UTC is used internally; browser timestamps default to Africa/Lagos. The dashboard's refresh button reads local records; it does not fetch new external results or odds.
