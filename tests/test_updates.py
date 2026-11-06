"""Synthetic isolated cache/update unit tests; no invented historical demonstrations."""
import json
from pathlib import Path
import urllib.error
from unittest.mock import patch

import pytest

from drawbot import data


def content(score=(1,1)):
    return json.dumps({'name':'English Championship 2024/25','matches':[
        {'round':'Matchday 1','date':'2024-08-16','team1':'Unit Home','team2':'Unit Away','score':{'ft':list(score)}}
    ]}).encode()


def cache(tmp_path,supplemental=False):
    raw=tmp_path/'raw'
    path=raw/'openfootball/2024-25/en.2.json'
    data.atomic_bytes(path,content())
    data.write_json(path.with_suffix('.manifest.json'),{'sha256':data.sha256(content()),'etag':'"unit-etag"',
        'downloaded_at':'2024-08-17T00:00:00Z'})
    if supplemental:
        csv=raw/'sportbot/2024-25/E1.csv'
        data.atomic_bytes(csv,b'Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,B365H,B365D,B365A\nE1,16/08/2024,Unit Home,Unit Away,1,1,D,2,3,4\n')
        data.write_json(csv.with_suffix('.manifest.json'),{'sha256':data.sha256(csv.read_bytes())})
    return raw,path


def snapshot(raw):
    return {str(p.relative_to(raw)):p.read_bytes() for p in raw.rglob('*') if p.is_file()}


class Response:
    def __init__(self,body): self.body=body;self.headers={'ETag':'"new-unit-etag"'}
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self):return self.body


def network(body):
    def get(request,timeout):
        if request.full_url.endswith('/en.2.json'): return Response(body)
        raise urllib.error.HTTPError(request.full_url,404,'not found',{},None)
    return get


def test_valid_refresh_promotes_bytes_and_preserves_prior_version(tmp_path):
    raw,path=cache(tmp_path)
    old=snapshot(raw)
    updated=content((2,1))
    with patch('urllib.request.urlopen',side_effect=network(updated)):
        result=data.acquire(raw,['2024-25'],refresh=True)
    assert path.read_bytes()==updated
    versions=list(path.parent.glob('en.2.*.archive.json'))
    assert len(versions)==1 and versions[0].read_bytes()==content()
    assert json.loads(versions[0].with_suffix('.manifest.json').read_text(encoding='utf-8'))['sha256']==data.sha256(content())
    frame=data.load_matches(raw)
    assert len(frame)==1 and frame.hg.iloc[0]==2 and frame.ag.iloc[0]==1
    assert next(x for x in result if x['league']=='EN2')['status']=='downloaded'
    assert not any('drawbot-refresh-' in str(x) for x in result)


def test_cross_source_invalid_refresh_rejects_whole_candidate(tmp_path):
    raw,path=cache(tmp_path,supplemental=True)
    assert len(data.load_matches(raw))==1
    before=snapshot(raw)
    with patch('urllib.request.urlopen',side_effect=network(content((2,0)))):
        result=data.acquire(raw,['2024-25'],refresh=True)
    assert snapshot(raw)==before
    assert len(data.load_matches(raw))==1
    errors=[x['error'] for x in result if x['status']=='error']
    assert any('Cross-source' in e and 'unchanged' in e for e in errors)
    assert next(x for x in result if x['league']=='EN2')['status']=='rejected'
    assert not any('drawbot-refresh-' in str(x) for x in result)
    recorded=json.loads((tmp_path/'acquisition.json').read_text(encoding='utf-8'))
    assert recorded['outcomes']==result


def test_offline_batch_retains_all_verified_files(tmp_path):
    raw,path=cache(tmp_path)
    before=snapshot(raw)
    with patch('urllib.request.urlopen',side_effect=OSError('offline')):
        result=data.acquire(raw,['2024-25'],refresh=True)
    assert snapshot(raw)==before
    assert all(x['status']=='error' for x in result)
    assert len(data.load_matches(raw))==1


def test_304_reuses_validated_cache_without_reparse_or_metadata_changes(tmp_path):
    raw,path=cache(tmp_path)
    before=snapshot(raw)
    def get(request,timeout):
        assert request.get_header('If-none-match')=='"unit-etag"'
        raise urllib.error.HTTPError(request.full_url,304,'not modified',{},None)
    with patch('urllib.request.urlopen',side_effect=get),patch('drawbot.data.parse_openfootball') as parse:
        result=data.download_archive('EN2','2024-25',raw,refresh=True)
        parse.assert_not_called()
    assert result['status']=='unchanged'
    assert snapshot(raw)==before


def test_identical_200_bytes_do_not_reprocess_or_change_retrieval_time(tmp_path):
    raw,path=cache(tmp_path)
    before=snapshot(raw)
    with patch('urllib.request.urlopen',return_value=Response(content())),patch('drawbot.data.parse_openfootball') as parse:
        result=data.download_archive('EN2','2024-25',raw,refresh=True)
        parse.assert_not_called()
    assert result['status']=='unchanged'
    assert snapshot(raw)==before


def test_refresh_cannot_use_conditional_request_for_corrupt_cache(tmp_path):
    raw,path=cache(tmp_path)
    path.write_bytes(b'corrupt')
    with patch('urllib.request.urlopen') as get:
        with pytest.raises(ValueError,match='integrity'):data.download_archive('EN2','2024-25',raw,refresh=True)
        get.assert_not_called()


def test_promotion_failure_rolls_back_changed_and_new_files(tmp_path):
    raw,path=cache(tmp_path)
    before=snapshot(raw)
    write=data.atomic_bytes
    injected=False
    def failing(target,value):
        nonlocal injected
        if Path(target)==path and not injected:
            injected=True
            raise OSError('synthetic one-time promotion failure')
        return write(target,value)
    with patch('urllib.request.urlopen',side_effect=network(content((2,1)))),patch('drawbot.data.atomic_bytes',side_effect=failing):
        result=data.acquire(raw,['2024-25'],refresh=True)
    assert injected and snapshot(raw)==before
    assert any('promotion failure' in x.get('error','') for x in result)
    assert len(data.load_matches(raw))==1
