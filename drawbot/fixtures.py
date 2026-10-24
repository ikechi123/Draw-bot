"""Free fixture snapshots with conservative timing, immutable bytes and safe fallback.

The provider documents clock times but not their kickoff timezone. Without an
explicit user-confirmed source timezone, scheduled fixtures remain PASS and are
never converted into invented UTC kickoff timestamps or fresh bookmaker quotes.
"""
from __future__ import annotations
import csv
from datetime import datetime,timezone,timedelta
import io
import json
from pathlib import Path
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

import pandas as pd
from .data import ROOT,atomic_bytes,write_json,sha256,canonical_team,fixture_id
from .leagues import LEAGUES,SEASONS
from .primary_data import canonical_primary_team

SOURCE_URL='https://www.football-data.co.uk/fixtures.csv'
CACHE_PATH=ROOT/'.drawbot/fixtures.json'
RAW_ROOT=ROOT/'data/raw/phase2/fixtures'
DIVISIONS={LEAGUES[k]['division']:k for k in ('IT2','FR2','EN2')}


def _now(value=None):
    result=value or datetime.now(timezone.utc)
    if isinstance(result,str):result=datetime.fromisoformat(result.replace('Z','+00:00'))
    if result.tzinfo is None or result.utcoffset() is None:raise ValueError('Reference timestamp must be timezone-aware')
    return result.astimezone(timezone.utc)


def _season(league,date):
    # This feed is restricted to three European leagues with explicit season
    # windows. It is not a calendar-year classifier for the other competitions.
    candidates=[key for key,bounds in SEASONS.items() if bounds['start']<=date<bounds['end']]
    if len(candidates)!=1:raise ValueError(f'Unambiguous {league} season metadata unavailable for fixture')
    return candidates[0]


def _kickoff(date,clock,source_timezone):
    local=datetime.fromisoformat(date+'T'+clock)
    zone=ZoneInfo(source_timezone)
    a=local.replace(tzinfo=zone,fold=0);b=local.replace(tzinfo=zone,fold=1)
    if a.utcoffset()!=b.utcoffset():raise ValueError('Ambiguous/nonexistent local kickoff; verify manually')
    utc=a.astimezone(timezone.utc)
    if utc.astimezone(zone).replace(tzinfo=None)!=local:raise ValueError('Nonexistent local kickoff')
    return utc


def parse_fixtures(content:bytes,source_timezone=None,now=None):
    reference=_now(now)
    text=content.decode('utf-8-sig')
    reader=csv.DictReader(io.StringIO(text))
    if not {'Div','Date','Time','HomeTeam','AwayTeam'}.issubset(reader.fieldnames or []):
        raise ValueError('Fixture CSV schema invalid; cached schedule retained')
    rows=[];exclusions=[];seen=set();target_count=0
    for number,row in enumerate(reader,2):
        if row.get('Div') not in DIVISIONS:continue
        target_count+=1
        try:
            league=DIVISIONS[row['Div']]
            date=datetime.strptime(row['Date'],'%d/%m/%Y').date().isoformat()
            if date<reference.date().isoformat():continue
            if any(row.get(key) not in (None,'') for key in ('FTHG','FTAG','FTR')):
                raise ValueError('Completed/result-bearing row is not an upcoming fixture')
            clock=datetime.strptime(row['Time'],'%H:%M').strftime('%H:%M')
            home,away=canonical_primary_team(league,row['HomeTeam']),canonical_primary_team(league,row['AwayTeam'])
            if home.casefold()==away.casefold():raise ValueError('Fixture has identical teams')
            key=fixture_id(league,date,home,away)
            if key in seen:raise ValueError('Duplicate fixture')
            seen.add(key)
            kickoff=_kickoff(date,clock,source_timezone) if source_timezone else None
            if kickoff is not None and kickoff<=reference:continue
            rows.append({'fixture_id':key,'match_id':key,'league':league,'season':_season(league,date),
                'date':date,'home':home,'away':away,'source_time':clock,
                'kickoff':kickoff.isoformat() if kickoff else None,'source_timezone':source_timezone,
                'kickoff_timezone_verified':False,
                'timezone_basis':'explicit user configuration' if source_timezone else 'source timezone undocumented',
                'status':'PASS','reason':'Ready for probability estimation using user-confirmed source timezone' if kickoff else 'Kickoff timezone unverified; probability withheld',
                'odds_draw':None,'bookmaker':None,'odds_timestamp':None,
                'warnings':['Downloaded bookmaker prices have no exact collection timestamps and are not imported as current quotes.']})
        except (ValueError,TypeError,KeyError) as exc:
            exclusions.append({'row':number,'league':DIVISIONS[row['Div']],'reason':str(exc)})
    if target_count and not rows and exclusions:raise ValueError('All eligible source fixtures failed validation; cache retained')
    return sorted(rows,key=lambda r:(r['date'],r['source_time'],r['league'],r['home'])),exclusions


def _cache_source(cache):
    path=Path(cache['raw_path'])
    if not path.is_absolute():path=ROOT/path
    if not path.exists() or sha256(path.read_bytes())!=cache.get('source_sha256'):
        raise ValueError('Fixture source cache integrity failure')
    return path


def load_fixture_cache(path=None,now=None):
    reference=_now(now);path=Path(path or CACHE_PATH)
    if not path.exists():return {'status':'unavailable','stale':True,'fixtures':[],'errors':[],'source_url':SOURCE_URL}
    try:
        body=json.loads(path.read_text(encoding='utf-8'))
        _cache_source(body)
        downloaded=_now(body['downloaded_at'])
        body['stale']=(reference-downloaded).total_seconds()>86400 or reference<downloaded
        body['status']='stale' if body['stale'] else 'cached'
        body['fixtures']=[r for r in body['fixtures'] if (r['kickoff'] is not None and _now(r['kickoff'])>reference)
                          or (r['kickoff'] is None and r['date']>=reference.date().isoformat())]
        if body['stale']:
            for row in body['fixtures']:
                row['status']='PASS';row['reason']='Cached schedule is older than 24 hours; refresh before forecasting'
        error_path=path.with_name(path.stem+'.last_error.json')
        if error_path.exists():
            error=json.loads(error_path.read_text(encoding='utf-8'))
            if _now(error['attempted_at'])>=downloaded:
                body['refresh_failed']=True
                body.setdefault('errors',[]).append(error['error'])
                for row in body['fixtures']:
                    row['status']='PASS'
                    if not body['stale']:row['reason']='Last refresh failed; cached schedule retained, forecast withheld'
        return body
    except (OSError,ValueError,TypeError,KeyError) as exc:
        return {'status':'error','stale':True,'fixtures':[],'errors':[str(exc)],'source_url':SOURCE_URL}


def refresh_fixtures(cache_path=None,raw_root=None,source_timezone=None,now=None):
    reference=_now(now);cache_path=Path(cache_path or CACHE_PATH);raw_root=Path(raw_root or RAW_ROOT)
    previous=load_fixture_cache(cache_path,reference)
    if source_timezone:ZoneInfo(source_timezone)  # reject bad configuration before any network operation
    headers={'User-Agent':'DrawBot/0.2 personal research; conditional fixture cache'}
    if previous.get('etag'):headers['If-None-Match']=previous['etag']
    try:
        try:
            with urllib.request.urlopen(urllib.request.Request(SOURCE_URL,headers=headers),timeout=25) as response:
                content=response.read();etag=response.headers.get('ETag')
        except urllib.error.HTTPError as exc:
            if exc.code==304 and previous.get('source_sha256'):
                content=_cache_source(previous).read_bytes();etag=previous.get('etag')
            else:raise
        fixtures,exclusions=parse_fixtures(content,source_timezone,reference)
        digest=sha256(content);raw=raw_root/(digest+'.csv')
        if not raw.exists():atomic_bytes(raw,content)
        elif sha256(raw.read_bytes())!=digest:raise ValueError('Immutable raw fixture file was changed')
        try:raw_path=str(raw.relative_to(ROOT))
        except ValueError:raw_path=str(raw)
        manifest=raw.with_suffix('.manifest.json')
        if not manifest.exists():write_json(manifest,{'source_url':SOURCE_URL,'downloaded_at':reference.isoformat(),
            'sha256':digest,'bytes':len(content),'data_version':digest,
            'competitions':['IT2','FR2','EN2'],'scope':'Original shared provider CSV; normalized view includes target competitions only',
            'odds_timestamp':None,'source_timezone_documented':False})
        body={'status':'updated','stale':False,'downloaded_at':reference.isoformat(),'source_url':SOURCE_URL,
            'source_sha256':digest,'raw_path':raw_path,'etag':etag,'source_timezone':source_timezone,
            'fixtures':fixtures,'exclusions':exclusions,'errors':[],
            'note':'Clock timezone requires explicit confirmation. Download time is not an odds-collection timestamp.'}
        write_json(cache_path,body)
        return body
    except (OSError,ValueError,TypeError,KeyError,urllib.error.URLError) as exc:
        # The last verified cache and original bytes remain untouched on failure.
        error={'attempted_at':reference.isoformat(),'error':str(exc),'cached_data_preserved':True}
        write_json(cache_path.with_name(cache_path.stem+'.last_error.json'),error)
        previous.setdefault('errors',[]).append(str(exc));previous['refresh_failed']=True
        return previous


def fixture_frame(cache):
    """Return only fresh fixtures with explicit, user-confirmed timezone input."""
    if cache.get('stale') or cache.get('refresh_failed'):return pd.DataFrame()
    records=[]
    for row in cache.get('fixtures',[]):
        if row.get('kickoff') is None:continue
        records.append({**row,'date':pd.Timestamp(row['date'],tz='UTC')})
    return pd.DataFrame(records)
