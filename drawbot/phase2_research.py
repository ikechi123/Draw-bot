"""Separate frozen Phase 2 experiment, chronological calibration and deployment.

No Phase 1 reports/artifacts are read to choose or tune the new candidates.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from .data import atomic_bytes, write_json
from .models import dataset_hash, score_breakdown
from .research import probability_metrics, calibration_table
from .phase2_models import (CANDIDATES, FEATURES, build_phase2_features,
    fit_phase2_models, phase2_probabilities, protected_mask)

PROTOCOL_ID='phase2-v1-202210-202607-protected-phase1'
TRAIN_END=pd.Timestamp('2022-07-01',tz='UTC')
CHOICE_END=pd.Timestamp('2023-07-01',tz='UTC')
CAL_FIT_END=pd.Timestamp('2024-01-01',tz='UTC')
CAL_DECISION_END=pd.Timestamp('2024-07-01',tz='UTC')
TEST_START=pd.Timestamp('2025-07-01',tz='UTC')
TEST_END=pd.Timestamp('2026-07-01',tz='UTC')


def partitions(features):
    """Protected prior-test labels are absent from every fitting/selection partition."""
    eligible=features.loc[features.eligible & ~protected_mask(features.date)].copy()
    return {
        'training':eligible.loc[eligible.date<TRAIN_END],
        'selection':eligible.loc[(eligible.date>=TRAIN_END)&(eligible.date<CHOICE_END)],
        'calibration_fit':eligible.loc[(eligible.date>=CHOICE_END)&(eligible.date<CAL_FIT_END)],
        'calibration_decision':eligible.loc[(eligible.date>=CAL_FIT_END)&(eligible.date<CAL_DECISION_END)],
        'test':eligible.loc[(eligible.date>=TEST_START)&(eligible.date<TEST_END)],
        'coefficient_refit':eligible.loc[eligible.date<CHOICE_END],
    }


def paired_brier_interval(frame,left,right,repetitions=200):
    if len(frame)!=len(left) or len(frame)!=len(right):raise ValueError('Probability lengths disagree')
    probability_metrics(frame.draw,left);probability_metrics(frame.draw,right)
    if frame.empty:return {'n':0,'mean_difference':None,'date_blocks':0,'interval_95':None}
    delta=(np.asarray(left)-frame.draw.to_numpy(float))**2-(np.asarray(right)-frame.draw.to_numpy(float))**2
    grouped=pd.DataFrame({'date':pd.to_datetime(frame.date,utc=True).to_numpy(),'delta':delta}).groupby('date').delta.agg(['sum','count'])
    interval=None
    if len(grouped)>=10:
        rng=np.random.default_rng(1729)
        sampled=rng.integers(0,len(grouped),size=(repetitions,len(grouped)))
        sums,counts=grouped['sum'].to_numpy(),grouped['count'].to_numpy()
        estimates=sums[sampled].sum(axis=1)/counts[sampled].sum(axis=1)
        interval=[float(x) for x in np.quantile(estimates,[.025,.975])]
    return {'n':len(frame),'mean_difference':float(delta.mean()),'date_blocks':len(grouped),'interval_95':interval,
            'method':f'Paired UTC-date block bootstrap, {repetitions} resamples, seed 1729; sampling variability only'}


def choose_candidate(frame,predictions):
    if len(frame) and not ((frame.date>=TRAIN_END)&(frame.date<CHOICE_END)).all():
        raise ValueError('Model choice must use the declared selection partition')
    scores={name:probability_metrics(frame.draw,predictions[name]) for name in CANDIDATES}
    if frame.empty:raise ValueError('No eligible model-selection records')
    best=min(CANDIDATES,key=lambda name:(scores[name]['brier'],scores[name]['log_loss'],CANDIDATES.index(name)))
    comparisons={name:paired_brier_interval(frame,predictions[name],predictions['baseline']) for name in CANDIDATES if name!='baseline'}
    improvement=comparisons.get(best)
    credible=improvement is not None and improvement['mean_difference']<=-.001 \
        and improvement['interval_95'] is not None and improvement['interval_95'][1]<0
    return (best if credible else 'baseline'),scores,comparisons


def _logits(probabilities):
    values=np.asarray(probabilities,dtype=float)
    if not np.isfinite(values).all() or ((values<0)|(values>1)).any():raise ValueError('Invalid calibration probabilities')
    bounded=np.clip(values,1e-6,1-1e-6)
    return np.log(bounded/(1-bounded)).reshape(-1,1)


def fit_sigmoid(frame,probabilities):
    if len(frame)!=len(probabilities):raise ValueError('Calibration lengths disagree')
    if len(frame) and protected_mask(frame.date).any():raise ValueError('Protected final-test labels cannot fit calibration')
    if len(frame) and not ((frame.date>=CHOICE_END)&(frame.date<CAL_FIT_END)).all():raise ValueError('Calibration fitting must use the declared partition')
    counts=frame.draw.value_counts() if len(frame) else pd.Series(dtype=int)
    if len(frame)<500 or len(counts)!=2 or counts.min()<50:return None
    model=LogisticRegression(C=1.,max_iter=1000,random_state=1729)
    model.fit(_logits(probabilities),frame.draw.astype(int))
    return model


def apply_calibration(probabilities,calibrator):
    if not len(probabilities):return np.array([],dtype=float)
    logits=_logits(probabilities)
    if calibrator is None:return np.asarray(probabilities,dtype=float).copy()
    return np.clip(calibrator.predict_proba(logits)[:,1],1e-6,1-1e-6)


def choose_calibration(frame,raw,calibrator):
    if len(frame) and not ((frame.date>=CAL_FIT_END)&(frame.date<CAL_DECISION_END)).all():
        raise ValueError('Calibration choice must use the declared decision partition')
    calibrated=apply_calibration(raw,calibrator)
    identity=probability_metrics(frame.draw,raw)
    transformed=probability_metrics(frame.draw,calibrated)
    evidence=paired_brier_interval(frame,calibrated,raw)
    enough=len(frame)>=250 and frame.draw.nunique()==2
    improvement=enough and calibrator is not None and evidence['mean_difference']<=-.0005 \
        and evidence['interval_95'] is not None and evidence['interval_95'][1]<0 \
        and transformed['log_loss']<=identity['log_loss']
    return bool(improvement),{'identity':identity,'sigmoid':transformed,'comparison':evidence,
                            'retained':'sigmoid' if improvement else 'identity','sigmoid_fitted':calibrator is not None,
                            'reason':'Predeclared Brier/bootstrap/log-loss gate satisfied' if improvement else 'Insufficient separate validation evidence for a calibration change'}


def _metric_groups(frame,column):
    return {str(key):probability_metrics(part.draw,part.probability) for key,part in frame.groupby(column)}


def _sampling_intervals(frame,repetitions=200):
    if frame.empty:return {}
    p=np.clip(frame.probability.to_numpy(float),1e-12,1-1e-12);y=frame.draw.to_numpy(float)
    scores=pd.DataFrame({'date':frame.date.to_numpy(),'brier':(p-y)**2,'loss':-(y*np.log(p)+(1-y)*np.log(1-p)),'n':1})
    grouped=scores.groupby('date')[['brier','loss','n']].sum()
    rng=np.random.default_rng(1729);index=rng.integers(0,len(grouped),size=(repetitions,len(grouped)))
    counts=grouped.n.to_numpy()[index].sum(axis=1)
    result={'method':f'UTC-date block bootstrap; {repetitions} resamples; seed 1729; no individual-match confidence claim'}
    for name in ['brier','loss']:
        sample=grouped[name].to_numpy()[index].sum(axis=1)/counts
        result['log_loss_95' if name=='loss' else 'brier_95']=[float(v) for v in np.quantile(sample,[.025,.975])]
    return result


def _artifact(matches,selected,fitted,calibrator,calibration_method):
    fingerprint=dataset_hash(matches)
    return {'format':2,'protocol':PROTOCOL_ID,'features':FEATURES,'selected':selected,'models':fitted,
            'calibrator':calibrator,'calibration_method':calibration_method,'dataset_hash':fingerprint,
            'selection_dataset_hash':fingerprint,'state_data_through':pd.to_datetime(matches.date,utc=True).max().isoformat(),
            'trained_through':pd.to_datetime(matches.date,utc=True).max().isoformat(),
            'coefficient_training_end_exclusive':CHOICE_END.isoformat(),
            'calibration_fitting_end_exclusive':CAL_FIT_END.isoformat(),
            'model_version':'drawbot-phase2-'+fingerprint[:12]+'-'+selected+'-'+calibration_method,
            'warning':'Trusted local pickle only. Frozen classifier/calibration coefficients; RESEARCH/PASS only.'}


def run_phase2_research(matches,outdir):
    """One deterministic predeclared experiment; never overwrites Phase 1 artifacts."""
    outdir=Path(outdir)
    if outdir.resolve()==Path(__file__).resolve().parents[1].joinpath('reports').resolve():
        raise ValueError('Use a separate reports/phase2 directory; preserve Phase 1 reports')
    outdir.mkdir(parents=True,exist_ok=True)
    features=build_phase2_features(matches)
    if features.empty:raise ValueError('No completed historical data')
    groups=partitions(features)
    for name in ['training','selection','test']:
        if groups[name].empty:raise ValueError(f'No eligible {name} records in declared Phase 2 period')
    choice_predictions=phase2_probabilities(groups['selection'],fit_phase2_models(groups['training']))
    selected,selection_scores,selection_evidence=choose_candidate(groups['selection'],choice_predictions)
    frozen_models=fit_phase2_models(groups['coefficient_refit'])
    cal_fit=groups['calibration_fit'];cal_decision=groups['calibration_decision']
    fit_predictions=phase2_probabilities(cal_fit,frozen_models)[selected]
    calibrator=fit_sigmoid(cal_fit,fit_predictions)
    decision_predictions=phase2_probabilities(cal_decision,frozen_models)[selected]
    retain,calibration_evidence=choose_calibration(cal_decision,decision_predictions,calibrator)
    retained=calibrator if retain else None
    test=groups['test'].copy()
    raw_test=phase2_probabilities(test,frozen_models)
    test['uncalibrated_probability']=raw_test[selected]
    test['probability']=apply_calibration(raw_test[selected],retained)
    test['month']=test.date.dt.strftime('%Y-%m')
    test['period']='phase2_test';test['model']=selected
    artifact=_artifact(matches,selected,frozen_models,retained,'sigmoid' if retain else 'identity')
    artifact['validation_by_league']={str(league):probability_metrics(part.draw,choice_predictions[selected][groups['selection'].league.eq(league).to_numpy()]) for league,part in groups['selection'].groupby('league')}
    artifact['calibration_by_league']={str(league):probability_metrics(part.draw,apply_calibration(decision_predictions[cal_decision.league.eq(league).to_numpy()],retained)) for league,part in cal_decision.groupby('league')}
    atomic_bytes(outdir/'model.pkl',pickle.dumps(artifact,pickle.HIGHEST_PROTOCOL))
    calibration_table(test).to_csv(outdir/'calibration.csv',index=False)
    by_league=[]
    for league,part in test.groupby('league'):
        bands=calibration_table(part);bands.insert(0,'league',league);by_league.append(bands)
    pd.concat(by_league,ignore_index=True).to_csv(outdir/'calibration_by_league.csv',index=False)
    predictions=groups['selection'].copy();predictions['probability']=choice_predictions[selected];predictions['period']='phase2_selection';predictions['model']=selected
    pd.concat([predictions,test],ignore_index=True).to_csv(outdir/'historical_predictions.csv',index=False)
    report={'protocol':PROTOCOL_ID,'protocol_document':'docs/PHASE2_PROTOCOL.md',
        'generated_at':datetime.now(timezone.utc).isoformat(),'dataset_hash':artifact['dataset_hash'],
        'selected_model':selected,'calibration_method':artifact['calibration_method'],'model_version':artifact['model_version'],
        'partitions':{name:{'n':len(frame),'by_league':{str(k):int(v) for k,v in frame.groupby('league').size().items()},
                        'start':frame.date.min().isoformat() if len(frame) else None,
                        'end':frame.date.max().isoformat() if len(frame) else None} for name,frame in groups.items()},
        'selection_rule':'Baseline retained unless selection Brier improvement >=0.001 and paired date bootstrap95% upper difference<0',
        'selection_candidates':selection_scores,'selection_vs_baseline':selection_evidence,
        'selection_by_league':artifact['validation_by_league'],'calibration_by_league':artifact['calibration_by_league'],
        'calibration_decision':calibration_evidence,'calibrator_fit_n':len(cal_fit),
        'final_test':probability_metrics(test.draw,test.probability),
        'final_test_uncalibrated':probability_metrics(test.draw,test.uncalibrated_probability),
        'final_test_candidates':{name:probability_metrics(test.draw,p) for name,p in raw_test.items()},
        'final_test_by_league':_metric_groups(test,'league'),'final_test_by_season':_metric_groups(test,'season'),
        'final_test_by_month':_metric_groups(test,'month'),'uncertainty':_sampling_intervals(test),
        'selected_test_vs_baseline':paired_brier_interval(test,test.probability,raw_test['baseline']),
        'cold_start_excluded':int((~features.eligible).sum()),
        'phase1_protection':{'start':'2024-07-01','end_exclusive':'2025-07-01',
            'rows_excluded_from_fit_choice_calibration':int(protected_mask(features.date).sum()),
            'policy':'Old final outcomes may update causal count/Elo/form states for later dates; never fit likelihood/classifier/calibrator labels or selection scores'},
        'limitations':['New test is not pristine prospective history: some source records previously entered Phase 1 deployment fitting.',
            'Source date-only cutoffs cannot reconstruct unknown intraday quote/kickoff timestamps.',
            'Classifier and calibration coefficients frozen before decision/test; no post-test refit or search.',
            'Goal models refit monthly using only earlier dates and excluding the prior protected test; no same-day outcomes.',
            'Unknown injuries/lineups/xG/incentives/weather are not invented; missing leagues remain pending.',
            'Date-block intervals omit some cross-date dependence, parameter uncertainty and source uncertainty.',
            'Calibration is retained only with separate validation support, not guaranteed per league.',
            'No BET status or established betting edge; bookmaker prices do not enter these models.']}
    report['partitions']['test_n']=len(test)
    write_json(outdir/'evaluation.json',report)
    final=report['final_test'];baseline=report['final_test_candidates']['baseline']
    (outdir/'RESEARCH.md').write_text('\n'.join(['# DrawBot Phase 2 research','',
        f"Selected on 2022–23 validation: **{selected}**; calibration **{artifact['calibration_method']}**.",
        f"New 2025–26 test: **{final['n']}** eligible matches; Brier **{final['brier']:.6f}**, log loss **{final['log_loss']:.6f}**.",
        f"Existing baseline on identical matches: Brier **{baseline['brier']:.6f}**, log loss **{baseline['log_loss']:.6f}**.",
        '', 'The 2024–25 previous final test was excluded from Phase 2 fitting, model-choice and calibration labels.',
        'This is chronological retrospective research, not a pristine prospective assessment. All predictions remain RESEARCH/PASS.',
        'No odds-assisted tuning or betting-profit selection. No profitability or calibrated individual-confidence claim.',
        'See evaluation.json and calibration CSVs for sample sizes, selection evidence, league/season/month results and limitations.'])+'\n',encoding='utf-8')
    return report


def _validate_artifact(artifact):
    if artifact.get('format')!=2 or artifact.get('protocol')!=PROTOCOL_ID or artifact.get('features')!=FEATURES:
        raise ValueError('Incompatible Phase 2 artifact')
    if artifact.get('selected') not in CANDIDATES or artifact.get('calibration_method') not in ('identity','sigmoid'):
        raise ValueError('Unsupported Phase 2 model/calibration')
    if (artifact['calibration_method']=='sigmoid') != (artifact.get('calibrator') is not None):
        raise ValueError('Calibration artifact is inconsistent')


def refresh_phase2_artifact(matches,artifact_path):
    """Refresh verified causal history references, preserving evaluated frozen models."""
    path=Path(artifact_path)
    with path.open('rb') as stream:artifact=pickle.load(stream)
    _validate_artifact(artifact)
    if matches.empty:raise ValueError('No verified history')
    latest=pd.to_datetime(matches.date,utc=True).max()
    if latest<pd.Timestamp(artifact['state_data_through']):raise ValueError('Refusing historical rollback')
    fingerprint=dataset_hash(matches)
    if fingerprint==artifact['dataset_hash']:return artifact
    artifact=dict(artifact)
    artifact.update(dataset_hash=fingerprint,state_data_through=latest.isoformat(),trained_through=latest.isoformat(),
        refreshed_at=datetime.now(timezone.utc).isoformat(),
        model_version='drawbot-phase2-'+fingerprint[:12]+'-'+artifact['selected']+'-'+artifact['calibration_method'])
    atomic_bytes(path,pickle.dumps(artifact,pickle.HIGHEST_PROTOCOL))
    return artifact


def predict_phase2_fixtures(matches,fixtures,artifact_path,max_history_age_days=60):
    with Path(artifact_path).open('rb') as stream:artifact=pickle.load(stream)
    _validate_artifact(artifact)
    if dataset_hash(matches)!=artifact['dataset_hash']:raise ValueError('Historical data differs; refresh the Phase 2 artifact first')
    if fixtures.empty:return []
    dates=pd.to_datetime(fixtures.date,utc=True).dt.normalize()
    if (dates<CAL_DECISION_END).any():
        raise ValueError('Live artifact cannot forecast before its calibration decision period ended')
    if (dates<pd.Timestamp(artifact['state_data_through']).normalize()).any():
        raise ValueError('Live Phase 2 artifact cannot backcast before its latest history date')
    features=build_phase2_features(matches,fixtures)
    raw=phase2_probabilities(features,artifact['models'])[artifact['selected']]
    probabilities=apply_calibration(raw,artifact['calibrator'])
    output=[]
    historical_dates=pd.to_datetime(matches.date,utc=True)
    for (_,row),p in zip(features.iterrows(),probabilities):
        old=matches.loc[(matches.league==row.league)&(historical_dates<row.date)]
        last=pd.to_datetime(old.date,utc=True).max() if len(old) else pd.NaT
        age=(row.date-last).days if pd.notna(last) else None
        warnings=[]
        if age is None or age>max_history_age_days:warnings.append('Verified league history is stale; refresh results before forecasting')
        if not bool(row.eligible):warnings.append('Insufficient verified league/team history')
        team_stale=any(pd.isna(row[key]) or (row.date-row[key]).days>180 for key in ['prior_home_date','prior_away_date'])
        if team_stale:warnings.append('At least one team lacks a verified appearance within 180 days')
        validation=artifact.get('validation_by_league',{}).get(str(row.league),{})
        validation_n=int(validation.get('n',0))
        if validation_n<100:warnings.append('Fewer than 100 separate Phase 2 validation forecasts in this league; probability withheld')
        eligible=bool(row.eligible) and age is not None and age<=max_history_age_days and not team_stale and validation_n>=100
        result={key:row[key] for key in ['match_id','league','home','away']}
        if 'season' in row and pd.notna(row.season):result['season']=row.season
        result.update(date=row.date.isoformat(),probability=float(p) if eligible else None,
            status='RESEARCH' if eligible else 'PASS',reliability='RESEARCH: chronological validation; no individual-confidence guarantee' if eligible else 'INSUFFICIENT_OR_STALE_HISTORY',
            warnings=warnings,history_age_days=age,model_version=artifact['model_version'],
            baseline=float(row.baseline),lambda_home=float(row.lambda_home),lambda_away=float(row.lambda_away),
            feature_reference={'dataset_hash':artifact['dataset_hash'],'protocol':PROTOCOL_ID,
                'prior_league_matches':int(row.prior_league_matches),'prior_home_matches':int(row.prior_home_matches),
                'prior_away_matches':int(row.prior_away_matches),'validation_n':validation_n,'calibration':artifact['calibration_method'],
                'coefficient_training_end_exclusive':artifact['coefficient_training_end_exclusive'],
                'cutoff':'strictly before source calendar date; no same-day result updates'},
            reasoning={'selected_model':artifact['selected'],'calibration':artifact['calibration_method'],
                'expected_home_goals':float(row.lambda_home),'expected_away_goals':float(row.lambda_away),
                'elo_gap_scaled':float(row.elo_gap),'opponent_adjusted_form_gap':float(row.opponent_form_gap),
                'home_rest_days_capped':int(row.home_rest_days),'away_rest_days_capped':int(row.away_rest_days),
                'prior14day_home_fixtures':int(row.home_congestion),'prior14day_away_fixtures':int(row.away_congestion),
                'league_draw_baseline':float(row.baseline),'score_draw_contributions':score_breakdown(row.lambda_home,row.lambda_away),
                'diagnostic_warning':'Poisson equal-score contributions are goal-model diagnostics, not a decomposition of a logistic or baseline probability.',
                'league_validation':validation,'league_calibration_decision':artifact.get('calibration_by_league',{}).get(str(row.league),{}),
                'limitations':'No invented injuries, lineups, xG, standings incentives or bookmaker features.'})
        output.append(result)
    return output
