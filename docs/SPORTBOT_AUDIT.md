# Sportbot reuse audit

Inspected 23 October 2026, read-only clone of
[`ikechi123/sport-bot-new1`](https://github.com/ikechi123/sport-bot-new1)
at commit `18e0ff6732f602828badba5a21ad9c1c4e0c0436`.
DrawBot has no runtime dependency on that checkout. Sportbot's branches and
working tree were not changed. Initial Git requests timed out with HTTP 503;
native Git access subsequently succeeded without requesting a token.

## Relevant components inspected

| Sportbot component | Finding and DrawBot treatment |
| --- | --- |
| `research/streaming_poisson.py` | Uses decayed home/away attack and defence sufficient statistics and predicts all fixtures on a date before recording that date's scores. Useful design reference for efficient, date-safe features. Multiplicative goal-rate adjustment is a heuristic, not a jointly fitted opponent-strength likelihood. |
| `models/football_markets.py` | Explicit Poisson tail-mass validation and a fixed `rho=-0.10` Dixon–Coles candidate. Useful reference for normalization checks and distinguishing a fixed variant from fitted Dixon–Coles estimation. |
| `models/odds.py` | Implements decimal break-even probability, probability edge and per-unit expected return, with range validation. |
| `crossleague/promoted_history.py` | Rejects placeholder score arrays; only explicit `score.ft` results count. Keeps second-tier results separate from first-tier results. |
| `research/RESEARCH_REPORT.md` | Earlier Sportbot research found no defensible positive-EV strategy. Those first-division results are not evidence of DrawBot performance. |
| `research/crossleague_output/uploaded_backfills_manifest.json` | Two Championship files were archived, explicitly not integrated into the Sportbot first-division model. |

No Sportbot source code was copied verbatim. No standalone source-code license
was found in the inspected checkout. DrawBot uses independently implemented
statistical methods; this report attributes the inspected design references.
The user explicitly authorized reuse of relevant verified datasets from their
repository. The original providers retain their own data terms.

## Small relevant datasets reused

Only two target-competition CSV files were copied. Other first-division
datasets, private predictions, bookmaker-account observations and unrelated
research tables were not imported.

| Sportbot source path, under `data/raw/supplemental/football_data/championship/` | Rows | Dates | Draws | Valid Bet365 1X2 / closing 1X2 triplets |
| --- | ---: | --- | ---: | ---: |
| `2020-21/E1.csv` | 552 | 2020-09-11–2021-05-08 | 139 | 552 / 552 |
| `2023-24/E1.csv` | 552 | 2023-08-04–2024-05-04 | 129 | 552 / 552 |

Each file was parsed independently: all rows have `Div=E1`, unique
date/home/away keys, nonnegative integer full-time goals and consistent
home/draw/away result labels. These are regular-season Championship archives.
Odds fields include `B365H/D/A` and `B365CH/CD/CA`. Exact collection
timestamps are absent; they cannot establish when a particular historical
quote became available. Closing prices support a closing-time research
scenario only. They are not current prices.

Preserved copies live under `data/raw/sportbot/<season>/E1.csv`, with adjacent
metadata recording the pinned repository commit, retrieval URL, provider
URL, retrieval time, byte count and SHA256. Original provider download times
are unknown. Acquisition preserves the exact Git-checkout bytes. Sportbot's
older upload manifest described CRLF bytes, while Git stores LF bytes;
converting LF to CRLF in memory reproduces both older manifest hashes. The
acquired files themselves were not rewritten.

| Season | SHA256 of preserved acquired bytes |
| --- | --- |
| 2020-21 | `384237d843416ff4110d170bfde50b3339e0df7fe7ef9fd6becc32ad6bda478e` |
| 2023-24 | `b15667ef20b683db7d42a8d75f1008cee78f3b3d65b32ff1c1acc9211b2ba806` |

Sportbot also contains OpenFootball Championship JSON for 2024–25 and
2025–26. DrawBot obtains those free public-domain files directly instead of
copying a redundant version. Earlier Sportbot work examined those archives,
so that history is not a completely fresh independent evaluation period.
Keep prospective saved predictions as the future independent assessment.
