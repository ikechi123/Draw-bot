# Data sources and coverage limits

Source audit: 23 October 2026. A public results page does not establish the
existence of free historical odds or an unrestricted API.

## Sources actually checked

1. **Football-Data.co.uk**: documented downloadable results/odds CSV pattern
   `https://www.football-data.co.uk/mmz4281/<season-code>/<division>.csv`.
   Requested 2024–25 `I2`, `F2`, `E1` and
   `https://www.football-data.co.uk/fixtures.csv`. All four requests were
   denied by the cloud egress proxy with CONNECT 403 before contacting the
   source. This establishes an environment access limitation, not lack of
   provider coverage. Required hostnames are `www.football-data.co.uk` and
   `football-data.co.uk`. A saved network draft alone does not apply access
   to this running machine. Direct primary-source coverage has not been
   verified here.
2. **User's Sportbot archive**: two relevant Football-Data Championship CSVs
   verified at a fixed Git commit; see [SPORTBOT_AUDIT.md](SPORTBOT_AUDIT.md).
   Original provider URLs are
   `https://www.football-data.co.uk/mmz4281/2021/E1.csv` and
   `https://www.football-data.co.uk/mmz4281/2324/E1.csv`.
3. **OpenFootball football.json**, the consolidated secondary source:
   `https://github.com/openfootball/football.json` and raw URLs
   `https://raw.githubusercontent.com/openfootball/football.json/master/<season>/<code>.json`.
   Its README and `LICENSE.md` explicitly dedicate the data to the public
   domain under **CC0 1.0**. The repository index was inspected at commit
   `e6744429ee395bc86f247348c6184bb08d4eb361` (294 tracked files).
   No historical odds exist in the inspected score JSON. The source states
   that generated JSON updates daily but upstream result entry is not
   automatically updated; stale or incomplete files remain possible.

Raw downloads must remain unchanged and their acquisition manifests supply
URL, SHA256, retrieval time, competition and season. Processed match counts
and exclusions are computed from accepted rows, rather than presumed from
an expected league size. Provider data is supplied as-is; correctness is not
guaranteed by a public-domain license.

## Exactly nine competitions

| Competition | Verified source and seasons | Completed-match evidence | Training and fixture status |
| --- | --- | --- | --- |
| Italy — Serie B | OpenFootball `it.2`: 2018–19, 2019–20, 2020–21, 2024–25 and 2025–26 files exist in the inspected index. Earlier 2013–14 through 2017–18 also exist. 2021–22 through 2023–24 are absent. | 2024–25 JSON: 390 records, 387 explicit full-time score pairs before stage/date exclusions. | Results support probability research after validation; playoff/playout stages must be excluded or kept separate. No verified historical odds or current fixture feed. |
| France — Ligue 2 | OpenFootball `fr.2`: 2018–19, 2019–20, 2020–21, 2024–25 and 2025–26. Earlier 2014–15 through 2017–18 also exist. 2021–22 through 2023–24 absent. | 2024–25 JSON: 306 records with explicit full-time score pairs before exclusions. | Results support probability research. COVID-disrupted 2019–20 is an incomplete season, not an error to fill with invented matches. No verified historical odds or current fixture feed. |
| England — Championship | OpenFootball `en.2`: all 2018–19 through 2025–26 seasons and a 2026–27 file exist; two verified Sportbot Football-Data CSVs cover 2020–21 and 2023–24. | 2024–25 JSON: 557 explicit full-time score pairs, including 5 playoff fixtures. Sportbot CSVs each contain 552 complete unique regular-season fixtures. | Regular-season modelling and limited closing-time bookmaker benchmarking possible. Future fixtures require explicit score/status and freshness validation; an unscored historical row is not automatically an upcoming fixture. |
| Iran — Persian Gulf Pro League | No target file in the inspected consolidated source; no relevant Sportbot archive found. | 0 verified accepted matches. | **PENDING**: reliable downloadable results, competition/season metadata and odds not verified. |
| Argentina — Primera Nacional | No target file in inspected consolidated source. `ar.1` exists only for top division and was rejected as the wrong competition. | 0 verified accepted matches. | **PENDING**: second-tier results and stage metadata unavailable in verified sources. Calendar-season and split-stage rules must be documented before importing. |
| Argentina — Primera C | No target file in inspected consolidated source or relevant Sportbot archive. | 0 verified accepted matches. | **PENDING**: exact division, structure changes, seasons and historical records not verified. Do not substitute Primera B or top-division Argentina data. |
| Italy — Serie C, Group A | No `it.3*` file anywhere in inspected JSON index or relevant Sportbot archive. | 0 verified accepted matches. | **PENDING**: Group A identity and regular-season/stage-specific reliable data not verified. Do not pool other Serie C groups. |
| South Africa — Premier Soccer League | No `za.*` target file in inspected JSON index or relevant Sportbot archive. | 0 verified accepted matches. | **PENDING**: free historical downloadable archive and odds not verified. |
| Kenya — Premier League | No `ke.*` target file in inspected JSON index or relevant Sportbot archive. | 0 verified accepted matches. | **PENDING**: source coverage, status quality, calendar changes and historical odds not verified. |

Counts in this audit describe specific source files, before parser exclusions
and cross-source deduplication. The generated coverage report is authoritative
for accepted training rows and exact season/date counts. File existence does
not imply a complete season, and an archive name does not verify its contents.
The bounded source investigation deliberately stops with six documented gaps
instead of importing unverified data from fragile sites.

## Fields, identity and timing

OpenFootball supplies a competition name, season-specific source path,
calendar date, team1/home and team2/away names, round label and explicit
`score.ft` pairs when available. Some records have a local clock time, but
no explicit zone. Historical modelling uses a conservative date-only cutoff:
no result from the same calendar date is available to any forecast on that
date. A source clock time must not be silently relabelled UTC. Team names
are identifiers within the verified source; cross-source aliases need explicit
review, and ambiguous fuzzy joins must not be accepted automatically.

Football-Data CSVs supply `Date`, `HomeTeam`, `AwayTeam`, `FTHG`, `FTAG`,
`FTR` and bookmaker prices; the two retained files also include `Time`.
Prices have bookmaker labels but no historical collection timestamp. Never
attach their closing odds to a forecast supposedly made earlier. No injury,
lineup, weather, xG, trustworthy standings/incentive history, neutral-venue,
awarded-result or abandoned-match metadata has been verified in these sources.
Missing contextual fields remain unknown, not positive draw signals.

Use source-specific season metadata, including disrupted seasons and format
changes. Reject malformed dates, missing scores, placeholder arrays, wrong
competition/division, invalid goals, conflicting duplicate results and
unconfirmed stages. A score pair alone does not independently prove that a
fixture was played normally; this residual source limitation must remain
visible. For supported regular-season league data, `score.ft` and
`FTHG/FTAG` describe regulation full time. Extra-time and penalty results
are not DrawBot's target.

## Fixtures, prices and update limits

No current bookmaker feed was verified. Timestamped manual/CSV input is the
supported route; supply bookmaker and an explicit UTC collection timestamp.
Unknown, stale or after-kickoff prices cannot become current actionable
quotes. Historical model scores without usable prices establish probability
quality only; they do not establish betting profitability.

Refreshes should cache bytes, record checksums and preserve the previous
verified dataset on network or validation failure. Only the running local
application or an explicitly configured scheduler can refresh data. A
powered-off Windows PC performs no updates. No provider restrictions were
bypassed, no paid source was used, and no fixtures or odds were invented.
