"""Synthetic CSVs are isolated fixture-cache/timing unit tests only."""
from datetime import datetime,timezone
import json
from unittest.mock import patch
import urllib.error
import pytest
from drawbot.fixtures import parse_fixtures,refresh_fixtures,load_fixture_cache,fixture_frame

NOW=datetime(2026,10,24,14,tzinfo=timezone.utc)
HEADER='Div,Date,Time,HomeTeam,AwayTeam,B365D\n'
BODY=(HEADER+'E1,25/10/2026,15:00,Unit Home,Unit Away,3.5\n'+'I2,26/10/2026,20:00,Unit A,Unit B,3.2\n'+'E0,25/10/2026,15:00,Outside,Scope,4\n').encode()

class Response:
    headers={'ETag':'"unit-fixtures"'}
    def __init__(self,body=BODY):self.body=body
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def read(self):return self.body


def test_scope_timezone_unknown_and_no_invented_price_timestamps():
    rows,exclusions=parse_fixtures(BODY,now=NOW)
    assert len(rows)==2 and not exclusions
    assert all(r['kickoff'] is None and r['status']=='PASS' for r in rows)
    assert all(r['odds_draw'] is None and r['odds_timestamp'] is None for r in rows)
    assert {r['league'] for r in rows}=={'EN2','IT2'}
    assert fixture_frame({'fixtures':rows,'stale':False}).empty


def test_explicit_timezone_and_british_dst_boundary():
    before=(HEADER+'E1,24/10/2026,20:00,H,A,3\n').encode()
    rows,_=parse_fixtures(before,source_timezone='Europe/London',now=NOW)
    assert rows[0]['kickoff']=='2026-10-24T19:00:00+00:00'
    rows,_=parse_fixtures(BODY,source_timezone='Europe/London',now=NOW)
    assert rows[0]['kickoff']=='2026-10-25T15:00:00+00:00'
    assert not rows[0]['kickoff_timezone_verified']
    assert rows[0]['timezone_basis']=='explicit user configuration'


def test_past_and_completed_rows_not_upcoming():
    body=(HEADER+'E1,23/10/2026,20:00,H,A,3\nE1,24/10/2026,12:00,H,B,3\n').encode()
    rows,_=parse_fixtures(body,'UTC',NOW)
    assert not rows
    scored=b'Div,Date,Time,HomeTeam,AwayTeam,FTHG\nE1,25/10/2026,15:00,H,A,1\n'
    with pytest.raises(ValueError,match='failed validation'):parse_fixtures(scored,now=NOW)


def test_ambiguous_local_kickoff_rejected():
    body=(HEADER+'E1,25/10/2026,01:30,H,A,3\n').encode()
    with pytest.raises(ValueError,match='failed validation'):parse_fixtures(body,'Europe/London',NOW)


def test_failed_refresh_keeps_bytes_and_cache_then_staleness(tmp_path):
    cache=tmp_path/'fixtures.json';raw=tmp_path/'raw'
    with patch('urllib.request.urlopen',return_value=Response()):
        saved=refresh_fixtures(cache,raw,now=NOW)
    original=cache.read_bytes()
    assert saved['status']=='updated'
    with patch('urllib.request.urlopen',side_effect=OSError('offline')):
        failed=refresh_fixtures(cache,raw,now=NOW)
    assert cache.read_bytes()==original and failed['refresh_failed']
    assert json.loads((tmp_path/'fixtures.last_error.json').read_text(encoding='utf-8'))['cached_data_preserved']
    cached=load_fixture_cache(cache,'2026-10-25T15:00:01Z')
    assert cached['stale'] and all(r['status']=='PASS' for r in cached['fixtures'])


def test_malformed_response_never_overwrites_cache(tmp_path):
    path=tmp_path/'fixtures.json'
    with patch('urllib.request.urlopen',return_value=Response()):refresh_fixtures(path,tmp_path/'raw',now=NOW)
    saved=path.read_bytes()
    with patch('urllib.request.urlopen',return_value=Response(b'not,a,fixture\n')):
        response=refresh_fixtures(path,tmp_path/'raw',now=NOW)
    assert response['refresh_failed'] and path.read_bytes()==saved


def test_conditional_304_reuses_same_raw_snapshot(tmp_path):
    path=tmp_path/'fixtures.json';raw=tmp_path/'raw'
    with patch('urllib.request.urlopen',return_value=Response()):refresh_fixtures(path,raw,now=NOW)
    def get(request,timeout):
        assert request.get_header('If-none-match')=='"unit-fixtures"'
        raise urllib.error.HTTPError(request.full_url,304,'unchanged',{},None)
    with patch('urllib.request.urlopen',side_effect=get):result=refresh_fixtures(path,raw,now=NOW)
    assert not result.get('refresh_failed') and len(list(raw.glob('*.csv')))==1


def test_missing_and_tampered_cache(tmp_path):
    path=tmp_path/'fixtures.json';raw=tmp_path/'raw'
    assert load_fixture_cache(path,NOW)['status']=='unavailable'
    with patch('urllib.request.urlopen',return_value=Response()):result=refresh_fixtures(path,raw,now=NOW)
    next(raw.glob('*.csv')).write_bytes(b'corruption')
    assert load_fixture_cache(path,NOW)['status']=='error'


def test_failed_refresh_warning_survives_next_cache_read(tmp_path):
    path=tmp_path/'fixtures.json';raw=tmp_path/'raw'
    with patch('urllib.request.urlopen',return_value=Response()):
        refresh_fixtures(path,raw,source_timezone='Europe/London',now=NOW)
    original=path.read_bytes()
    with patch('urllib.request.urlopen',side_effect=OSError('unit-refresh-offline')):
        refresh_fixtures(path,raw,source_timezone='Europe/London',now='2026-10-24T14:05:00Z')
    result=load_fixture_cache(path,'2026-10-24T14:06:00Z')
    assert path.read_bytes()==original and result['refresh_failed']
    assert any('offline' in message for message in result['errors'])
    assert fixture_frame(result).empty
    with patch('urllib.request.urlopen',return_value=Response()):
        refresh_fixtures(path,raw,source_timezone='Europe/London',now='2026-10-24T14:10:00Z')
    result=load_fixture_cache(path,'2026-10-24T14:11:00Z')
    assert not result.get('refresh_failed',False) and not fixture_frame(result).empty
