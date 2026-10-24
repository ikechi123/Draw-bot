# Phase 2 protocol — declared before comparisons

Protocol ID: `phase2-v1-202210-202607-protected-phase1`. This document and the fixed candidate definitions were written before running Phase 2 model comparisons. This is a new research experiment; Phase 1 reports, raw files and model artifacts remain unchanged.

## Chronology and protected period

- Initial classifier training: all eligible dates strictly before **2022-07-01**.
- Candidate selection: **2022-07-01 ≤ date < 2023-07-01**.
- Calibration fitting: **2023-07-01 ≤ date < 2024-01-01**.
- Calibration decision: **2024-01-01 ≤ date < 2024-07-01**.
- Protected Phase 1 final test: **2024-07-01 ≤ date < 2025-07-01**. These rows are never fitted as classifier/goal-model/calibrator labels, never scored for Phase 2 selection, and never inspected to tune this experiment. Their observed results may update strictly causal historical counts, Elo and form for later predictions, as those results would have been known by then.
- New chronological test: **2025-07-01 ≤ date < 2026-07-01**. These outcomes never select the candidate, calibration transformation, features or hyperparameters. Goal models and historical states update walk-forward using only strictly earlier dates; global classifier and calibration coefficients stay frozen.
- Later records: current-history refresh and deployment state only, not additional selection or a second reported test.

Some 2025–26 source records were already used to fit Phase 1 deployment artifacts. The new test is out of sample for this separately frozen Phase 2 selection process, but is not a pristine unseen prospective assessment. A genuinely independent assessment requires future saved forecasts. Source availability determines sample sizes; missing leagues/periods are reported rather than filled or silently substituted. A league needs at least 200 prior matches and each team at least five prior appearances for probability evaluation.

## Fixed small candidate budget

Exactly five candidates; no hyperparameter or feature search:

1. The existing Beta(8.4,21.6) expanding league draw-rate baseline.
2. Jointly fitted ridge-regularized team attack/defence Poisson, separate historical home/away scoring intercepts, 365-day half-life, four-year window, monthly prior-date refits and ridge 10; exact infinite equal-score sum.
3. The same Poisson with fixed Dixon–Coles rho −0.05, validating nonnegative low-score cells and normalization.
4. Pooled logistic regression with league indicators, standardized pre-match features, L2 C=0.3, no class weighting or resampling.
5. The same model plus a small fixed interaction set (strength balance × low scoring, defensive/attacking balance and squared total/goals gap); L2 C=0.1.

Feature definitions: prior league frequency and decayed frequency; expected goals/total/gap; opponent-adjusted attack/defence Poisson rates; Elo strength gap; long-run and 90-day-decayed attacking/defensive form; opponent-adjusted recent result residuals against prior Elo expectation; home/away scoring rates; both teams' historical draw rates; verified rest-day gaps and number of prior fixtures in the past 14 days; experience; nine explicit competition indicators. Fixed shrinkage priors and 90-day form weighting are statistical priors, never invented observations. Unknown injuries, lineups, xG, tactical context, standings incentives and weather remain unknown. No bookmaker prices enter prediction models. Rows explicitly marked `training_eligible=False` (for example, archives without reliable season metadata) are excluded before feature construction; verified historical-only coverage is not automatically model-ready.

The best candidate on selection Brier replaces baseline only if Brier improves by at least 0.001 and its paired date-block bootstrap 95% upper difference from baseline is below zero. Log loss breaks Brier ties; otherwise retain baseline. Bootstrap: 200 resamples, seed 1729, at least 10 distinct dates. This is a conservative selection rule, not proof after model search.

After selection, classifiers are refitted once on eligible dates before 2023-07-01, then frozen for calibration fitting, calibration decision, the new final test and the initial deployment artifact. This deliberately avoids attaching a fitted calibrator to a different refitted classifier. Goal-model and team-state inputs continue their predeclared causal monthly/daily updates. A classifier candidate requires 500 training rows and both classes; a league absent from adequate training falls back to the baseline.

## Calibration decision and outputs

Fit a single global regularized sigmoid to the selected model's logits only on the calibration-fitting partition, requiring at least 500 rows, both classes and at least 50 instances of each outcome. Retain it only when the separate calibration-decision partition has at least 250 rows, both outcomes, at least 10 dates, Brier improves by ≥0.0005, paired date-bootstrap 95% upper Brier difference is below zero, and log loss does not worsen. Otherwise preserve identity calibration. No transformation is fitted to or chosen with the new test.

Report sample counts and exclusions; Brier/log loss and probability-band reliability with Wilson intervals; results by league/season/month; date-block sampling intervals and paired differences; calibrated-versus-identity decision evidence; source hash/protocol/model version. Aggregate intervals are not individual-match confidence and do not include all model/data uncertainty. Report an honest null result if match-specific models or calibration fail the gates.

All forecasts remain RESEARCH/PASS. New live forecasts need at least 100 separate selection-period predictions in that league, league history no older than 60 days and both teams observed within 180 days; stale or unsupported forecasts withhold numerical probability. Historical odds with unknown availability timestamps cannot establish an executable betting edge. Do not use historical profit to choose models or calibration, and do not enable BET status.
