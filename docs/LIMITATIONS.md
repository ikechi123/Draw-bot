# Limitations and remaining work

## Findings to preserve

The selected model is the smoothed league draw-rate baseline. None of the four more complex fixed candidates improved validation enough to replace it. The 1,168-match final test has Brier 0.204858 and log loss 0.599950. The aggregate estimated/observed draw frequencies are both about 28.8%, but that agreement hides league differences. Ligue 2 averaged 29.7% predicted versus 22.9% observed over 288 fixtures. These are measured research probabilities, not a claim of validated calibration or a betting edge.

The candidate set and selection gate were declared before comparison. Further tuning against this final period would reduce its independence. Sportbot had already inspected some of the underlying archives; prospective saved forecasts, with verified pre-kickoff prices, are the appropriate next independent assessment. Later data is used for deployment refits and is not advertised as held out after fitting.

## Data and timing

- Historical research covers only Serie B, Ligue 2 and the Championship. The other six requested competitions stay pending; their lack of verified data is not evidence that they are inherently predictable or unpredictable.
- Serie B and Ligue 2 are missing 2021–22 through 2023–24 in the inspected consolidated archive. Some retained seasons are incomplete. The pipeline preserves gaps and exclusions instead of filling scores.
- Source date/time fields do not establish precise kickoff timezones. Historical features use a conservative whole-date cutoff; same-date results never enter that day's forecasts. Exact intra-day prediction timing cannot be reconstructed.
- Neutral venues, abandonment, awarded outcomes and other status flags are not comprehensively available. Explicit problematic flags are excluded, but unmarked source errors may remain. Sources are validated for consistency rather than independently certified against every official match report.
- Regular-season stages are modelled. Promotion playoffs, relegation playouts and ambiguous rounds are excluded. The model does not mix those incentives into ordinary league fixtures.
- Team aliases were reviewed through matching date/home/away/score evidence. Unknown identities require review. A postponed match moved to another date receives a different date-based fixture ID; automatic cross-date linking is not implemented.
- The preserved snapshot's latest accepted results are old relative to the 23 October 2026 audit. Live forecasts require results no more than 60 days old at fixture date. There is no verified current fixture feed.

See [SOURCES.md](SOURCES.md), [SPORTBOT_AUDIT.md](SPORTBOT_AUDIT.md), `reports/coverage.json` and `reports/exclusions.json` for exact sources, counts, dates and exclusions.

## Odds and value

Only two retained Championship seasons contain bookmaker prices, covering 1,104 historical fixtures. Exact quote collection times are absent. Closing columns can describe a closing-time research scenario; they cannot establish that a quote was available for an earlier forecast. The final-test subset has no usable historical prices, so its probability scores do not establish profitability.

No current bookmaker API was verified. Manual/CSV prices require an actual bookmaker and collection timestamp. Both the observed price and original model forecast must be no more than 24 hours old for value ranking. Positive arithmetic expected return is insufficient evidence of a reliable advantage. No minimum shortlist size is forced, and there are no `BET` recommendations, betting-site logins, account connections, accumulators or automated stakes.

## Model boundaries

The v1 feature set excludes injuries, suspensions, confirmed lineups, managerial changes, measured xG, standings-derived incentives, travel, rest/congestion, weather, pitch, derbies and head-to-head effects. Missing information is unknown, not draw-positive. The baseline's probability does not use its displayed Poisson diagnostics as causal explanations.

No post-hoc probability calibration was fitted. Wilson bands and date-block bootstrap intervals describe aggregate sampling uncertainty; they do not account for every source, modelling or temporal dependence risk and are not individual-match confidence percentages. A shared candidate is selected globally; independently justified league-specific selection or partial pooling needs a new predeclared study and a fresh evaluation period.

## Operating limits

This is a local single-user application. It has no operating-system scheduler, standings service, automatic current-fixture ingestion or bookmaker feed. An optional `serve --refresh-hours 6` timer checks results and refreshes the selected model only while that dashboard process is running. `update` checks result archives when invoked; the optional server timer invokes equivalent checks; the browser refresh button reads local records. Starting the dashboard without the optional timer does not refresh external data, and a powered-off computer cannot update.

An external refresh may fail or remain incomplete. Cached verified data is retained and errors are recorded; a successful command can still report source gaps. Changed historical data invalidates the deployment dataset hash until refit. Private forecasts, SQLite databases and runtime outputs are excluded from Git; back up `.drawbot/` separately if you want to retain personal history.

The application and tests were exercised in Linux/Python 3.12. Windows installation/start scripts are supplied but must still be validated on an actual Windows PC. Do not load a model pickle from an untrusted source. This dashboard is designed for loopback use, not deployment as a public multi-user service.

## Next work, in order

1. Verify a fresh free results/fixture source for the three initial leagues; resolve the Football-Data network restriction through environment settings if direct access is required. Do not bypass provider restrictions.
2. Collect prospectively saved forecasts and genuinely timestamped prices, including empty/PASS outcomes. Assess league-level calibration and stability before proposing additional recommendation statuses.
3. Add reliable downloadable data and explicit season/stage metadata for each pending competition independently. A difficult league must not block the verified ones.
4. Test a small, predeclared calibration or pooling study only when adequate independent data exists. Preserve the v1 report and do not tune repeatedly on its final test.
5. Validate `install.bat` and `start.bat` on the user's Windows computer. Add an optional scheduler only when its refresh behavior and failure handling can be verified.

Do not expand into other competitions, paid services or automatic betting as part of these follow-ups without the user's instruction.
