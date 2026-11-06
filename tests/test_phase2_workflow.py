"""Real-data replay and original-artifact preservation; no invented historical kickoffs."""
import hashlib
import json
import pickle
import subprocess
import sys
from pathlib import Path
import pandas as pd
from drawbot.data import ROOT,load_matches
from drawbot.phase2_data import load_phase2_matches
from drawbot.phase2_models import build_phase2_features,fit_phase2_models
from drawbot.phase2_research import _artifact,predict_phase2_fixtures,CHOICE_END
from drawbot.primary_data import canonical_primary_team


def original_hashes():
    reference=json.loads((ROOT/'data/phase1_fingerprints.json').read_text(encoding='utf-8'))
    actual={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in reference['files']}
    assert actual==reference['files']
    return actual


def test_all_original_raw_inputs_and_reports_preserved():
    assert len(original_hashes())>=40


def test_new_dataset_coverage_seasons_aliases_and_quarantine():
    frame=load_phase2_matches()
    assert len(frame)>=10815 and frame.match_id.is_unique
    assert set(frame.league)=={'EN2','FR2','IT2','IT3A'}
    assert frame.season.notna().all() and frame.date.dt.tz is not None
    for league in ['EN2','IT2','FR2']:
        assert {'2021-22','2022-23','2023-24','2026-27'}.issubset(set(frame.loc[frame.league==league,'season']))
        assert frame.loc[frame.league==league,'date'].max()>=pd.Timestamp('2026-10-18',tz='UTC')
    aliases=json.loads((ROOT/'data/team_aliases.json').read_text(encoding='utf-8'))['EN2']
    for native,canonical in aliases.items():assert canonical_primary_team('EN2',native)==canonical


def test_real_data_phase2_forecast_replay_with_protected_period_excluded(tmp_path):
    matches=load_phase2_matches()
    history=matches.loc[(matches.league=='EN2')&(matches.date<pd.Timestamp('2026-10-20',tz='UTC'))].copy()
    target=matches.loc[(matches.league=='EN2')&(matches.date==pd.Timestamp('2026-10-20',tz='UTC'))].copy()
    assert len(history)>4000 and len(target)>0
    features=build_phase2_features(history)
    training=features.loc[features.eligible&(features.date<CHOICE_END)]
    fitted=fit_phase2_models(training)
    # A predeclared baseline replay; target outcomes do not select any model.
    artifact=_artifact(history,'baseline',fitted,None,'identity')
    validation=features.loc[features.eligible&(features.date>=pd.Timestamp('2022-07-01',tz='UTC'))&(features.date<CHOICE_END)]
    artifact['validation_by_league']={'EN2':{'n':len(validation)}}
    artifact['calibration_by_league']={}
    path=tmp_path/'trusted.pkl';path.write_bytes(pickle.dumps(artifact))
    columns=['match_id','league','season','date','home','away']
    forecasts=predict_phase2_fixtures(history,target[columns],path)
    assert len(forecasts)==len(target)
    assert all(r['status']=='RESEARCH' and 0<r['probability']<1 for r in forecasts)
    assert all(r['feature_reference']['validation_n']==len(validation) for r in forecasts)
    changed=target.copy();changed[['hg','ag']]=[30,0]
    assert forecasts==predict_phase2_fixtures(history,changed[columns],path)


def test_phase2_prepare_cli_preserves_original_files(tmp_path):
    before=original_hashes()
    result=subprocess.run([sys.executable,'-m','drawbot','--reports',str(tmp_path/'reports'),'phase2-prepare'],cwd=ROOT,text=True,capture_output=True)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['matches']>=10815
    coverage=json.loads((tmp_path/'reports/phase2/coverage.json').read_text(encoding='utf-8'))
    assert len(coverage)==9 and sum(x['training_ready'] for x in coverage)==3
    assert next(x for x in coverage if x['league']=='IR1')['historical_archive_count']==6019
    assert original_hashes()==before


def test_exact_research_source_snapshot_reproduces_dataset_hash():
    from drawbot.models import dataset_hash
    index=ROOT/'reports/phase2/primary_index_snapshot.json'
    frame=load_phase2_matches(primary_index=index)
    report=json.loads((ROOT/'reports/phase2/evaluation.json').read_text(encoding='utf-8'))
    assert dataset_hash(frame)==report['dataset_hash']
