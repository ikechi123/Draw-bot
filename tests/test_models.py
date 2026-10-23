"""Synthetic values in this module are isolated statistical unit tests only."""
from pathlib import Path
import pickle

import numpy as np
import pandas as pd
import pytest
from scipy.stats import poisson

from drawbot.models import (CANDIDATES, FEATURES, GoalModel, build_features,
    candidate_predictions, dataset_hash, dc_probability, draw_probability,
    fit_candidates, score_breakdown)
from drawbot.research import (TRAIN_END, VALID_END, TEST_START, TEST_END,
    block_intervals, calibration_table, predict_fixtures, probability_metrics,
    select_candidate, wilson_interval, refresh_artifact, PROTOCOL_ID)


def synthetic_matches(n=50):
    dates=pd.date_range('2019-01-01',periods=n,tz='UTC')
    return pd.DataFrame([{'match_id':f'unit-{i}', 'league':'EN2','season':'2018-19',
        'date':d,'home':'Unit Home' if i%2==0 else 'Unit Away',
        'away':'Unit Away' if i%2==0 else 'Unit Home','hg':i%3,'ag':(i+1)%4}
        for i,d in enumerate(dates)])


def test_predeclared_partitions_include_all_initial_leagues():
    assert TRAIN_END==pd.Timestamp('2020-07-01',tz='UTC')
    assert VALID_END==pd.Timestamp('2022-07-01',tz='UTC')
    assert TEST_START==pd.Timestamp('2024-07-01',tz='UTC')
    assert TEST_END==pd.Timestamp('2025-07-01',tz='UTC')


@pytest.mark.parametrize('lh,la',[(0.,0.),(0.,1.),(1.,0.),(.2,.3),(1.4,1.1),(4.8,4.9),(30.,30.)])
def test_exact_draw_probability_includes_tail(lh,la):
    k=np.arange(200)
    exact=np.sum(poisson.pmf(k,lh)*poisson.pmf(k,la))
    assert draw_probability(lh,la)==pytest.approx(exact,abs=1e-13)
    details=score_breakdown(lh,la)
    assert min(details.values())>=0
    assert sum(details.values())==pytest.approx(exact,abs=1e-13)


@pytest.mark.parametrize('lh,la',[(-1,1),(1,-1),(float('nan'),1),(1,float('inf'))])
def test_draw_probability_rejects_invalid_rates(lh,la):
    with pytest.raises(ValueError):draw_probability(lh,la)


def test_dixon_coles_low_cells_preserve_normalization():
    lh,la,rho=1.4,1.1,-.05
    grid=np.outer(poisson.pmf(np.arange(40),lh),poisson.pmf(np.arange(40),la))
    grid[0,0]*=1-lh*la*rho
    grid[0,1]*=1+lh*rho
    grid[1,0]*=1+la*rho
    grid[1,1]*=1-rho
    assert grid.min()>=0
    assert grid.sum()==pytest.approx(1.,abs=1e-13)
    assert np.trace(grid)==pytest.approx(dc_probability(lh,la,rho),abs=1e-13)
    with pytest.raises(ValueError):dc_probability(10,10,-.2)
    with pytest.raises(ValueError):dc_probability(1,1,float('nan'))


def test_future_outcomes_cannot_change_prior_features():
    matches=synthetic_matches(50)
    before=build_features(matches)
    changed=matches.copy()
    changed.loc[changed.date>=matches.date.iloc[25],['hg','ag']]=[7,0]
    after=build_features(changed)
    early=before.date<=matches.date.iloc[25]
    pd.testing.assert_frame_equal(before.loc[early,FEATURES],after.loc[early,FEATURES])


def test_same_date_results_are_not_visible_and_row_order_is_irrelevant():
    matches=synthetic_matches(25)
    extra=matches.iloc[-1].copy()
    extra['match_id']='unit-last-other'
    extra['home']='Third Unit';extra['away']='Fourth Unit'
    matches=pd.concat([matches,pd.DataFrame([extra])],ignore_index=True)
    before=build_features(matches).set_index('match_id')
    matches.loc[matches.match_id=='unit-24',['hg','ag']]=[8,8]
    after=build_features(matches.sample(frac=1,random_state=1729)).set_index('match_id')
    pd.testing.assert_frame_equal(before[FEATURES].sort_index(),after[FEATURES].sort_index())


def test_goal_fit_cutoff_excludes_same_day_and_future():
    matches=synthetic_matches(20)
    cutoff=matches.date.iloc[10]
    early=GoalModel().fit(matches,cutoff)
    changed=matches.copy();changed.loc[changed.date>=cutoff,['hg','ag']]=[9,0]
    later=GoalModel().fit(changed,cutoff)
    assert later.expected('Unit Home','Unit Away')==pytest.approx(early.expected('Unit Home','Unit Away'))


def test_empty_history_and_unseen_team_have_conservative_withholding():
    fixtures=synthetic_matches(1).drop(columns=['hg','ag'])
    features=build_features(pd.DataFrame(),fixtures)
    assert len(features)==1 and not bool(features.eligible.iloc[0])
    assert features.prior_league_matches.iloc[0]==0
    assert np.isfinite(features[FEATURES].to_numpy()).all()
    assert build_features(pd.DataFrame()).empty
    assert all(len(v)==0 for v in candidate_predictions(pd.DataFrame(),{}).values())


@pytest.mark.parametrize('change', ['duplicate','league','missing','score','same_team'])
def test_training_table_rejects_bad_identity_and_outcomes(change):
    m=synthetic_matches(5)
    if change=='duplicate':m.loc[1,'match_id']=m.loc[0,'match_id']
    elif change=='league':m.loc[0,'league']='IR1'
    elif change=='missing':m.loc[0,'hg']=None
    elif change=='score':m.loc[0,'hg']=-1
    else:m.loc[0,'away']=m.loc[0,'home']
    with pytest.raises(ValueError):build_features(m)


def test_repeatable_training_and_probability_bounds():
    features=build_features(synthetic_matches(220))
    fitted1=fit_candidates(features)
    fitted2=fit_candidates(features)
    p1=candidate_predictions(features,fitted1)
    p2=candidate_predictions(features,fitted2)
    assert set(p1)==set(CANDIDATES)
    for name in p1:
        assert np.all((p1[name]>0)&(p1[name]<1))
        np.testing.assert_array_equal(p1[name],p2[name])


def test_binary_metrics_and_calibration_include_every_boundary_once():
    p=np.arange(11)/10
    frame=pd.DataFrame({'probability':p,'draw':np.arange(11)%2})
    table=calibration_table(frame)
    assert table.n.sum()==11
    assert table.iloc[-1]['n']==2
    assert table.iloc[0]['n']==1
    assert probability_metrics([],[])['n']==0
    assert probability_metrics([0,1],[0,1])['brier']==0
    for bad in ([float('nan')],[1.1],[-.1]):
        with pytest.raises(ValueError):probability_metrics([0],bad)
    with pytest.raises(ValueError):probability_metrics([[0]],[[.2]])
    with pytest.raises(ValueError):probability_metrics([2],[.2])
    with pytest.raises(ValueError):calibration_table(pd.DataFrame({'draw':[0],'probability':[1.1]}))
    assert wilson_interval(0,0)==(None,None)
    assert wilson_interval(0,10)[0]==0
    assert wilson_interval(10,10)[1]==1
    with pytest.raises(ValueError):wilson_interval(11,10)


def test_bootstrap_is_repeatable_and_reports_real_repetition_budget():
    frame=pd.DataFrame({'date':pd.date_range('2020-01-01',periods=10,tz='UTC'),
                        'draw':[0,1]*5,'probability':[.3]*10})
    a=block_intervals(frame,repetitions=10)
    assert a==block_intervals(frame,repetitions=10)
    assert '10 resamples' in a['method']
    assert a['brier_95'][0]<=a['brier_95'][1]


def test_conservative_selection_gate_retains_baseline_without_credible_gain():
    frame=pd.DataFrame({'date':pd.date_range('2020-01-01',periods=20,tz='UTC'),'draw':[0,1]*10})
    predictions={c:np.full(20,.5) for c in CANDIDATES}
    chosen,_,_=select_candidate(frame,predictions)
    assert chosen=='baseline'
    predictions['poisson']=frame.draw.to_numpy()*.8+.1
    chosen,_,details=select_candidate(frame,predictions)
    assert chosen=='poisson'
    assert details['poisson']['paired_date_bootstrap_95'][1]<0


def test_dataset_hash_captures_competition_and_season():
    m=synthetic_matches(3)
    assert dataset_hash(m)==dataset_hash(m.iloc[::-1])
    changed=m.copy();changed.loc[0,'season']='changed'
    assert dataset_hash(m)!=dataset_hash(changed)


def test_future_forecast_withholds_stale_history_and_rejects_backcast(tmp_path):
    m=synthetic_matches(220)
    features=build_features(m)
    artifact={'format':1,'selected':'baseline','models':fit_candidates(features),
        'dataset_hash':dataset_hash(m),'trained_through':m.date.max().isoformat(),
        'model_version':'synthetic-unit-artifact','protocol':PROTOCOL_ID,'features':FEATURES}
    path=tmp_path/'model.pkl'
    path.write_bytes(pickle.dumps(artifact))
    f=m.iloc[[-1]].drop(columns=['hg','ag']).copy()
    f['match_id']='unit-future'
    f['date']=m.date.max()+pd.Timedelta(days=1)
    p=predict_fixtures(m,f,path)[0]
    assert p['status']=='RESEARCH' and 0<p['probability']<1
    f['date']=m.date.max()+pd.Timedelta(days=100)
    p=predict_fixtures(m,f,path)[0]
    assert p['status']=='PASS' and p['probability'] is None and p['warnings']
    f['date']=m.date.max()
    with pytest.raises(ValueError,match='training day'):predict_fixtures(m,f,path)
    changed=m.copy();changed.loc[0,'hg']=9
    with pytest.raises(ValueError,match='differs'):predict_fixtures(changed,f,path)


@pytest.mark.parametrize('field,value', [('selected','unknown'),('protocol','unknown')])
def test_refresh_refuses_unknown_model_or_protocol(tmp_path,field,value):
    path=tmp_path/'model.pkl'
    artifact={'format':1,'selected':'baseline','protocol':PROTOCOL_ID,'features':FEATURES}
    artifact[field]=value
    old=pickle.dumps(artifact);path.write_bytes(old)
    with pytest.raises(ValueError):refresh_artifact(synthetic_matches(220),path)
    assert path.read_bytes()==old


def test_refresh_preserves_selection_without_reopening_test(tmp_path):
    from drawbot.research import _make_artifact
    first=synthetic_matches(220)
    initial=_make_artifact(first,build_features(first),'baseline')
    path=tmp_path/'model.pkl';path.write_bytes(pickle.dumps(initial))
    all_matches=synthetic_matches(225)
    updated=refresh_artifact(all_matches,path)
    assert updated['selected']=='baseline'
    assert updated['protocol']==PROTOCOL_ID
    assert updated['selection_dataset_hash']==initial['dataset_hash']
    assert updated['dataset_hash']==dataset_hash(all_matches)
    assert updated['trained_through']==all_matches.date.max().isoformat()
    assert not (tmp_path/'evaluation.json').exists()
    saved=path.read_bytes()
    assert refresh_artifact(all_matches,path)['dataset_hash']==updated['dataset_hash']
    assert path.read_bytes()==saved
    with pytest.raises(ValueError,match='removes newer'):refresh_artifact(first,path)
    assert path.read_bytes()==saved
