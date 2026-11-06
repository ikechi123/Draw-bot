"""Parser edge cases are synthetic; explicitly labelled real slices test the archive pipeline."""
import csv
import hashlib
import io
import json
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from drawbot import data
from drawbot.leagues import LEAGUES


def synthetic_match(**overrides):
    m={'round':'Matchday 1','date':'2024-08-16','team1':'Unit Home','team2':'Unit Away','score':{'ft':[1,1]}}
    return {**m,**overrides}


def archive(tmp_path,matches,name='English Championship 2024/25'):
    p=tmp_path/'archive.json';p.write_text(json.dumps({'name':name,'matches':matches}), encoding='utf-8')
    return p


def test_real_archives_integrity_coverage_and_aliases(tmp_path):
    frame=data.load_matches(report_dir=tmp_path)
    assert len(frame)>=7000
    assert frame.match_id.is_unique
    assert set(frame.league)=={'IT2','FR2','EN2'}
    assert frame.odds_draw.notna().sum()==1104
    assert 'Sheffield Weds' not in set(frame.home)
    assert 'Sheffield Wednesday FC' in set(frame.home)
    assert len(LEAGUES)==9
    coverage=json.loads((tmp_path/'coverage.json').read_text(encoding='utf-8'))
    assert sum(x['training_ready'] for x in coverage)==3
    assert sum(x['completed_matches'] for x in coverage)==len(frame)


def test_real_small_slice_regulation_results():
    """Actual 2024/25 Championship opening fixtures, never synthetic demonstration data."""
    rows,_=data.parse_openfootball(data.ROOT/'data/raw/openfootball/2024-25/en.2.json','EN2','2024-25')
    opening=[r for r in rows if r['date']==pd.Timestamp('2024-08-09',tz='UTC')]
    assert {(r['home'],r['away'],r['hg'],r['ag']) for r in opening}=={
        ('Blackburn Rovers FC','Derby County FC',4,2),('Preston North End FC','Sheffield United FC',0,2)}


@pytest.mark.parametrize('round_label',['Semifinals','Final','Round 1','Playoffs','Playout, Final',None])
def test_stage_exclusion(tmp_path,round_label):
    rows,exc=data.parse_openfootball(archive(tmp_path,[synthetic_match(round=round_label)]),'EN2','2024-25')
    assert not rows and 'stage' in exc[0]['reason'].lower()


@pytest.mark.parametrize('round_label',['Matchday 1','Regular, Matchday 1','1. Round'])
def test_regular_round_formats(tmp_path,round_label):
    rows,exc=data.parse_openfootball(archive(tmp_path,[synthetic_match(round=round_label)]),'EN2','2024-25')
    assert len(rows)==1 and not exc


@pytest.mark.parametrize('score',[[],{},None,{'ft':[]},{'ft':[1]},{'ft':[True,1]},{'ft':[-1,0]},{'ft':[1,1],'et':[2,1]}])
def test_no_completed_or_ambiguous_score(tmp_path,score):
    rows,exc=data.parse_openfootball(archive(tmp_path,[synthetic_match(score=score)]),'EN2','2024-25')
    assert not rows and len(exc)==1


def test_wrong_competition_and_season(tmp_path):
    p=archive(tmp_path,[synthetic_match()],name='French Ligue 2 2024/25')
    with pytest.raises(ValueError,match='competition'):data.parse_openfootball(p,'EN2','2024-25')
    p=archive(tmp_path,[synthetic_match()],name='English Championship 2023/24')
    with pytest.raises(ValueError,match='season'):data.parse_openfootball(p,'EN2','2024-25')


def test_explicit_pandemic_bounds_and_invalid_dates():
    assert data._season_date('2020-08-01','2019-20').year==2020
    with pytest.raises(ValueError):data._season_date('2021-08-01','2019-20')
    with pytest.raises(ValueError):data._season_date('2024-02-30','2023-24')
    with pytest.raises(ValueError):data._season_date('2024-08-01','2023-24')


def test_flagged_awarded_or_abandoned(tmp_path):
    for key in ['status','note','awarded','neutral']:
        rows,exc=data.parse_openfootball(archive(tmp_path,[synthetic_match(**{key:'review'})]),'EN2','2024-25')
        assert not rows and 'review' in exc[0]['reason']


def test_name_normalization_is_conservative():
    assert data.team_name('  FC\u00a0 One  ')=='FC One'
    assert data.canonical_team('EN2',' QPR ')=='Queens Park Rangers FC'
    assert data.canonical_team('FR2','Unknown FC')=='Unknown FC'
    with pytest.raises(ValueError):data.team_name(None)
    assert data.fixture_id('EN2','2024-08-01','Home','Away')==data.fixture_id('EN2','2024-08-01',' HOME ','AWAY')
    assert data.fixture_id('EN2','2024-08-01','Home','Away')!=data.fixture_id('FR2','2024-08-01','Home','Away')


def test_football_data_invalid_division_score_and_odds(tmp_path):
    header='Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,B365H,B365D,B365A\n'
    invalid=['I2,01/08/2024,H,A,1,1,D,2,3,4','E1,01/08/2024,H,A,1,1,H,2,3,4',
             'E1,01/08/2024,H,A,1,1,D,2,nan,4','E1,01/08/2024,H,A,1,1,D,2,1,4']
    p=tmp_path/'input.csv';p.write_text(header+'\n'.join(invalid), encoding='utf-8')
    rows,exc=data.parse_football_data(p,'EN2','2024-25')
    assert not rows and len(exc)==4


class Response:
    def __init__(self,content):self.content=content;self.headers={}
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self):return self.content


def test_incremental_cache_checksums_and_no_redownload(tmp_path):
    content=json.dumps({'name':'English Championship 2024/25','matches':[synthetic_match()]}).encode()
    with patch('urllib.request.urlopen',return_value=Response(content)) as call:
        first=data.download_archive('EN2','2024-25',tmp_path)
        assert first['status']=='downloaded' and call.call_count==1
    with patch('urllib.request.urlopen') as call:
        assert data.download_archive('EN2','2024-25',tmp_path)['status']=='cached'
        call.assert_not_called()
    path=Path(first['path']);path.write_bytes(b'corruption')
    with pytest.raises(ValueError,match='integrity'):data.download_archive('EN2','2024-25',tmp_path)


def test_failed_or_invalid_refresh_keeps_verified_bytes(tmp_path):
    content=json.dumps({'name':'English Championship 2024/25','matches':[synthetic_match()]}).encode()
    with patch('urllib.request.urlopen',return_value=Response(content)):
        saved=data.download_archive('EN2','2024-25',tmp_path)
    path=Path(saved['path']);metadata=path.with_suffix('.manifest.json').read_bytes()
    for bad in [b'not json',b'{"name":"Wrong competition","matches":[]}',b'{"name":"English Championship 2024/25","matches":[]}']:
        with patch('urllib.request.urlopen',return_value=Response(bad)):
            with pytest.raises(ValueError):data.download_archive('EN2','2024-25',tmp_path,refresh=True)
        assert path.read_bytes()==content
        assert path.with_suffix('.manifest.json').read_bytes()==metadata
    with patch('urllib.request.urlopen',side_effect=OSError('offline')):
        with pytest.raises(OSError):data.download_archive('EN2','2024-25',tmp_path,refresh=True)
    assert path.read_bytes()==content


def test_fixture_csv_validation_and_empty(tmp_path):
    p=tmp_path/'fixtures.csv';p.write_text('league,season,kickoff,home,away\n', encoding='utf-8')
    assert data.read_fixtures(p).empty
    p.write_text('league,season,kickoff,home,away\nEN2,2024-25,2024-08-01T15:00:00Z,Unit Home,Unit Away\n', encoding='utf-8')
    assert data.read_fixtures(p).iloc[0].date.tzinfo is not None
    p.write_text(p.read_text(encoding='utf-8').replace('15:00:00Z','15:00:00'), encoding='utf-8')
    with pytest.raises(ValueError,match='timezone'):data.read_fixtures(p)
    p.write_text('league,season,kickoff,home,away\nIR1,2024-25,2024-08-01T15:00:00Z,H,A\n', encoding='utf-8')
    with pytest.raises(ValueError,match='pending'):data.read_fixtures(p)


def test_duplicate_fixture_import_and_unknown_team(tmp_path):
    p=tmp_path/'fixtures.csv';line='EN2,2024-25,2024-08-01T15:00:00Z,H,A\n'
    p.write_text('league,season,kickoff,home,away\n'+line+line, encoding='utf-8')
    with pytest.raises(ValueError,match='Duplicate'):data.read_fixtures(p)
    known=pd.DataFrame([{'league':'EN2','home':'Known Home','away':'Known Away'}])
    p.write_text('league,season,kickoff,home,away\n'+line, encoding='utf-8')
    with pytest.raises(ValueError,match='Unknown'):data.read_fixtures(p,known)


@pytest.mark.parametrize('conflicting',[False,True])
def test_processed_duplicate_matches_deduplicate_or_reject(tmp_path,conflicting):
    raw=tmp_path/'raw'
    path=raw/'openfootball/2024-25/en.2.json'
    rows=[synthetic_match(),synthetic_match(score={'ft':[2,0]}) if conflicting else synthetic_match()]
    content=json.dumps({'name':'English Championship 2024/25','matches':rows}).encode()
    data.atomic_bytes(path,content)
    data.write_json(path.with_suffix('.manifest.json'),{'sha256':data.sha256(content)})
    if conflicting:
        with pytest.raises(ValueError,match='Conflicting duplicate'):data.load_matches(raw)
    else:
        frame=data.load_matches(raw,report_dir=tmp_path/'reports')
        assert len(frame)==1 and frame.match_id.is_unique
        assert json.loads((tmp_path/'reports/exclusions.json').read_text(encoding='utf-8'))[0]['reason']=='Duplicate fixture'
