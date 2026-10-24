"""Synthetic football records here are isolated unit tests, never demonstration data."""
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from drawbot.phase2_models import (BASE_FEATURES,FEATURES,CANDIDATES,
    prepare_matches,build_phase2_features,fit_phase2_models,phase2_probabilities,protected_mask)
from drawbot.phase2_research import (TRAIN_END,CHOICE_END,CAL_FIT_END,CAL_DECISION_END,TEST_START,TEST_END,
    PROTOCOL_ID,partitions,paired_brier_interval,choose_candidate,fit_sigmoid,apply_calibration,
    choose_calibration,_artifact,predict_phase2_fixtures,refresh_phase2_artifact,run_phase2_research)
from drawbot.models import dataset_hash


def synthetic_matches(n=50,start='2018-01-01',league='EN2'):
    return pd.DataFrame([{'match_id':f'isolated-{league}-{i}','league':league,'season':'isolated-unit-season',
        'date':d,'home':'Unit Home' if i%2==0 else 'Unit Away','away':'Unit Away' if i%2==0 else 'Unit Home',
        'hg':i%3,'ag':(i+1)%4} for i,d in enumerate(pd.date_range(start,periods=n,tz='UTC'))])


def calibration_frame(n,start,end):
    return pd.DataFrame({'date':pd.to_datetime(np.linspace(pd.Timestamp(start,tz='UTC').value,pd.Timestamp(end,tz='UTC').value,n).astype(np.int64),utc=True),
                         'draw':np.arange(n)%2})


def unit_artifact(matches):
    result=_artifact(matches,'baseline',{'classifiers':{},'trained_leagues':[]},None,'identity')
    result['validation_by_league']={'EN2':{'n':500,'brier':.2,'log_loss':.6}}
    result['calibration_by_league']={}
    return result


def test_protocol_periods_explicitly_protect_prior_test():
    assert TRAIN_END==pd.Timestamp('2022-07-01',tz='UTC')
    assert CHOICE_END==pd.Timestamp('2023-07-01',tz='UTC')
    assert CAL_FIT_END==pd.Timestamp('2024-01-01',tz='UTC')
    assert CAL_DECISION_END==pd.Timestamp('2024-07-01',tz='UTC')
    assert TEST_START==pd.Timestamp('2025-07-01',tz='UTC')
    assert TEST_END==pd.Timestamp('2026-07-01',tz='UTC')
    assert protected_mask(pd.to_datetime(['2024-06-30','2024-07-01','2025-06-30','2025-07-01'],utc=True)).tolist()==[False,True,True,False]


def test_partition_assignments_never_reuse_old_final_labels():
    dates=pd.to_datetime(['2021-01-01','2022-08-01','2023-08-01','2024-02-01','2024-08-01','2025-08-01'],utc=True)
    features=pd.DataFrame({'date':dates,'eligible':True,'league':'EN2','draw':[0,1,0,1,0,1]})
    parts=partitions(features)
    for part in parts.values():assert not protected_mask(part.date).any()
    assert {key:len(parts[key]) for key in ['training','selection','calibration_fit','calibration_decision','test']}==dict.fromkeys(['training','selection','calibration_fit','calibration_decision','test'],1)


def test_same_day_and_future_results_cannot_affect_current_features():
    matches=synthetic_matches(40)
    extra=matches.iloc[-1].copy();extra['match_id']='another-unit';extra['home']='Third Unit';extra['away']='Fourth Unit'
    matches=pd.concat([matches,pd.DataFrame([extra])],ignore_index=True)
    before=build_phase2_features(matches).set_index('match_id')
    changed=matches.copy();changed.loc[changed.date>=matches.date.iloc[20],['hg','ag']]=[7,0]
    after=build_phase2_features(changed.sample(frac=1,random_state=17)).set_index('match_id')
    early=before.date<=matches.date.iloc[20]
    pd.testing.assert_frame_equal(before.loc[early,FEATURES].sort_index(),after.loc[early,FEATURES].sort_index())
    day=matches.date.iloc[-1]
    same=matches.copy();same.loc[same.match_id=='isolated-EN2-39',['hg','ag']]=[4,4]
    last=build_phase2_features(same).set_index('match_id')
    pd.testing.assert_frame_equal(before.loc[before.date==day,FEATURES].sort_index(),last.loc[last.date==day,FEATURES].sort_index())


def test_protected_scores_never_fit_goal_likelihood():
    older=synthetic_matches(30,'2023-01-01')
    protected=synthetic_matches(20,'2024-08-01');protected['match_id']='protected-'+protected.match_id
    later=synthetic_matches(5,'2025-08-01');later['match_id']='later-'+later.match_id
    matches=pd.concat([older,protected,later],ignore_index=True)
    before=build_phase2_features(matches).set_index('match_id')
    altered=matches.copy();altered.loc[protected_mask(altered.date),['hg','ag']]=[7,0]
    after=build_phase2_features(altered).set_index('match_id')
    later_ids=later.match_id
    pd.testing.assert_frame_equal(before.loc[later_ids,['lambda_home','lambda_away']],after.loc[later_ids,['lambda_home','lambda_away']])
    assert not before.loc[later_ids,['baseline','recent_home_attack']].equals(after.loc[later_ids,['baseline','recent_home_attack']])


def test_new_scope_and_unready_rows_are_conservative():
    matches=synthetic_matches(5,league='IT3A')
    assert set(build_phase2_features(matches).league)=={'IT3A'}
    pending=matches.copy();pending['training_eligible']=False;pending['date']=None
    assert prepare_matches(pending).empty
    bad=matches.copy();bad['league']='UNSUPPORTED'
    with pytest.raises(ValueError,match='competition'):build_phase2_features(bad)
    future=matches.iloc[[0]].drop(columns=['hg','ag'])
    row=build_phase2_features(pd.DataFrame(),future).iloc[0]
    assert not row.eligible and row.prior_league_matches==0
    assert np.isfinite(row[FEATURES].to_numpy(float)).all()


@pytest.mark.parametrize('mutation',['duplicate','negative','missing','same_team'])
def test_bad_training_records_fail(mutation):
    matches=synthetic_matches(4)
    if mutation=='duplicate':matches.loc[1,'match_id']=matches.loc[0,'match_id']
    elif mutation=='negative':matches.loc[0,'hg']=-1
    elif mutation=='missing':matches.loc[0,'date']=None
    else:matches.loc[0,'away']=matches.loc[0,'home']
    with pytest.raises(ValueError):build_phase2_features(matches)


def test_rest_congestion_and_rolling_draw_features_are_past_only():
    matches=synthetic_matches(12)
    frame=build_phase2_features(matches)
    assert frame.iloc[0].home_rest_days==7
    assert frame.iloc[5].home_rest_days==1
    assert frame.iloc[5].home_congestion==5
    assert frame.iloc[5].prior_league_matches==5
    assert frame.iloc[5].prior_home_matches==5
    changed=matches.copy();changed.loc[5,['hg','ag']]=[5,5]
    row=build_phase2_features(changed).iloc[5]
    assert row.home_draw_rate==frame.iloc[5].home_draw_rate
    assert row.recent_league_draw_rate==frame.iloc[5].recent_league_draw_rate


def test_classifier_fitting_is_deterministic_and_scales_only_training():
    features=build_phase2_features(synthetic_matches(750))
    one=fit_phase2_models(features)
    two=fit_phase2_models(features)
    assert one['training_n']==550
    for name in ['pooled_logistic','interaction_logistic']:
        a=one['classifiers'][name].named_steps['standardscaler'].mean_
        columns=BASE_FEATURES if name=='pooled_logistic' else FEATURES
        np.testing.assert_allclose(a,features.loc[features.eligible,columns].mean().to_numpy())
    p1,p2=phase2_probabilities(features,one),phase2_probabilities(features,two)
    for key in CANDIDATES:
        np.testing.assert_array_equal(p1[key],p2[key])
        assert np.all((p1[key]>0)&(p1[key]<1))
    weak=features.iloc[:20]
    fallback=phase2_probabilities(weak,fit_phase2_models(weak))
    np.testing.assert_allclose(fallback['pooled_logistic'],weak.baseline)


def test_protected_or_late_classifier_labels_rejected():
    protected=build_phase2_features(synthetic_matches(5,'2024-08-01'))
    with pytest.raises(ValueError,match='Protected'):fit_phase2_models(protected)
    late=build_phase2_features(synthetic_matches(5,'2025-08-01'))
    with pytest.raises(ValueError,match='frozen'):fit_phase2_models(late)


def test_fixed_candidate_gate_uses_selection_only_and_retains_baseline_on_ties():
    frame=calibration_frame(100,'2022-07-01','2023-06-30')
    predictions={name:np.full(len(frame),.5) for name in CANDIDATES}
    assert choose_candidate(frame,predictions)[0]=='baseline'
    predictions['poisson']=.1+.8*frame.draw.to_numpy()
    assert choose_candidate(frame,predictions)[0]=='poisson'
    protected=frame.copy();protected['date']=pd.Timestamp('2024-09-01',tz='UTC')
    with pytest.raises(ValueError,match='selection partition'):choose_candidate(protected,predictions)
    wrong=frame.copy();wrong['date']=pd.Timestamp('2025-09-01',tz='UTC')
    with pytest.raises(ValueError):choose_candidate(wrong,predictions)


def test_calibrator_boundaries_empty_and_minimum_samples():
    frame=calibration_frame(600,'2023-07-01','2023-12-31')
    p=.15+.3*frame.draw.to_numpy()
    model=fit_sigmoid(frame,p)
    assert model is not None
    transformed=apply_calibration([0,.2,.8,1],model)
    assert np.isfinite(transformed).all() and ((transformed>0)&(transformed<1)).all()
    assert apply_calibration([],model).size==0
    np.testing.assert_array_equal(apply_calibration([0,.3,1],None),[0,.3,1])
    assert fit_sigmoid(frame.iloc[:100],p[:100]) is None
    for start in ['2024-08-01','2025-08-01']:
        wrong=frame.copy();wrong['date']=pd.Timestamp(start,tz='UTC')
        with pytest.raises(ValueError):fit_sigmoid(wrong,p)
    with pytest.raises(ValueError):apply_calibration([float('nan')],model)
    with pytest.raises(ValueError):apply_calibration([1.1],model)


def test_calibration_choice_requires_independent_decision_evidence():
    fit=calibration_frame(800,'2023-07-01','2023-12-31')
    raw=.15+.3*fit.draw.to_numpy()
    model=fit_sigmoid(fit,raw)
    decision=calibration_frame(400,'2024-01-01','2024-06-30')
    holdout=.15+.3*decision.draw.to_numpy()
    retained,report=choose_calibration(decision,holdout,model)
    assert retained and report['retained']=='sigmoid'
    assert report['comparison']['interval_95'][1]<0
    assert not choose_calibration(decision.iloc[:20],holdout[:20],model)[0]
    assert not choose_calibration(decision,holdout,None)[0]
    decision['date']=pd.Timestamp('2025-08-01',tz='UTC')
    with pytest.raises(ValueError,match='decision partition'):choose_calibration(decision,holdout,model)


def test_bootstrap_respects_dates_and_repeats_deterministically():
    frame=calibration_frame(100,'2022-07-01','2023-06-30')
    one=paired_brier_interval(frame,np.full(100,.3),np.full(100,.4),repetitions=25)
    assert one==paired_brier_interval(frame,np.full(100,.3),np.full(100,.4),repetitions=25)
    assert one['date_blocks']>=10 and '25 resamples' in one['method']
    with pytest.raises(ValueError):paired_brier_interval(frame,[.3],[.4])


def test_live_probability_freshness_validation_and_artifact_history_guard(tmp_path):
    matches=synthetic_matches(240,'2025-07-01')
    artifact=unit_artifact(matches)
    path=tmp_path/'model.pkl';path.write_bytes(pickle.dumps(artifact))
    fixture=matches.iloc[[-1]].drop(columns=['hg','ag']).copy();fixture['match_id']='isolated-future';fixture['date']+=pd.Timedelta(days=1)
    p=predict_phase2_fixtures(matches,fixture,path)[0]
    assert p['status']=='RESEARCH' and 0<p['probability']<1
    assert p['feature_reference']['validation_n']==500
    assert p['reasoning']['selected_model']=='baseline'
    fixture['date']+=pd.Timedelta(days=90)
    assert predict_phase2_fixtures(matches,fixture,path)[0]['probability'] is None
    artifact['validation_by_league']={};path.write_bytes(pickle.dumps(artifact))
    fixture['date']=matches.date.max()+pd.Timedelta(days=1)
    p=predict_phase2_fixtures(matches,fixture,path)[0]
    assert p['status']=='PASS' and p['probability'] is None
    changed=matches.copy();changed.loc[0,'hg']=6
    with pytest.raises(ValueError,match='differs'):predict_phase2_fixtures(changed,fixture,path)
    fixture['date']=matches.date.max()-pd.Timedelta(days=1)
    with pytest.raises(ValueError,match='backcast'):predict_phase2_fixtures(matches,fixture,path)


def test_history_refresh_never_refits_or_reselects_model(tmp_path):
    first=synthetic_matches(240,'2025-07-01')
    artifact=unit_artifact(first)
    path=tmp_path/'model.pkl';path.write_bytes(pickle.dumps(artifact))
    untouched=path.read_bytes()
    assert refresh_phase2_artifact(first,path)['dataset_hash']==artifact['dataset_hash']
    assert path.read_bytes()==untouched
    more=synthetic_matches(245,'2025-07-01')
    updated=refresh_phase2_artifact(more,path)
    assert updated['selected']==artifact['selected'] and updated['models']==artifact['models']
    assert updated['selection_dataset_hash']==artifact['dataset_hash']
    assert updated['dataset_hash']==dataset_hash(more)
    assert not (tmp_path/'evaluation.json').exists()
    saved=path.read_bytes()
    with pytest.raises(ValueError,match='rollback'):refresh_phase2_artifact(first,path)
    assert path.read_bytes()==saved


def test_phase1_report_location_is_protected():
    old=Path('reports/evaluation.json').read_bytes()
    with pytest.raises(ValueError,match='preserve Phase 1'):run_phase2_research(pd.DataFrame(),'reports')
    assert Path('reports/evaluation.json').read_bytes()==old
