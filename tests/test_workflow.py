"""End-to-end replay uses real historical matches and source dates, never invented kickoffs."""
import json
import pickle
import subprocess
from pathlib import Path

import pandas as pd
import pytest
from drawbot.data import ROOT, load_matches, parse_openfootball
from drawbot.models import build_features
from drawbot.research import _make_artifact, predict_fixtures


def test_real_historical_prediction_end_to_end(tmp_path):
    matches=load_matches()
    # Genuine archived Championship fixtures, selecting dates before inspecting outcomes.
    history=matches.loc[(matches.league=='EN2')&(matches.date<pd.Timestamp('2021-05-01',tz='UTC'))].copy()
    targets=matches.loc[(matches.league=='EN2')&(matches.date==pd.Timestamp('2021-05-01',tz='UTC'))].copy()
    assert len(history)>1000 and len(targets)>0
    features=build_features(history)
    # This replay's fixed baseline is not selected with the target outcomes.
    artifact=_make_artifact(history,features,'baseline')
    path=tmp_path/'model.pkl';path.write_bytes(pickle.dumps(artifact))
    fixture_columns=['match_id','league','season','date','home','away']
    forecasts=predict_fixtures(history,targets[fixture_columns],path)
    assert len(forecasts)==len(targets)
    assert all(p['status']=='RESEARCH' and 0<p['probability']<1 for p in forecasts)
    assert all(p['feature_reference']['cutoff'].startswith('strictly before') for p in forecasts)
    # Changing only held-out scores cannot alter these forecasts.
    changed=targets.copy();changed['hg']=99;changed['ag']=0
    assert forecasts==predict_fixtures(history,changed[fixture_columns],path)
    assert all(p['feature_reference']['dataset_hash']==artifact['dataset_hash'] for p in forecasts)


def test_cli_prepare_then_empty_real_fixture_path(tmp_path):
    import sys
    reports=tmp_path/'reports'
    command=[sys.executable,'-m','drawbot','--reports',str(reports),'--db',str(tmp_path/'private.sqlite')]
    p=subprocess.run(command+['prepare'],cwd=ROOT,capture_output=True,text=True)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)['matches']>=7000
    assert (reports/'coverage.json').exists()
    csv=tmp_path/'fixtures.csv';csv.write_text('league,season,kickoff,home,away\n', encoding='utf-8')
    # Empty input produces empty rankings without requiring a fitted artifact.
    out=tmp_path/'empty.json'
    p=subprocess.run(command+['predict',str(csv),'--output',str(out)],cwd=ROOT,capture_output=True,text=True)
    assert p.returncode==0,p.stderr
    result=json.loads(out.read_text(encoding='utf-8'))
    assert result['saved']==0 and result['withheld']==[]
    assert result['rankings']=={'most_likely_draws':[],'best_estimated_value':[]}


def test_real_dashboard_cli_readiness_and_restart(tmp_path):
    import sys,urllib.request,re
    # Two fresh processes demonstrate restartable startup; no preview link or fake fixtures.
    for _ in range(2):
        process=subprocess.Popen([sys.executable,'-u','-m','drawbot','--db',str(tmp_path/'history.sqlite'),'serve','--port','0'],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        try:
            line=process.stdout.readline()
            assert 'running locally' in line,line
            port=int(re.search(r'port (\d+)',line).group(1))
            with __import__('urllib.request',fromlist=['urlopen']).urlopen(f'http://127.0.0.1:{port}/api/research',timeout=5) as response:
                body=json.load(response)
            assert len(body['coverage'])==9
            with __import__('urllib.request',fromlist=['urlopen']).urlopen(f'http://127.0.0.1:{port}/api/predictions',timeout=5) as response:
                assert json.load(response)=={'most_likely_draws':[],'best_estimated_value':[]}
        finally:
            process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
