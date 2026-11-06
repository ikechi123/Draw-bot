"""Primary-source edge cases use synthetic isolated unit inputs only."""
from datetime import datetime,timezone
import json
from pathlib import Path
from unittest.mock import patch
import urllib.error

import pandas as pd
import pytest
from drawbot import primary_data as p
from drawbot.data import sha256

HEADER='Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,B365H,B365D,B365A,B365CH,B365CD,B365CA\n'
ROW='E1,16/08/2024,15:00,Unit Home,Unit Away,1,1,D,2,3,4,2.1,3.1,4.1\n'
CONTENT=(HEADER+ROW).encode()
NOW=datetime(2024,8,17,tzinfo=timezone.utc)


def parse(content=CONTENT,**kwargs):
    return p.parse_primary_csv(content,'EN2','2024-25',now=NOW,**kwargs)


def test_regulation_result_and_closing_price_fields():
    frame,excluded=parse()
    assert len(frame)==1 and not excluded
    row=frame.iloc[0]
    assert row.hg==row.ag==1 and row.odds_draw==3.1
    assert row.odds_kind=='closing_snapshot_timestamp_unknown'
    assert row.odds_timestamp is None and not row.timezone_known
    assert row.date==pd.Timestamp('2024-08-16',tz='UTC')


def test_invalid_prices_do_not_destroy_real_result():
    bad=CONTENT.replace(b',2,3,4,2.1,3.1,4.1',b',1,nan,inf,0,,')
    frame,excluded=parse(bad)
    assert len(frame)==1 and not excluded
    assert frame.odds_draw.isna().all() and frame.odds_kind.iloc[0]=='unavailable'


def test_legacy_cp1252_bytes_are_parsed_without_rewriting():
    content=CONTENT.replace(b'Unit Home',b'Unit\xa0Home')
    before=sha256(content)
    frame,excluded=parse(content)
    assert frame.home.iloc[0]=='Unit Home' and not excluded
    assert sha256(content)==before and not p._is_utf8(content)


@pytest.mark.parametrize('date',['01/08/2023','16/13/2024','08-16-2024','2024-08-16'])
def test_invalid_or_out_of_season_dates_excluded(date):
    frame,excluded=parse(CONTENT.replace(b'16/08/2024',date.encode()))
    assert frame.empty and len(excluded)==1


def test_future_results_are_not_accepted_before_observed_date():
    frame,excluded=p.parse_primary_csv(CONTENT,'EN2','2024-25',now=datetime(2024,8,15,tzinfo=timezone.utc))
    assert frame.empty and 'Future-dated' in excluded[0]['reason']


@pytest.mark.parametrize('replacement',[b',,1,D,',b',-1,1,D,',b',1,1,H,',b',1,1,P,'])
def test_missing_invalid_or_inconsistent_completion_excluded(replacement):
    frame,excluded=parse(CONTENT.replace(b',1,1,D,',replacement))
    assert frame.empty and len(excluded)==1


def test_wrong_competition_schema_and_unsupported_league_rejected():
    with pytest.raises(ValueError,match='division'):parse(CONTENT.replace(b'E1,',b'I2,'))
    with pytest.raises(ValueError,match='fields'):parse(b'Div,Date\nE1,16/08/2024\n')
    with pytest.raises(ValueError,match='Unsupported'):p.parse_primary_csv(CONTENT,'IR1','2024-25')


def test_duplicate_and_conflicting_fixtures_rejected():
    for extra in [ROW,ROW.replace(',1,1,D,',',2,1,H,')]:
        with pytest.raises(ValueError,match='uplicate'):parse((HEADER+ROW+extra).encode())


def test_naive_current_time_rejected():
    with pytest.raises(ValueError,match='timezone-aware'):p.parse_primary_csv(CONTENT,'EN2','2024-25',now=datetime(2024,8,17))


class Response:
    headers={'ETag':'"unit-etag"'}
    def __init__(self,content=CONTENT):self.content=content
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self):return self.content


def download(request,timeout):
    if request.full_url.endswith('/E1.csv'):return Response()
    raise urllib.error.HTTPError(request.full_url,404,'Synthetic unit notfound',{},None)


def test_initial_acquisition_then_cached_reads_and_integrity(tmp_path):
    root=tmp_path/'raw'
    with patch('urllib.request.urlopen',side_effect=download):out=p.acquire_primary(root,['2024-25'])
    assert next(x for x in out if x['league']=='EN2')['status']=='downloaded'
    frame=p.load_primary(root)
    assert len(frame)==1 and frame.hg.iloc[0]==1
    with patch('urllib.request.urlopen',side_effect=download) as fetch:
        out=p.acquire_primary(root,['2024-25'])
        assert all(not x.args[0].full_url.endswith('/E1.csv') for x in fetch.call_args_list)
    index=json.loads((root/'index.json').read_text(encoding='utf-8'));entry=index['entries']['EN2/2024-25']
    (root/entry['file']).write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='integrity'):p.load_primary(root)


def test_failed_refresh_preserves_previous_version_and_active_entry(tmp_path):
    with patch('urllib.request.urlopen',side_effect=download):p.acquire_primary(tmp_path,['2024-25'])
    old=json.loads((tmp_path/'index.json').read_text(encoding='utf-8'))['entries']
    files={str(f):f.read_bytes() for f in tmp_path.rglob('*') if f.suffix in ('.csv',) or f.name.endswith('.manifest.json')}
    with patch('urllib.request.urlopen',side_effect=OSError('Synthetic offline')):out=p.acquire_primary(tmp_path,['2024-25'],refresh=True)
    assert all(x['status']=='error' for x in out)
    assert json.loads((tmp_path/'index.json').read_text(encoding='utf-8'))['entries']==old
    assert all(Path(path).read_bytes()==content for path,content in files.items())
    assert len(p.load_primary(tmp_path))==1


def test_invalid_refresh_keeps_usable_cache(tmp_path):
    with patch('urllib.request.urlopen',side_effect=download):p.acquire_primary(tmp_path,['2024-25'])
    before=json.loads((tmp_path/'index.json').read_text(encoding='utf-8'))['entries']
    def invalid(request,timeout):
        if request.full_url.endswith('/E1.csv'):return Response(b'not a historical CSV')
        raise OSError('Synthetic missing')
    with patch('urllib.request.urlopen',side_effect=invalid):out=p.acquire_primary(tmp_path,['2024-25'],True)
    assert all(x['status']=='error' for x in out)
    assert json.loads((tmp_path/'index.json').read_text(encoding='utf-8'))['entries']==before
    assert len(p.load_primary(tmp_path))==1


def test_conditional_not_modified_does_not_create_version(tmp_path):
    with patch('urllib.request.urlopen',side_effect=download):p.acquire_primary(tmp_path,['2024-25'])
    before=list(tmp_path.rglob('*.csv'))
    def unchanged(request,timeout):
        if request.full_url.endswith('/E1.csv'):
            assert request.get_header('If-none-match')=='"unit-etag"'
            raise urllib.error.HTTPError(request.full_url,304,'Not modified',{},None)
        raise OSError('Synthetic missing')
    with patch('urllib.request.urlopen',side_effect=unchanged):out=p.acquire_primary(tmp_path,['2024-25'],True)
    assert next(x for x in out if x['league']=='EN2')['status']=='unchanged'
    assert list(tmp_path.rglob('*.csv'))==before


def test_real_primary_snapshot_and_reviewed_alias_evidence():
    frame=p.load_primary()
    assert len(frame)>10000 and frame.match_id.is_unique
    assert set(frame.league)=={'IT2','FR2','EN2'}
    assert frame.groupby('league').date.max().min()>=pd.Timestamp('2026-10-18',tz='UTC')
    evidence=json.loads((p.ROOT/'data/team_aliases_phase2_evidence.json').read_text(encoding='utf-8'))
    assert evidence['minimum_confirmations']==3
    assert all(item['complete_exact_fixture_confirmations']>=3 for item in evidence['aliases'])
    assert all(item['same_date_role_score_observations']>=3 for row in evidence['aliases'] for item in row['observations'])


def test_known_source_awards_are_excluded_without_changing_raw_data():
    blocked=p.known_awarded_exclusions()
    assert len(blocked)==5 and all(r['source_status']=='awarded' for r in blocked)
    frame=p.load_primary()
    assert not set(frame.match_id)&{r['match_id'] for r in blocked}
    exclusions=p.primary_exclusions()
    assert sum(r['reason'].startswith('Known awarded') for r in exclusions)==5
