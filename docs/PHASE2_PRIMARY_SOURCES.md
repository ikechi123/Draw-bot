# Phase 2 primary-league acquisition

Audit and acquisition: 24 October 2026. Direct HTTPS access to the free
Football-Data.co.uk CSVs now succeeds; the Phase 1 proxy restriction no longer
blocks these requests. No credentials, paid source, scraping workaround or
provider access-control bypass was used.

## Sources and preserved files

- Historical pattern: `https://www.football-data.co.uk/mmz4281/<YYZZ>/<division>.csv`.
- Exact competitions: `I2` Serie B, `F2` Ligue 2, `E1` Championship.
- Acquired all **27 league-season archives**, 2018–19 through 2026–27.
- Files are independent, content-addressed copies under
  `data/raw/phase2/football-data/<season>/<division>.<sha-prefix>.csv`, with
  adjacent SHA256/provenance manifests and an atomic active-version index.
- Original Phase 1 files are unchanged. Updates add immutable versions rather
  than rewriting earlier raw bytes. Failed/invalid updates retain the last
  verified active version. ETag/HTTP 304 and unchanged bodies reuse caches.
- Source notes: <https://www.football-data.co.uk/notes.txt>.
  CSVs identify `FTHG`, `FTAG`, `FTR` as full-time goals/results. Score and
  result-label consistency, exact division, explicit source-season boundaries,
  duplicate fixtures and future-dated completed scores are checked.

The provider retains its data terms. These downloads are free and used for
personal research; public download availability does not confer a separate
commercial redistribution licence. Acquired bytes, hashes, URLs, retrieval
UTC times and season identifiers are recorded. One legacy file, Serie B
2018–19, is CP1252 rather than UTF-8; its bytes remain unchanged and its
manifest explicitly records that decoding. Other files parse as UTF-8/BOM.

## Accepted coverage

The raw provider files have 10,491 complete score/result rows. Five known
awarded results, explicitly marked in the preserved Phase 1 OpenFootball
archives, are excluded through an auditable status overlay. A further
2025–26 Ligue 2 row (Bastia–Red Star, 5 December 2025) lacks a completed FTR
and is excluded at parsing. The accepted total is **10,486** unique fixtures:

| Season | Championship EN2 | Ligue 2 FR2 | Serie B IT2 |
| --- | ---: | ---: | ---: |
| 2018–19 | 551 | 380 | 341 |
| 2019–20 | 552 | 280 | 380 |
| 2020–21 | 552 | 379 | 379 |
| 2021–22 | 552 | 380 | 380 |
| 2022–23 | 552 | 380 | 380 |
| 2023–24 | 552 | 379 | 380 |
| 2024–25 | 552 | 306 | 379 |
| 2025–26 | 552 | 305 | 380 |
| 2026–27 to retrieval | 132 | 81 | 70 |
| **Total** | **4,547** | **2,870** | **3,069** |

Latest accepted dates: EN2 **20 October 2026**, FR2 **19 October 2026**,
IT2 **18 October 2026**. The formerly missing 2021–22 through 2023–24
Serie B/Ligue 2 seasons are now covered. Counts are observed accepted rows,
not an assumption that every listed season is complete. League structure
changes and the disrupted French 2019–20 season are retained, not filled with
invented matches. The old 2024–25 test period is acquired for provenance and
causal state updates only; Phase 2 candidate selection must exclude it.

## Team identities and source precedence

`data/team_aliases_phase2.json` contains 139 reviewed mappings (41 IT2,
35 FR2, 63 EN2), including older source spelling variants. The evidence file
records unique intersections of same-date, same-home/away-role and exact-score
observations, followed by **at least three complete mapped-fixture score
confirmations for every approved identity**. Flagged source dates are excluded
from alias derivation; no fuzzy joins or guessed suffix removal are used.
There were no unresolved proposed identities or shared-fixture score
disagreements in this overlap audit.

Use one documented preferred source per league-season instead of concatenating
both providers' representations of the same physical matches. Phase 2
Football-Data files cover all primary league-seasons. Reviewed aliases let
new fixture inputs and settlement keys retain consistent identities; original
prediction records must never be rewritten.

## Odds, dates and remaining uncertainty

The parser selects a complete valid Bet365 closing H/D/A triplet when present,
then complete market-average closing prices, then recorded Bet365/average
snapshots. Bookmaker/scenario labels are retained. Invalid/missing prices
remain unavailable and do not delete otherwise valid football results.
**Exact quote timestamps are absent**, so these historical prices do not
establish executable early-time returns. They are not live odds.

Dates are parsed explicitly day-first and kept as date-precision UTC markers
for conservative pre-date features. Source local clock fields are preserved
in raw files; no historical kickoff zone is invented. Neutral venues,
abandonment and awarded-result flags are not comprehensively supplied. Known
awards from verified reference files are excluded, but unmarked provider
errors can remain. This is consistency validation, not independent certification
of every official match report.

## Upcoming-fixture probe

`https://www.football-data.co.uk/fixtures.csv` returned HTTP 200 on the audit
with 31 rows in the target divisions: 12 E1, 9 F2, 10 I2. Some rows were already
past at retrieval; they must be filtered using the actual prediction time.
The matches page (<https://www.football-data.co.uk/matches.php>) states
"Latest fixtures uploaded: 23/10/26 14:36 UK time" and describes generic Friday/
Tuesday odds-collection windows. Those statements do **not** supply exact
per-price collection timestamps. The notes file describes the `Time` field
as kickoff time but does not establish a timezone for every competition;
fixture ingestion must use independently verified or explicitly configured
source timezone, not silently relabel the clock UTC. Fixture cache handling
is implemented separately by the Phase 2 fixture pipeline.

## Adapter APIs

```python
from drawbot.primary_data import acquire_primary, load_primary, primary_exclusions
outcomes = acquire_primary()             # cached defaults, append missing files
outcomes = acquire_primary(refresh=True) # append new valid versions; preserve failures
matches = load_primary()                # common schema, reviewed identities, known awards removed
exclusions = primary_exclusions()       # parser exclusions plus known awarded statuses
```

An optional `raw_dir` argument means the exact provider archive root, defaulting
to `data/raw/phase2/football-data`. No new runtime dependency is required.
