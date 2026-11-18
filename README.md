# DrawBot

Phase 2 Windows compatibility fixes: **281 tests passed on Linux** (all original 259 plus 22 regressions). See [causes, verification and Windows retest commands](docs/WINDOWS_PHASE2_FIX.md); the [original Phase 2 verification record](docs/PHASE2_VERIFICATION.md) is preserved.

A small, independent Python application for researching the probability of a football match being a draw after 90 minutes plus stoppage time. It includes historical data validation, chronological model comparisons, separate probability/value rankings, a private prediction ledger and a local browser dashboard. All dependencies and retained data sources are free.

**Current result:** the league draw-rate baseline was retained. More complicated models did not justify replacing it on validation. No betting advantage or profitability has been established. Forecasts are `RESEARCH` or `PASS`; there is no `BET` status or automatic betting.

## Phase 2 development

The Phase 2 view now contains **10,815 season-verified matches**, including **10,486** primary-league results through **18–20 October 2026** and **329** partial Serie C Group A results. Another **18,081** dated results for Iran, South Africa and Kenya are archived but excluded from training until season/stage metadata is verified. Both Argentine competitions remain pending. Original Phase 1 datasets, reports, model artifacts and private prediction history are preserved.

The new model comparison retained the league baseline: the match-specific candidates did not pass the predefined validation gate. The separate 2025–26 test contains **1,212** fixtures, Brier **0.205407**, log loss **0.600997**. Sigmoid calibration was tested on separate periods and was not retained. No betting edge is established; statuses remain `RESEARCH`/`PASS`.

After activating the existing environment, use:

```bat
python -m drawbot phase2-prepare
python -m drawbot phase2-evaluate
python -m drawbot fixtures --refresh
python -m drawbot serve
```

Run `phase2-evaluate` once when its artifact is absent. For later data refreshes use `python -m drawbot update --retrain` or `python -m drawbot phase2-train`, without reopening selection. The dashboard adds **Scheduled fixtures**. The downloaded feed's kickoff timezone is not documented, so automatic schedule entries remain PASS until timing is confirmed; verified timezone-aware fixture CSVs remain supported with `python -m drawbot predict --phase2 fixtures.csv`. Downloaded prices are not treated as fresh timestamped quotes.

See [Phase 2 usage, coverage and measured results](docs/PHASE2.md), its [predeclared protocol](docs/PHASE2_PROTOCOL.md), and [Phase 2 outputs](reports/phase2/RESEARCH.md). The historical Phase 1 snapshot and results below are retained for reproducibility.

## Start on Windows

1. Install **Python 3.12** from [python.org](https://www.python.org/downloads/windows/), including the Python Launcher.
2. Download this repository and extract it into a folder you can keep.
3. Double-click **`install.bat`** once. It installs dependencies, validates the included historical archives, rebuilds the model and runs the tests. Keep the window open if it reports an error.
4. Double-click **`start.bat`**. The dashboard opens in your browser; keep its console window running. If the browser opens before the server is ready, refresh it.

The dashboard is private to this computer at `http://127.0.0.1:8765`. Close its console or press Ctrl+C to stop it. It requires no account, paid API, Docker or database server. The user confirmed Phase 1 installation, dashboard startup and all 166 original tests on Windows. The Phase 2 Windows run found nine encoding/HTTP portability failures; the [compatibility patch](docs/WINDOWS_PHASE2_FIX.md) addresses them and awaits native Windows confirmation. The package requires Python 3.11 or newer; the pinned beginner setup uses 3.12.

On Linux/macOS, run `bash setup.sh`, then `.venv/bin/python -m drawbot serve`.

## Preserved Phase 1 data snapshot

The preserved research snapshot contains **7,595 accepted regular-season matches**. Original raw files and acquisition manifests are retained; processed tables are reproducible.

| ID | Competition | Accepted matches | Status |
| --- | --- | ---: | --- |
| IT2 | Italy — Serie B | 1,762 | Historical research; 2021–22 to 2023–24 missing |
| FR2 | France — Ligue 2 | 1,452 | Historical research; 2021–22 to 2023–24 missing |
| EN2 | England — Championship | 4,381 | Historical research; two seasons include archived odds |
| IR1 | Iran — Persian Gulf Pro League | 0 | Pending verified downloadable data |
| AR2 | Argentina — Primera Nacional | 0 | Pending verified data and stage metadata |
| AR4 | Argentina — Primera C | 0 | Pending verified data and division/format metadata |
| IT3A | Italy — Serie C, Group A | 0 | Pending verified Group A data |
| ZA1 | South Africa — Premier Soccer League | 0 | Pending verified downloadable data |
| KE1 | Kenya — Premier League | 0 | Pending verified data and season metadata |

The three initial leagues have results from 2018–19 onwards, with incomplete seasons and documented exclusions. This is historical coverage, not a current fixture or odds feed. The latest accepted results in this snapshot are 2 May 2026 for EN2, 17 March 2026 for IT2 and 3 November 2025 for FR2. As of the 23 October 2026 audit, all are too old for live forecasts under the 60-day freshness rule. Update verified data before expecting current probabilities.

See [data sources](docs/SOURCES.md), the [Sportbot audit](docs/SPORTBOT_AUDIT.md) and generated [coverage report](reports/coverage.json). Sportbot was inspected read-only; DrawBot does not import or depend on its checkout.

## Refresh the no-account fixture schedule

The optional **open-matchday** source supplies public 2026–27 CSV schedules for the three Phase 2 leagues without registration, API keys or payment. To download and validate all three schedules:

```bat
python -m drawbot fixtures --refresh --source open-matchday
```

The importer preserves the downloaded source bytes and checksum, maps team names against the verified Phase 2 history, reports unmatched names, and shows upcoming rows in the dashboard's **Scheduled fixtures** tab. It does not import bookmaker odds. The provider documents a fixed UTC+1 time convention rather than reliable league-local timezones, so DrawBot deliberately leaves UTC kickoff unset and keeps every imported row at PASS; the schedule can be tested and reviewed, but these rows cannot yet generate probabilities or be settled automatically. Verify kickoff times against official league/club sources before using a timezone-aware manual fixture CSV.

**Data-use restriction:** open-matchday grants informational, non-commercial use only, with attribution to [open-matchday](https://github.com/oladeeayo/open-matchday). Its disclaimer says the data is provided without warranty and provider terms still apply. Do not use this source in a commercial product without obtaining the required permissions.

## Use real upcoming fixtures

Open a Command Prompt in the DrawBot folder and activate its environment:

```bat
.venv\Scripts\activate
```

List the verified team names:

```bat
python -m drawbot teams
```

Prepare a UTF-8 CSV using this header. Add only fixtures and prices you have actually verified; no invented demonstration fixtures are included.

```csv
league,season,kickoff,home,away,odds_draw,bookmaker,odds_timestamp
```

Use the league IDs above, an explicit source-season ID such as `2026-27`, and timezone-aware kickoff/price timestamps ending in `Z` or an offset such as `+01:00`. Team names must match verified source names or the reviewed alias map. Leave all three odds fields empty when no observed price is available. When supplying odds, include its bookmaker and actual collection time.

```bat
python -m drawbot predict fixtures.csv
```

Eligible forecasts are saved before kickoff. Withheld forecasts and the two rankings appear in `.drawbot/last_prediction_run.json`; the dashboard reads the saved ledger. A fixture needs 200 previous league matches, five previous appearances for each team, and league results no more than 60 days old. Unknown teams, pending leagues and stale history do not receive invented probabilities.

**Most Likely Draws** sorts by estimated draw probability. **Best Estimated Value** additionally requires a positive estimated return, a price and original forecast no more than 24 hours old, and the relevant data gates. It can be empty. A positive estimate remains research, not a recommendation. With the currently selected baseline, ranking primarily reflects historical league frequency rather than a demonstrated match-specific advantage.

You can add observed draw odds through the dashboard. This creates a new revision while preserving the original probability and its generation time. Dates display in **Africa/Lagos**; records use UTC.

## Update, record results and reproduce research

Run these in the activated environment:

```bat
python -m drawbot update --retrain
python -m drawbot history
python -m drawbot performance
```

`update` checks the public result archives, preserves verified cached data on failed or invalid refreshes, and settles saved fixtures when matching completed results are available. `--retrain` now refreshes the separate Phase 2 history references without retuning frozen coefficients, reopening model selection or replacing the Phase 1 artifact. Source gaps and refresh errors are recorded. Phase 2 adds a cached fixture feed with explicit timing warnings; no fresh bookmaker feed is configured, and automatic refresh is off by default; starting the dashboard alone does not refresh external data. For optional automatic result/model refresh while the dashboard is running, use `python -m drawbot serve --refresh-hours 6` instead of `start.bat`. This checks immediately and then every six hours, records failures, and stops when the process stops. A powered-off computer performs no updates.

To record a confirmed regulation-time result, substitute a saved fixture ID and its real scores:

```bat
python -m drawbot result FIXTURE_ID --home-goals HOME_SCORE --away-goals AWAY_SCORE
```

Use `python -m drawbot result FIXTURE_ID --void` for a void. Results are recorded separately from forecasts; revisions are retained. Performance counts each fixture once and excludes VOID records from settled hit rate and hypothetical yield. Returns are paper research returns, not actual recorded bets.

To reproduce the preserved Phase 1 workflow explicitly (the Phase 2 commands above preserve these existing outputs):

```bat
python -m drawbot prepare
python -m drawbot evaluate
python -m pytest -q
```

`evaluate` uses the [predeclared protocol](docs/EVALUATION_PROTOCOL.md). Reruns reproduce that protocol; do not tune models repeatedly against its final test. Use `python -m drawbot phase2-train` for a Phase 2 history refresh after data changes; `train` prefers the Phase 2 artifact when present. `acquire` fills absent historical caches from the pinned source revision; `acquire --refresh` checks the current public source. Historical-data acquisition is not required for the first installation because verified archives are included.

## Preserved Phase 1 research result

Training contains 1,720 eligible fixtures before July 2020; validation contains 1,812 fixtures from July 2020 to July 2022. The July 2024–June 2025 final test contains **1,168 eligible fixtures**, including 336 draws. It was not used for model selection. Some source history was previously inspected in Sportbot, so this is not a pristine prospective assessment.

| Final-test subset | Matches | Mean estimated draw probability | Observed draws | Brier score |
| --- | ---: | ---: | ---: | ---: |
| All three leagues | 1,168 | 28.8% | 28.8% | 0.204858 |
| Championship | 542 | 26.5% | 28.2% | 0.203020 |
| Ligue 2 | 288 | 29.7% | 22.9% | 0.181743 |
| Serie B | 338 | 31.8% | 34.6% | 0.227501 |

Final-test binary log loss is **0.599950**. Date-block bootstrap Brier interval: **0.193293–0.218043**. Overall agreement does not establish reliable calibration in every league: Ligue 2 was materially overestimated in this test. No post-hoc calibration was fitted, and no individual confidence percentage is claimed.

The final-test source files have no usable historical price coverage. The two archived Championship odds seasons have unknown exact collection timestamps and cannot establish an earlier-price betting advantage. The [bookmaker diagnostics](reports/market_diagnostics.json) compare 496 priced validation matches: the normalized market scored marginally better. Executable returns are withheld because timestamps are absent. Any paper closing-price returns are counterfactual and highly uncertain. Full results are in [evaluation.json](reports/evaluation.json), [RESEARCH.md](reports/RESEARCH.md), and the probability-band calibration CSVs. The [reliability diagram](reports/reliability.svg) shows probability-band results and Wilson intervals. To regenerate that optional export, install `python -m pip install ".[plots]"` and run `python tools/plot_reliability.py`. Large processed match/prediction tables and the model artifact are generated locally rather than committed.

## Files and continuation

- `drawbot/`: data pipeline, model candidates, research, CLI, odds arithmetic, ledger and dashboard.
- `data/raw/`: preserved source bytes and checksummed provenance manifests; `data/team_aliases*.json` documents reviewed names and evidence.
- `tests/`: synthetic isolated unit tests plus real historical archive checks.
- `reports/`: coverage, exclusions, evaluation and calibration summaries.
- `.drawbot/`: private local ledger and runtime records; excluded from Git.

See [actual verification results](docs/VERIFICATION.md). Read [architecture](docs/ARCHITECTURE.md) for feature definitions and APIs, and [limitations / remaining work](docs/LIMITATIONS.md) before extending the project. Treat `reports/model.pkl` as a trusted, locally generated artifact: never load a pickle supplied by someone else. No credentials are required for the included workflow.
