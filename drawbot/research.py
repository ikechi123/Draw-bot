"""Predeclared chronological research, reports, and inference (no betting promises)."""
from __future__ import annotations

import json
import math
import pickle
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .models import (CANDIDATES, FEATURES, build_features, candidate_predictions,
                     dataset_hash, fit_candidates, score_breakdown)

TRAIN_END = pd.Timestamp('2020-07-01', tz='UTC')
VALID_END = pd.Timestamp('2022-07-01', tz='UTC')
TEST_START = pd.Timestamp('2024-07-01', tz='UTC')
TEST_END = pd.Timestamp('2025-07-01', tz='UTC')
PROTOCOL_ID = 'v1-train2020-valid2022-test2024to2025-simplicitygate'


def probability_metrics(y, p) -> dict:
    y, p = np.asarray(y, dtype=float), np.asarray(p, dtype=float)
    if y.ndim != 1 or p.ndim != 1: raise ValueError('Outcomes and probabilities must be one-dimensional')
    if len(y)!=len(p): raise ValueError('Outcome and probability lengths differ')
    if not len(y): return {'n':0, 'draws':0, 'brier':None, 'log_loss':None, 'mean_probability':None, 'draw_rate':None}
    if not np.isfinite(p).all() or ((p<0)|(p>1)).any() or not np.isin(y,[0,1]).all():
        raise ValueError('Invalid outcome or probability')
    clipped=np.clip(p,1e-12,1-1e-12)
    return {'n':len(y), 'draws':int(y.sum()), 'brier':float(np.mean((p-y)**2)),
            'log_loss':float(-np.mean(y*np.log(clipped)+(1-y)*np.log(1-clipped))),
            'mean_probability':float(p.mean()), 'draw_rate':float(y.mean())}


def wilson_interval(successes, n):
    if n < 0 or successes < 0 or successes > n: raise ValueError('Invalid binomial counts')
    if n==0:return None,None
    z=1.959963984540054
    q=successes/n
    centre=(q+z*z/(2*n))/(1+z*z/n)
    margin=z*math.sqrt(q*(1-q)/n+z*z/(4*n*n))/(1+z*z/n)
    return (0. if successes==0 else max(0.,centre-margin)),(1. if successes==n else min(1.,centre+margin))


def calibration_table(frame: pd.DataFrame, probability='probability') -> pd.DataFrame:
    rows=[]
    if frame.empty:return pd.DataFrame(columns=['lower','upper','n','mean_probability','draw_rate','wilson_low','wilson_high'])
    probability_metrics(frame.draw, frame[probability])
    indices=np.minimum((frame[probability].to_numpy(float)*10).astype(int),9)
    for index in range(10):
        lower,upper=index/10,(index+1)/10
        part=frame.loc[indices==index]
        n=len(part)
        low, high=wilson_interval(int(part.draw.sum()),n)
        rows.append({'lower':lower,'upper':upper,'n':n,
                     'mean_probability':float(part[probability].mean()) if n else None,
                     'draw_rate':float(part.draw.mean()) if n else None,'wilson_low':low,'wilson_high':high})
    return pd.DataFrame(rows)


def block_intervals(frame: pd.DataFrame, repetitions=200) -> dict:
    """Resample whole UTC dates to retain within-date outcome dependence."""
    if frame.empty:return {}
    parts=[part for _,part in frame.groupby('date')]
    rng=np.random.default_rng(1729)
    brier, loss=[],[]
    for _ in range(repetitions):
        sample=pd.concat([parts[i] for i in rng.integers(0,len(parts),len(parts))],ignore_index=True)
        metric=probability_metrics(sample.draw,sample.probability)
        brier.append(metric['brier']);loss.append(metric['log_loss'])
    return {'method':f'UTC-date block bootstrap; {repetitions} resamples; seed 1729; sampling uncertainty only',
            'brier_95':[float(x) for x in np.quantile(brier,[.025,.975])],
            'log_loss_95':[float(x) for x in np.quantile(loss,[.025,.975])]}


def select_candidate(validation_frame, predictions, repetitions=200):
    """Predeclared simplicity gate, based only on chronological validation data."""
    metrics={name:probability_metrics(validation_frame.draw,p) for name,p in predictions.items()}
    best=min(CANDIDATES,key=lambda name:(metrics[name]['brier'],metrics[name]['log_loss'],CANDIDATES.index(name)))
    comparisons={}
    dates=pd.to_datetime(validation_frame.date,utc=True).dt.normalize()
    y=validation_frame.draw.to_numpy(float)
    baseline=np.square(np.asarray(predictions['baseline'])-y)
    for name in CANDIDATES:
        if name=='baseline': continue
        delta=np.square(np.asarray(predictions[name])-y)-baseline
        grouped=pd.DataFrame({'date':dates.to_numpy(),'delta':delta}).groupby('date').delta.agg(['sum','count'])
        if len(grouped)<10:
            interval=None
        else:
            rng=np.random.default_rng(1729)
            sums=grouped['sum'].to_numpy(float); counts=grouped['count'].to_numpy(float)
            samples=rng.integers(0,len(grouped),size=(repetitions,len(grouped)))
            estimates=sums[samples].sum(axis=1)/counts[samples].sum(axis=1)
            interval=[float(x) for x in np.quantile(estimates,[.025,.975])]
        comparisons[name]={'brier_difference_from_baseline':float(np.mean(delta)),
                           'paired_date_bootstrap_95':interval,
                           'date_blocks':len(grouped)}
    credible=best!='baseline' and comparisons[best]['brier_difference_from_baseline']<=-.001 \
        and comparisons[best]['paired_date_bootstrap_95'] is not None \
        and comparisons[best]['paired_date_bootstrap_95'][1]<0
    return (best if credible else 'baseline'),metrics,comparisons


def _group_metrics(frame, column):
    return {str(key):probability_metrics(part.draw,part.probability) for key,part in frame.groupby(column)}


def run_research(matches: pd.DataFrame, outdir) -> dict:
    """Run the fixed research protocol. Final test never participates in selection."""
    outdir=Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
    features=build_features(matches)
    if features.empty:raise ValueError('No completed historical matches')
    eligible=features.loc[features.eligible].copy()
    train=eligible.loc[eligible.date.lt(TRAIN_END)]
    valid=eligible.loc[eligible.date.ge(TRAIN_END)&eligible.date.lt(VALID_END)]
    test=eligible.loc[eligible.date.ge(TEST_START)&eligible.date.lt(TEST_END)]
    if train.empty or valid.empty or test.empty:
        raise ValueError(f'Protocol needs eligible training, validation, and final-test matches; got {len(train)}, {len(valid)}, {len(test)}')
    validation_predictions=candidate_predictions(valid,fit_candidates(train))
    selected,validation,validation_comparisons=select_candidate(valid,validation_predictions)
    # Refit classifier on pre-test data only. Goal features already use pre-day history.
    test_predictions=candidate_predictions(test,fit_candidates(eligible.loc[eligible.date.lt(TEST_START)]))
    final=test.copy();final['probability']=test_predictions[selected]
    final['model']=selected;final['period']='final_test'
    final['date']=pd.to_datetime(final.date,utc=True)
    final['month']=final.date.dt.strftime('%Y-%m')
    validation_frame=valid.copy();validation_frame['probability']=validation_predictions[selected]
    validation_frame['model']=selected;validation_frame['period']='validation'
    final_metrics=probability_metrics(final.draw,final.probability)
    league_validation={}
    for lg, part in valid.groupby('league'):
        mask=valid.league.eq(lg).to_numpy()
        league_validation[lg]={name:probability_metrics(part.draw,p[mask]) for name,p in validation_predictions.items()}
    calibration=calibration_table(final)
    calibration.to_csv(outdir/'calibration.csv',index=False)
    calibration_by_league=[]
    for lg,part in final.groupby('league'):
        c=calibration_table(part);c.insert(0,'league',lg);calibration_by_league.append(c)
    pd.concat(calibration_by_league,ignore_index=True).to_csv(outdir/'calibration_by_league.csv',index=False)
    pd.concat([validation_frame,final],ignore_index=True).to_csv(outdir/'historical_predictions.csv',index=False)
    source_hash=dataset_hash(matches)
    version='drawbot-v1-'+source_hash[:12]+'-'+selected
    # Live artifact coefficients may use later completed matches, never the held-out report.
    artifact=_make_artifact(matches,features,selected)
    from .data import atomic_bytes
    atomic_bytes(outdir/'model.pkl',pickle.dumps(artifact,pickle.HIGHEST_PROTOCOL))
    odds_columns={'odds_home','odds_draw','odds_away'}
    market={'n':0,'reason':'No complete valid historical H/D/A odds; no profitability inference'}
    if odds_columns.issubset(final.columns):
        prices=final[list(sorted(odds_columns))].apply(pd.to_numeric,errors='coerce')
        good=prices.notna().all(axis=1)&np.isfinite(prices).all(axis=1)&prices.gt(1).all(axis=1)
        if good.any():
            odds=final.loc[good,['odds_home','odds_draw','odds_away']].astype(float)
            fair=(1/odds.odds_draw)/(1/odds).sum(axis=1)
            market=probability_metrics(final.loc[good,'draw'],fair)
            market['scenario']='Historical recorded snapshot; unknown timestamps cannot establish earlier availability'
            market['model_on_identical_matches']=probability_metrics(final.loc[good,'draw'],final.loc[good,'probability'])
    report={'protocol':'docs/EVALUATION_PROTOCOL.md v1','dataset_hash':source_hash,'model_version':version,
            'generated_at':datetime.now(timezone.utc).isoformat(),'selected_model':selected,
            'selection_rule':'Lowest validation Brier/logloss candidate only if baseline Brier improvement >=0.001 and paired date-bootstrap 95% upper difference <0; otherwise baseline',
            'partitions':{'training_end_exclusive':TRAIN_END.isoformat(),'validation_end_exclusive':VALID_END.isoformat(),'test_start':TEST_START.isoformat(),
                          'test_end_exclusive':TEST_END.isoformat(),'training_n':len(train),'validation_n':len(valid),'test_n':len(test)},
            'total_matches':len(features),'cold_start_excluded':int((~features.eligible).sum()),
            'cold_start_by_league':{str(lg):int((~part.eligible).sum()) for lg,part in features.groupby('league')},
            'validation':validation,'validation_vs_baseline':validation_comparisons,'validation_by_league':league_validation,
            'final_test':final_metrics,'final_test_candidates':{name:probability_metrics(test.draw,p) for name,p in test_predictions.items()},
            'final_test_by_league':_group_metrics(final,'league'),'final_test_by_season':_group_metrics(final,'season'),
            'final_test_by_month':_group_metrics(final,'month'),'uncertainty':block_intervals(final),
            'market_benchmark':market,
            'selection_summary':{'policy':'All eligible forecasts for probability evaluation; no historical BET selections',
                'n':len(final),'draws':int(final.draw.sum()),'mean_probability':float(final.probability.mean()),
                'draw_rate':float(final.draw.mean()),'selection_frequency':float(len(final)/max(1,len(features.loc[features.date.ge(TEST_START)&features.date.lt(TEST_END)])))},
            'calibration_statement':'Empirical reliability only; probabilities are not advertised as calibrated without supporting evidence.',
            'limitations':['Date-only sources with unknown kickoff timezone; conservative whole-day cutoff.',
                'Missing league-seasons and cold-start teams restrict generalizability.',
                'No independent prospective results; no validated BET recommendations.',
                'No timestamped injuries, standings incentives, xG, lineups or tactical inputs.',
                'No nonlinear feature search or partial pooling; fixed small candidate budget.',
                'Bootstrap intervals do not account for all model/data uncertainty or cross-date serial dependence.',
                'The 2022-24 gap is used for pre-test refitting and feature updates only, not model selection.',
                'Sportbot previously inspected some later archives; held-out data is not a pristine prospective assessment.']}
    (outdir/'evaluation.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    lines=['# DrawBot research result','',f'Selected on chronological validation: **{selected}**.',
           f'Final untouched test: {len(final)} eligible fixtures; Brier {final_metrics["brier"]:.6f}; log loss {final_metrics["log_loss"]:.6f}.',
           f'Baseline test Brier: {report["final_test_candidates"]["baseline"]["brier"]:.6f}.',
           '','Model selection used probability quality, not profit. Test outcomes did not choose the candidate.',
           'No profitability claim: historical prices need valid timing, complete coverage and realistic settlement.',
           'No BET status is available. Higher draw probability does not establish value.',
           '', 'Full sample sizes, league/season/month metrics and bootstrap intervals: evaluation.json.',
           'Empirical probability-band reliability: calibration.csv and calibration_by_league.csv.',
           'Raw forecasts and reproducible feature references: historical_predictions.csv.',
           'Protocol and exclusions: docs/EVALUATION_PROTOCOL.md and the data coverage/exclusion reports.']
    (outdir/'RESEARCH.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return report


def _make_artifact(matches,features,selected):
    eligible=features.loc[features.eligible]
    if selected not in CANDIDATES: raise ValueError('Unknown selected model')
    if eligible.empty: raise ValueError('No eligible historical training rows')
    source_hash=dataset_hash(matches)
    return {'format':1,'selected':selected,'models':fit_candidates(eligible),'dataset_hash':source_hash,
            'trained_through':features.date.max().isoformat(),
            'model_version':'drawbot-v1-'+source_hash[:12]+'-'+selected,'features':FEATURES,
            'eligible_leagues':sorted(eligible.league.unique()),'protocol':PROTOCOL_ID,
            'warning':'Load only locally generated trusted pickle. No post-hoc calibration. RESEARCH/PASS only.'}


def _validate_artifact(artifact):
    if artifact.get('format')!=1: raise ValueError('Unsupported model artifact')
    if artifact.get('selected') not in CANDIDATES: raise ValueError('Unknown selected model in artifact')
    if artifact.get('protocol')!=PROTOCOL_ID: raise ValueError('Unknown research protocol in artifact')
    if artifact.get('features')!=FEATURES: raise ValueError('Artifact feature schema differs from this version')


def refresh_artifact(matches: pd.DataFrame, artifact_path) -> dict:
    """Refit deployment coefficients without selecting models or reopening final test.

    The originally selected candidate and original research dataset reference are
    retained. Save atomically only after all fitting and integrity checks pass.
    Trusted local artifacts only: pickle must never be loaded from user uploads.
    """
    path=Path(artifact_path)
    with path.open('rb') as f: previous=pickle.load(f)
    _validate_artifact(previous)
    if matches.empty: raise ValueError('Cannot refresh with no historical matches')
    last=pd.to_datetime(matches.date,utc=True).max()
    if last<pd.Timestamp(previous['trained_through']):
        raise ValueError('Refusing refresh that removes newer verified historical results')
    if dataset_hash(matches)==previous['dataset_hash']: return previous
    features=build_features(matches)
    artifact=_make_artifact(matches,features,previous['selected'])
    artifact['selection_dataset_hash']=previous.get('selection_dataset_hash',previous['dataset_hash'])
    artifact['refreshed_at']=datetime.now(timezone.utc).isoformat()
    from .data import atomic_bytes
    atomic_bytes(path,pickle.dumps(artifact,pickle.HIGHEST_PROTOCOL))
    return artifact


def predict_fixtures(matches: pd.DataFrame, fixtures: pd.DataFrame, artifact_path, max_history_age_days=60) -> list[dict]:
    """Forecast future fixtures with trusted locally generated artifact; withhold cold starts."""
    with Path(artifact_path).open('rb') as f:artifact=pickle.load(f)
    _validate_artifact(artifact)
    if dataset_hash(matches)!=artifact['dataset_hash']:
        raise ValueError('Historical data differs from trained model; rerun research/train first')
    if fixtures.empty:return []
    dates=pd.to_datetime(fixtures.date,utc=True)
    trained=pd.Timestamp(artifact['trained_through'])
    if dates.dt.normalize().le(trained.normalize()).any():
        raise ValueError('Live artifact cannot predict dates on/before its final training day')
    features=build_features(matches,fixtures)
    predictions=candidate_predictions(features,artifact['models'])[artifact['selected']]
    output=[]
    for (_,r),p in zip(features.iterrows(),predictions):
        prior=matches.loc[(matches.league==r.league)&(pd.to_datetime(matches.date,utc=True)<r.date)]
        last_date=pd.to_datetime(prior.date,utc=True).max() if len(prior) else pd.NaT
        history_age=(pd.Timestamp(r.date)-last_date).days if pd.notna(last_date) else None
        stale=history_age is None or history_age > max_history_age_days
        eligible=bool(r.eligible) and not stale
        warnings=[]
        if stale: warnings.append(f'Historical results are {history_age} days old at fixture date; refresh before using forecasts')
        if not bool(r.eligible): warnings.append('Insufficient verified team or league match history; probability withheld')
        row={key:r[key] for key in ['match_id','league','home','away']}
        if 'season' in r and pd.notna(r.season):row['season']=r.season
        row.update(date=pd.Timestamp(r.date).isoformat(),probability=float(p) if eligible else None,
            warnings=warnings,history_age_days=history_age,
            baseline=float(r.baseline),lambda_home=float(r.lambda_home),lambda_away=float(r.lambda_away),
            reliability='RESEARCH: empirical calibration in reports; no individual confidence guarantee' if eligible else ('STALE_HISTORY' if stale else 'INSUFFICIENT_HISTORY'),
            status='RESEARCH' if eligible else 'PASS',model_version=artifact['model_version'],
            feature_reference={'dataset_hash':artifact['dataset_hash'],'prior_league_matches':int(r.prior_league_matches),
                               'prior_home_matches':int(r.prior_home_matches),'prior_away_matches':int(r.prior_away_matches),
                               'cutoff':'strictly before UTC fixture date; no same-day results'},
            reasoning={'expected_home_goals':float(r.lambda_home),'expected_away_goals':float(r.lambda_away),
                       'elo_gap_scaled':float(r.elo_gap),'recent_goal_difference_gap':float(r.recent_goal_gap),
                       'league_draw_baseline':float(r.baseline),'score_draw_contributions':score_breakdown(r.lambda_home,r.lambda_away),
                       'score_distribution_model':'Independent Poisson diagnostic, not a decomposition of a classifier or league-baseline forecast',
                       'limitations':'No injuries, confirmed lineups or incentive model; prices are external, not model features.'})
        output.append(row)
    return output
