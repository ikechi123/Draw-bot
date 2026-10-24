# Phase 2 secondary-source audit — 24 October 2026

This bounded audit added one explicit Group A season and three dated country
archives. It did not expand DrawBot beyond the nine requested competitions.
Original Phase 1 files were not rewritten. New artifacts live under
`data/raw/phase2/secondary/`; see their adjacent manifests for source URL,
retrieval time, SHA256, source revision, derivation and limitations.

## Verified coverage

| Requested competition | Source and observed dates | Accepted completed results | Seasons / readiness |
| --- | --- | ---: | --- |
| Iran — Persian Gulf Pro League (`IR1`) | David Schoch's consolidated top-tier country archive, `competition=iran`; 2001-11-02–2025-09-21 | 6,019 of 6,027 source rows | **Archived, not training-ready**: exact source seasons and stages are absent. No invented calendar-based season labels. |
| Argentina — Primera Nacional (`AR2`) | No exact-division free downloadable artifact verified in the bounded audit | 0 | **Pending**. Consolidated source Argentina data is top-division and was rejected for this target. |
| Argentina — Primera C (`AR4`) | No exact-division free downloadable artifact verified | 0 | **Pending**. Do not substitute Argentina top division, Primera Nacional or Primera B. |
| Italy — Serie C, Group A (`IT3A`) | OpenFootball Italy, explicit `2024-25/3-seriec_a.txt`; 2024-08-23–2025-03-23 | 329 of 380 scheduled fixtures | Explicit partial **2024–25 regular season**. 51 unscored rows excluded. Only one stale season was found; no current forecast readiness or fresh Phase 2 validation sample. |
| South Africa — Premier Soccer League (`ZA1`) | Consolidated top-tier country archive, `competition=south-africa`; 2000-08-08–2025-09-21 | 6,140 of 6,170 source rows | **Archived, not training-ready**: seasons/stages unavailable. |
| Kenya — Premier League (`KE1`) | Consolidated top-tier country archive, `competition=kenya`; 2001-02-24–2025-09-22 | 5,922 of 6,115 source rows | **Archived, not training-ready**: seasons/stages unavailable, including known calendar/format complications that must be resolved before training. |

There are **18,410 accepted dated results** across these four source targets.
Of those, 18,081 country-archive results are deliberately quarantined from
training because season/stage metadata is unverified. These counts are archive
coverage, not an assertion of 18,410 newly training-ready observations.
None supplies a current fixture feed, bookmaker prices, price-collection times,
verified injury/lineup/xG data or comprehensive awarded/neutral-venue flags.

## Consolidated source: schochastics/football-data

- Repository: <https://github.com/schochastics/football-data>
- Inspected commit: `6ba5e7e8f8657b6ccdeb0e89778765423f8d5aaf`.
- Exact source URL:
  <https://raw.githubusercontent.com/schochastics/football-data/6ba5e7e8f8657b6ccdeb0e89778765423f8d5aaf/data/results/games.parquet>
- Original source size: **16,400,261 bytes**.
- Original SHA256: `a3f4ec5d922179bd15a7fba889471e71cffa4800cb5109982e956610e658db8d`.
- License: [Open Data Commons Attribution License 1.0](https://opendatacommons.org/licenses/by/1-0/).
  Attribution: **David Schoch, schochastics/football-data**. DrawBot selected
  country-specific rows and serialized those selected rows to CSV; no
  endorsement is implied.

The README describes 207 top-tier domestic leagues and says data reaches 2023;
the inspected actual country records reach September 2025. The README cutoff
is therefore stale. Actual parsed dates, not that old summary, determine the
coverage above. The source itself warns about older result errors and
inconsistently resolved team mergers/splits.

Available original fields are `home`, `away`, `date`, `gh`, `ga`, `full_time`,
`competition`, `home_ident`, `away_ident`, both team countries/codes/continents,
competition continent and `level`. Unique original team identifiers are
retained alongside names. `full_time=F` means regulation time; `E` and `P`
include extra time/penalties and are excluded. An `F` flag with missing goals
still does **not** establish a completed result. Noninteger/negative/invalid
scores, wrong competition/level, duplicate conflicts and absent identifiers
are rejected. The files contain no exact season, round, status or odds fields.

The original 16MB source is preserved byte-for-byte in the ignored private
`.drawbot/source-cache/schochastics/<commit>/games.parquet` cache. It is not
committed merely to retain unrelated countries. The three small country CSVs
are explicitly **derived source slices**, not claimed to be original provider
raw bytes. Their manifests record the original hash, exact country predicate,
reader/serializer and their own byte hashes. `README.source.md` preserves the
source attribution/codebook. No source scores were filled or invented.

Wikipedia season-reference requests were blocked by the environment proxy
with CONNECT 403. Country repository checks did not reveal an alternative
verified season map. These facts do not establish that metadata cannot exist;
they explain why seasons remain unknown here. Calendar-only guessing would
mis-handle Kenya's transitions, disrupted seasons and potential voided results,
so these archives remain excluded from model fitting and live forecasts.

## Explicit Group A source: OpenFootball Italy

- Repository: <https://github.com/openfootball/italy>.
- Commit: `48954d163c312aa705efacb64f771267031fe6eb`.
- Exact retained source:
  <https://raw.githubusercontent.com/openfootball/italy/48954d163c312aa705efacb64f771267031fe6eb/2024-25/3-seriec_a.txt>.
- License: **CC0 1.0** public-domain dedication, verified in `LICENSE.md`.

Group A is explicit in the filename, with the source title “Italian Serie C
(North & Central West) 2024/25” and its 20-team fixture set. The adapter accepts
only that exact identity, explicit 2024–25 season and numbered matchdays 1–38.
It validates calendar dates/weekday consistency, keeps regulation score pairs,
rejects flagged/ambiguous stages and does not read half-time scores as final.
The source's local clock values have no explicit timezone; historical features
use whole-date buckets rather than fictional UTC kickoffs.

The complete repository tree was inspected: only 2024–25 had
`3-seriec_a.txt`; adjacent files were Groups B/C and were not imported. The
other 51 scheduled Group A fixtures lack completed scores. They are excluded
from historical results and are not relabelled as upcoming fixtures in 2026.
This season lies in DrawBot's previously used final-test interval, so it is
not a fresh period for Phase 2 selection or calibration assessment.

## Other bounded checks

`footballcsv/iran`, `footballcsv/argentina`, `footballcsv/kenya`,
`footballcsv/south-africa`, `openfootball/iran`, `openfootball/kenya`,
`openfootball/south-africa` and `openfootball/argentina-leagues` returned
repository-not-found. `footballcsv/italy` contained format documentation,
without the required match archives. `openfootball/africa` contained only
international-football documentation, not the requested domestic leagues.
`https://www.football-data.co.uk/new/ZAF.csv` returned HTTP 404, which rules
out that URL only; it is not proof that all free South African coverage is
absent. No paid services, credentials, access-control workarounds or fragile
HTML score scraping were used.

## Reproduction and APIs

Ordinary application use reads the included verified small files and requires
no extra dependency:

```python
from drawbot.secondary_data import acquire_secondary, load_secondary_matches, secondary_coverage
acquire_secondary()  # Verifies/reuses shipped artifacts without network calls.
season_verified = load_secondary_matches()  # IT3A only.
archive = load_secondary_matches(include_unmapped=True)  # Includes quarantined rows.
coverage = secondary_coverage()
```

To rebuild absent country slices from the pinned consolidated source, install
optional `pyarrow==20.0.0` and call `acquire_secondary()` again. It verifies the
original Parquet checksum before extraction; existing verified slices are
reused. This is a reproducible pinned acquisition procedure, not a promise of
fresh results. Missing season/stage labels must be independently verified and
versioned before changing a quarantined archive's training eligibility.

Executed checks: `.venv/bin/python -m pytest -q tests/test_secondary_data.py`
→ **22 passed**. Real-file checks exercise the Group A opening 0–0 and actual
country archive counts; synthetic values appear only in isolated parser tests.
