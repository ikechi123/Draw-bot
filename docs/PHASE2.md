# Phase 2: current data, fixtures and a separate research experiment

Phase 2 keeps DrawBot independent, local and free to run. Original Phase 1 raw files, reports and model artifacts are preserved. New sources live under `data/raw/phase2/`; new evaluation outputs and the trusted local artifact live under `reports/phase2/`. Personal prediction history remains in the existing private `.drawbot/` ledger.

## Verified coverage

Acquisition audit: **24 October 2026**. Counts below describe accepted real records, not presumed complete seasons.

| Competition | Accepted season-verified history | Additional archive-only records | Latest accepted date / limitation |
| --- | ---: | ---: | --- |
| Championship — EN2 | 4,547 | 0 | 20 October 2026 |
| Ligue 2 — FR2 | 2,870 | 0 | 19 October 2026 |
| Serie B — IT2 | 3,069 | 0 | 18 October 2026 |
| Serie C, Group A — IT3A | 329 | 0 | 23 March 2025; one partial 2024–25 season, no fresh validation |
| Iran Persian Gulf Pro League — IR1 | 0 | 6,019 | Dates/results archived; season and stage labels unverified |
| South Africa Premier Soccer League — ZA1 | 0 | 6,140 | Dates/results archived; season and stage labels unverified |
| Kenya Premier League — KE1 | 0 | 5,922 | Dates/results archived; season and stage labels unverified |
| Argentina Primera Nacional — AR2 | 0 | 0 | Exact-division downloadable source remains pending |
| Argentina Primera C — AR4 | 0 | 0 | Exact-division downloadable source remains pending |

The combined season-verified view has **10,815 matches**, including **10,486** in the three primary leagues. All 27 primary league-season files from 2018–19 through 2026–27 were acquired. The previously missing 2021–22 through 2023–24 Serie B/Ligue 2 seasons are filled. Five known awarded results and one incomplete result are excluded; source bytes remain unchanged. There are 139 reviewed cross-source name mappings with exact fixture evidence, rather than fuzzy team joins.

The **18,081** Iranian, South African and Kenyan records remain quarantined from training and live forecasts. No seasons were invented from calendar dates. Group A's explicit season is useful historical coverage but falls inside the protected old test period and cannot provide Phase 2 validation. Top-division Argentina was not substituted for either requested Argentine competition.

Sources, attribution, field limitations and reproducible acquisition procedures: [primary sources](PHASE2_PRIMARY_SOURCES.md), [secondary sources](PHASE2_SECONDARY_SOURCES.md), and [generated coverage](../reports/phase2/coverage.json). The consolidated source's large original file is retained in an ignored local cache; only relevant derived slices, extraction provenance and hashes are included. Optional PyArrow is needed only to recreate absent slices, not to run DrawBot.

## Everyday commands

After opening a Command Prompt in the existing DrawBot folder:

```bat
.venv\Scripts\activate
python -m drawbot phase2-prepare
python -m drawbot phase2-evaluate
python -m drawbot serve
```

Run `phase2-evaluate` once to build an absent Phase 2 artifact. It reproduces the frozen protocol; do not change candidates or tune repeatedly against its reported test. After ordinary source updates, use the history-refresh command instead:

```bat
python -m drawbot update --retrain
python -m drawbot phase2-train
```

`update` refreshes the current/previous primary seasons and the fixture cache, preserves previous verified versions on failure, and settles matching completed saved fixtures. `--retrain` and `phase2-train` refresh causal history references while retaining the evaluated classifier/calibration coefficients. They do not reopen selection or fit a new calibrator to the test. Original Phase 1 sources, reports and artifacts are not overwritten.

The dashboard adds **Scheduled fixtures** while retaining probability/value rankings, history, manual odds revisions and saved results. Automatic external refresh is off by default. For an optional six-hour timer while the dashboard process remains running:

```bat
python -m drawbot serve --refresh-hours 6
```

The browser's refresh button reads local records. A powered-off computer does not update. Inspect `.drawbot/last_update.json`, the fixture cache/error record and the provider's `last_acquisition.json` when a refresh fails.

## Fixture timing and price limits

```bat
python -m drawbot fixtures --refresh
python -m drawbot predict --phase2 --upcoming
```

The downloaded fixture snapshot contained **24 scheduled target-league entries** at the audit. This is a schedule count, not 24 validated predictions. Provider documentation names the kickoff-clock field but does not establish its timezone. By default DrawBot preserves source dates/clock times, stores no invented UTC kickoff, shows **PASS**, and withholds numerical forecasts from these entries. Failed or malformed refreshes retain the verified cache; schedules over 24 hours old are labelled stale.

Only after independently confirming the provider's clock convention may a user configure it explicitly. For example, **if Europe/London has been verified**, the configuration command is:

```bat
python -m drawbot fixtures --refresh --source-timezone Europe/London
```

This is a user-supplied timezone assertion, not a claim that DrawBot verified the provider timezone. Ambiguous or nonexistent daylight-saving times are rejected. Remove a configured assumption with `python -m drawbot fixtures --refresh --clear-timezone`.

The reliable manual pathway remains available:

```bat
python -m drawbot teams
python -m drawbot predict --phase2 fixtures.csv
```

Use the existing CSV header, verified source identities, explicit season and a genuinely timezone-aware kickoff:

```csv
league,season,kickoff,home,away,odds_draw,bookmaker,odds_timestamp
```

No fictional fixture rows are supplied. Optional prices require an observed bookmaker price and its actual collection timestamp. Download time and the provider's generic Friday/Tuesday collection schedule are not quote timestamps, so downloaded fixture odds are not attached as fresh manual prices. `predict` prefers the Phase 2 artifact when present; `--phase1` explicitly selects the original workflow.

Numerical Phase 2 forecasts also require sufficient prior league/team history, at least 100 separate selection-period forecasts for that league, recent league results and recent appearances for both teams. Every selection remains **RESEARCH/PASS**. Positive arithmetic expected value is not an actionable recommendation.

## Model comparison and calibration

The [Phase 2 protocol](PHASE2_PROTOCOL.md) was declared before comparison. Training precedes July 2022, model selection uses 2022–23, and calibration fitting/decision use separate halves of 2023–24. The old July 2024–June 2025 final-test labels are excluded from goal-model/classifier/calibrator fitting and Phase 2 selection. Those already-observed results may update strictly causal counts, Elo and form for later forecasts. The new chronological test is 2025–26.

Some new-test source records had previously entered Phase 1 deployment fitting. This is out of sample for the separately frozen Phase 2 process, but is not a pristine prospective assessment. Future saved forecasts remain the appropriate independent follow-up.

Five fixed candidates use causal team-strength, scoring, defensive, form, opponent-adjustment, rest/congestion and home/away features; no bookmaker prices, invented injuries, xG or standings incentives enter the models.

| Fixed candidate | Selection Brier, n=1,259 | New-test Brier, n=1,212 | New-test log loss |
| --- | ---: | ---: | ---: |
| League baseline — retained | 0.202210 | 0.205407 | 0.600997 |
| Time-weighted Poisson | 0.202515 | 0.206187 | 0.602955 |
| Fixed Dixon–Coles variant | 0.202406 | 0.205670 | 0.601630 |
| Pooled regularized logistic | 0.201219 | 0.205692 | 0.601698 |
| Interaction logistic | 0.201284 | 0.205173 | 0.600709 |

Lower scores are better. Pooled logistic improved the selection point estimate by **0.000991** Brier, but did not meet the predefined 0.001/paired-bootstrap gate: its 95% difference interval included zero. The baseline was retained. The interaction candidate's slightly lower new-test point estimate did not select or retune the model after seeing that test.

A sigmoid was fitted on **637** separate calibration records and assessed on **631** later decision records. Its tiny improvement failed the predefined evidence gate; **identity calibration** remains. No calibrated-confidence guarantee is claimed. The selected baseline's new test has **351 draws in 1,212 matches**, Brier **0.205407**, log loss **0.600997**, with aggregate and league/season/month reliability reported explicitly.

On the same 1,212 priced test matches, the margin-adjusted market Brier is **0.204331**, versus the model's **0.205407**. Exact price-availability timestamps remain unknown. Counterfactual closing-price arithmetic cannot establish executable returns or a betting advantage.

See [evaluation](../reports/phase2/evaluation.json), [market diagnostics](../reports/phase2/market_diagnostics.json), [research summary](../reports/phase2/RESEARCH.md), calibration CSVs and [reliability diagram](../reports/phase2/reliability.svg). Phase 1's reports remain under their original paths.

## Validation and remaining work

Run the entire suite and use the actual verification record for the final executed counts:

```bat
python -m pytest -q
```

The user verified Phase 1 installation, dashboard startup and all 166 original tests on Windows. Phase 2 implementation checks were performed in Linux; native Windows execution of the updated Phase 2 scripts remains to be confirmed. Do not infer a fresh cloud-task restoration or a GitHub merge from successful local checks.

Remaining limits are explicit: two Argentine data gaps; unresolved season/stage metadata in three country archives; stale partial Group A history; undocumented fixture-clock timezone; unavailable exact historical quote timestamps; and no demonstrated superiority or profitable edge. There are no paid services, automatic betting, betting-site accounts or runtime dependencies on Sportbot.

To reproduce the exact evaluated inputs after subsequent source updates, run `python -m drawbot phase2-evaluate --input-index reports/phase2/primary_index_snapshot.json`. This reruns the unchanged frozen protocol. The source index, immutable raw versions and input-manifest hashes preserve its provenance; no new model search is implied. Keep the matching code/alias version from this branch.

Final local validation: **259 tests passed**, with original inputs/reports/model preserved. See [PHASE2_VERIFICATION.md](PHASE2_VERIFICATION.md) for the actual commands, end-to-end checks and platform limitations.
