"""Secondary archives: genuine source checks plus clearly synthetic parser edge cases."""
from pathlib import Path
import shutil

import pandas as pd
import pytest

from drawbot.secondary_data import (SECONDARY_ROOT,COUNTRIES,load_secondary_matches,
    secondary_coverage,parse_serie_c_text,parse_worldfootball_slice,acquire_secondary)


def test_real_secondary_archive_coverage_and_no_inferred_seasons():
    coverage={r['league']:r for r in secondary_coverage()}
    assert coverage['IT3A']['completed_matches']==329
    assert coverage['IR1']['completed_matches']==6019
    assert coverage['KE1']['completed_matches']==5922
    assert coverage['ZA1']['completed_matches']==6140
    assert coverage['AR2']['completed_matches']==coverage['AR4']['completed_matches']==0
    assert all(not r['forecast_ready'] for r in coverage.values())
    defaults=load_secondary_matches()
    assert set(defaults.league)=={'IT3A'} and set(defaults.season)=={'2024-25'}
    full=load_secondary_matches(include_unmapped=True)
    assert full.match_id.is_unique and len(full)==18410
    unknown=full.loc[full.league!='IT3A']
    assert unknown.season.isna().all()
    assert not unknown.training_eligible.any()
    assert set(unknown.season_metadata_status)=={'UNVERIFIED'}
    assert full.odds_draw.isna().all()


def test_real_group_a_opening_fixture_and_exclusions():
    rows,exc=parse_serie_c_text(SECONDARY_ROOT/'openfootball_italy/2024-25/3-seriec_a.txt')
    first=rows[0]
    assert (first['date'],first['home'],first['away'],first['hg'],first['ag'])==(
        pd.Timestamp('2024-08-23',tz='UTC'),'Feralpisalò','Novara Calcio',0,0)
    assert len(exc)==51
    assert all('score' in e['reason'] for e in exc)
    assert rows[-1]['date']<pd.Timestamp('2025-04-01',tz='UTC')


def test_real_country_slices_are_regulation_only_and_season_withheld():
    for league,country in COUNTRIES.items():
        rows,exc=parse_worldfootball_slice(SECONDARY_ROOT/'schochastics'/(country+'.csv'),league)
        assert rows and all(r['season'] is None for r in rows)
        assert all(r['hg']>=0 and r['ag']>=0 for r in rows)
        assert all(r['date_precision']=='date' and not r['timezone_known'] for r in rows)
        assert all(r['source_home_ident'] and r['source_away_ident'] for r in rows)
        assert exc  # Source F flag alone does not establish a completed scored fixture.


def text_file(tmp_path,body,filename='3-seriec_a.txt'):
    p=tmp_path/filename;p.write_text('= Italian Serie C (North & Central West) 2024/25\n'+body, encoding='utf-8')
    return p


def test_synthetic_football_text_unscored_and_same_date_team_identity(tmp_path):
    p=text_file(tmp_path,'▪ Matchday1\nFri Aug23 2024\n  Unit Home v Unit Away 1-1\n')
    # A malformed compact round/date never receives guessed metadata.
    rows,exc=parse_serie_c_text(p)
    assert not rows and len(exc)==1
    p=text_file(tmp_path,'▪ Matchday 1\nFri Aug 23 2024\n  20:45 Unit Home v Unit Away 1-1\n  Other Home v Other Away\n')
    rows,exc=parse_serie_c_text(p)
    assert len(rows)==1 and len(exc)==1
    assert rows[0]['hg']==rows[0]['ag']==1


@pytest.mark.parametrize('body',[
    '▪ Final\nFri Aug 23 2024\n  H v A 1-1',
    '▪ Matchday 1\nSat Aug 23 2024\n  H v A 1-1',
    '▪ Matchday 1\nFri Aug 23 2024\n  H v A 1-1 awarded',
    '▪ Matchday 1\nFri Aug 23 2024\n  H v A 1-1 aet',
    '▪ Matchday 1\nFri Aug 23 2024\n  H v H 1-1',
    '▪ Matchday 1\nFri Aug 23 2024\n  H v A 31-1',
])
def test_synthetic_football_text_rejects_ambiguous_cases(tmp_path,body):
    rows,exc=parse_serie_c_text(text_file(tmp_path,body))
    assert not rows and len(exc)==1


def test_no_wrong_group_or_unknown_source_season(tmp_path):
    path=text_file(tmp_path,'',filename='3-seriec_b.txt')
    with pytest.raises(ValueError,match='identity'):parse_serie_c_text(path)
    path=text_file(tmp_path,'')
    with pytest.raises(ValueError,match='metadata'):parse_serie_c_text(path,season='2025-26')


def country_file(tmp_path,tail):
    p=tmp_path/'country.csv'
    p.write_text('home,away,date,gh,ga,full_time,competition,home_ident,away_ident,level\n'+tail, encoding='utf-8')
    return p


def test_synthetic_sources_use_utf8_under_cp1252_default(tmp_path,monkeypatch):
    original_open=Path.open

    def cp1252_open(path,mode='r',buffering=-1,encoding=None,errors=None,newline=None):
        # Emulate the Windows locale for callers that leave encoding implicit.
        if 'b' not in mode and encoding in (None,'locale'):
            encoding='cp1252'
        return original_open(path,mode,buffering,encoding,errors,newline)

    monkeypatch.setattr(Path,'open',cp1252_open)
    football=text_file(tmp_path,'▪ Matchday 1\nFri Aug 23 2024\n  Unit Łódź v Unit 東京 1-1\n')
    assert '▪'.encode('utf-8') in football.read_bytes()
    rows,exc=parse_serie_c_text(football)
    assert not exc and (rows[0]['home'],rows[0]['away'])==('Unit Łódź','Unit 東京')

    country=country_file(tmp_path,'Unit Łódź,Unit 東京,2022-01-01,1,1,F,iran,HID,AID,national\n')
    assert '東京'.encode('utf-8') in country.read_bytes()
    rows,exc=parse_worldfootball_slice(country,'IR1')
    assert not exc and (rows[0]['home'],rows[0]['away'])==('Unit Łódź','Unit 東京')


@pytest.mark.parametrize('tail',[
    'H,A,2022-01-01,,,F,iran,HID,AID,national',
    'H,A,2022-01-01,1,1,E,iran,HID,AID,national',
    'H,A,2022-01-01,1,1,P,iran,HID,AID,national',
    'H,A,2022-01-01,1,1,F,kenya,HID,AID,national',
    'H,A,2022-01-01,1,1,F,iran,HID,AID,international',
    'H,A,2022-02-30,1,1,F,iran,HID,AID,national',
    'H,A,2022-01-01,1.5,1,F,iran,HID,AID,national',
    'H,A,2022-01-01,1,1,F,iran,,AID,national',
])
def test_country_unknown_flags_do_not_create_completed_matches(tmp_path,tail):
    rows,exc=parse_worldfootball_slice(country_file(tmp_path,tail),'IR1')
    assert not rows and len(exc)==1


def test_country_deduplication_and_conflicting_results(tmp_path):
    line='H,A,2022-01-01,1,1,F,iran,HID,AID,national\n'
    rows,exc=parse_worldfootball_slice(country_file(tmp_path,line+line),'IR1')
    assert len(rows)==1 and len(exc)==1
    assert rows[0]['season'] is None and not rows[0]['training_eligible']
    with pytest.raises(ValueError,match='Conflicting duplicate'):
        parse_worldfootball_slice(country_file(tmp_path,line+line.replace(',1,1,F',',2,1,F')),'IR1')


def test_cached_acquisition_is_network_free(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request,'urlopen',lambda *a,**k:(_ for _ in ()).throw(AssertionError('Should use included verified archive')))
    result=acquire_secondary()
    assert len(result['outcomes'])==4
    assert len(result['coverage'])==6


def test_manifest_integrity_failure_blocks_loading(tmp_path):
    target=tmp_path/'archive'
    shutil.copytree(SECONDARY_ROOT/'openfootball_italy',target/'openfootball_italy')
    path=target/'openfootball_italy/2024-25/3-seriec_a.txt'
    path.write_bytes(path.read_bytes()+b'corruption')
    with pytest.raises(ValueError,match='integrity'):load_secondary_matches(target)
