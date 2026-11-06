"""Verified, cached acquisition, conservative regular-season parsing and audit logs."""
from __future__ import annotations
import concurrent.futures
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata
import urllib.request
import urllib.error
from datetime import datetime, timezone

import pandas as pd
from .leagues import LEAGUES, SEASONS, require_league

COLUMNS = ['match_id','league','season','date','home','away','hg','ag',
           'odds_home','odds_draw','odds_away','odds_kind','source_file','source_round',
           'date_precision','timezone_known','neutral_venue','status_flags_known']
ROOT = Path(__file__).resolve().parents[1]
SOURCE_COMMIT = 'e6744429ee395bc86f247348c6184bb08d4eb361'

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def sha256(data):
    return hashlib.sha256(data).hexdigest()

def atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    os.replace(temporary, path)

def write_json(path, value):
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode())

def team_name(value):
    if not isinstance(value,str):
        raise ValueError('Team name must be a string')
    result = ' '.join(unicodedata.normalize('NFKC',value).split())
    if not result or any(ord(c)<32 for c in result):
        raise ValueError('Missing or invalid team name')
    return result

def canonical_team(league, value):
    name = team_name(value)
    aliases_path = ROOT/'data/team_aliases.json'
    aliases = json.loads(aliases_path.read_text(encoding='utf-8')) if aliases_path.exists() else {}
    mapping = aliases.get(league,{})
    normalized = {team_name(k).casefold():team_name(v) for k,v in mapping.items()}
    return normalized.get(name.casefold(),name)

def fixture_id(league, date, home, away):
    key = '|'.join([league,str(date)[:10],team_name(home).casefold(),team_name(away).casefold()])
    return hashlib.sha256(key.encode()).hexdigest()[:24]

def _season_date(date, season):
    if season not in SEASONS:
        raise ValueError(f'Season metadata unavailable: {season}')
    if not isinstance(date,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',date):
        raise ValueError('Expected ISO match date')
    dt = pd.Timestamp(date, tz='UTC')
    meta = SEASONS[season]
    if not pd.Timestamp(meta['start'],tz='UTC') <= dt < pd.Timestamp(meta['end'],tz='UTC'):
        raise ValueError('Match outside explicit season bounds')
    return dt

def _score(score):
    if not isinstance(score,(list,tuple)) or len(score)!=2:
        raise ValueError('No completed regulation-time score')
    if any(type(n) is not int or not 0 <= n <= 30 for n in score):
        raise ValueError('Invalid full-time score')
    return score

def parse_openfootball(path, league, season):
    """Keep numbered regular matchdays only; no playoffs/awarded/ET ambiguities."""
    meta = require_league(league,active=True)
    path = Path(path)
    data = json.loads(path.read_bytes())
    expected = {'IT2': ('serie b',), 'FR2': ('ligue 2',), 'EN2': ('championship',)}[league]
    if not any(x in str(data.get('name','')).casefold() for x in expected):
        raise ValueError('File competition identity disagrees with requested league')
    if season.replace('-', '/') not in data.get('name',''):
        # Source uses full second year in its title, e.g. 2024/25 or 2024/2025.
        start = season[:4]
        if not (start in data.get('name','') and str(int(start)+1) in data.get('name','')):
            raise ValueError('File season identity disagrees with requested season')
    records, exclusions = [], []
    for number,m in enumerate(data.get('matches',[]),1):
        try:
            if not re.fullmatch(r'(?:Matchday \d+|Regular, Matchday \d+|\d+\. Round)',str(m.get('round',''))):
                raise ValueError('Non-regular or unclassified stage')
            if any(m.get(k) for k in ('status','status_note','note','awarded','neutral')):
                raise ValueError('Status/venue flag needs manual review')
            date = _season_date(m.get('date'),season)
            score = m.get('score',{})
            if not isinstance(score,dict): raise ValueError('Placeholder/missing full-time score')
            hg,ag = _score(score.get('ft'))
            if any(k in score for k in ('et','aet','p','pen')):
                raise ValueError('Extra-time/penalty fixture excluded')
            home,away = team_name(m.get('team1')),team_name(m.get('team2'))
            if home.casefold()==away.casefold(): raise ValueError('Same team on both sides')
            records.append(dict(zip(COLUMNS,[fixture_id(league,m['date'],home,away),league,season,date,
                home,away,hg,ag,None,None,None,'unavailable',str(path),m['round'],'date',False,None,False])))
        except (ValueError,TypeError,KeyError) as e:
            exclusions.append({'source_file':str(path),'row':number,'reason':str(e),'date':m.get('date'),'home':m.get('team1'),'away':m.get('team2')})
    return records,exclusions

def parse_football_data(path, league, season):
    """Parse provider CSVs. Historical prices have unknown collection time, never live."""
    require_league(league,active=True)
    path = Path(path)
    records, exclusions = [], []
    text = path.read_bytes().decode('utf-8-sig')
    for number,m in enumerate(csv.DictReader(io.StringIO(text)),2):
        try:
            if m.get('Div') != LEAGUES[league]['division']: raise ValueError('Wrong competition division')
            parsed = pd.to_datetime(m.get('Date'),dayfirst=True,errors='raise').strftime('%Y-%m-%d')
            date = _season_date(parsed,season)
            if m.get('FTR') not in ('H','D','A'): raise ValueError('Missing completed result')
            hg,ag = _score([int(m['FTHG']),int(m['FTAG'])])
            if m['FTR'] != ('D' if hg==ag else 'H' if hg>ag else 'A'): raise ValueError('Inconsistent result')
            home,away = canonical_team(league,m.get('HomeTeam')),canonical_team(league,m.get('AwayTeam'))
            odds = []
            # Closing-price columns preferred so scenario is explicitly labelled.
            prefix = 'B365C' if all(m.get('B365C'+s) for s in 'HDA') else 'B365'
            for suffix in 'HDA':
                v = m.get(prefix+suffix)
                if v:
                    value = float(v)
                    if not (1 < value < float('inf')): raise ValueError('Invalid decimal odds')
                    odds.append(value)
                else: odds.append(None)
            kind = 'closing_snapshot_timestamp_unknown' if prefix=='B365C' else 'historical_snapshot_timestamp_unknown'
            records.append(dict(zip(COLUMNS,[fixture_id(league,parsed,home,away),league,season,date,home,away,hg,ag,
                *odds,kind,str(path),'regular season','date',False,None,False])))
        except (ValueError,TypeError,KeyError) as e:
            exclusions.append({'source_file':str(path),'row':number,'reason':str(e),'date':m.get('Date'),'home':m.get('HomeTeam'),'away':m.get('AwayTeam')})
    return records,exclusions

def download_archive(league, season, raw_dir=None, refresh=False):
    require_league(league,active=True)
    if season not in SEASONS: raise ValueError('Unknown season')
    raw_dir = Path(raw_dir or ROOT/'data/raw')
    destination = raw_dir/'openfootball'/season/(LEAGUES[league]['source']+'.json')
    manifest = destination.with_suffix('.manifest.json')
    metadata = None
    if destination.exists() and manifest.exists():
        metadata=json.loads(manifest.read_text(encoding='utf-8'))
        if sha256(destination.read_bytes())!=metadata['sha256']: raise ValueError(f'Cache integrity failure: {destination}')
        if not refresh:
            return {'league':league,'season':season,'status':'cached','path':str(destination)}
    revision = 'master' if refresh else SOURCE_COMMIT
    url = f"https://raw.githubusercontent.com/openfootball/football.json/{revision}/{season}/{LEAGUES[league]['source']}.json"
    headers={'User-Agent':'DrawBot/0.1 research; source caching'}
    if metadata and metadata.get('etag'):
        headers['If-None-Match']=metadata['etag']
    request=urllib.request.Request(url,headers=headers)
    try:
        with urllib.request.urlopen(request,timeout=30) as r:
            content=r.read()
            etag=r.headers.get('ETag')
    except urllib.error.HTTPError as exc:
        if exc.code==304 and metadata is not None:
            return {'league':league,'season':season,'status':'unchanged','path':str(destination)}
        raise
    if metadata is not None and sha256(content)==metadata['sha256']:
        return {'league':league,'season':season,'status':'unchanged','path':str(destination)}
    # Validate content, identity and season before replacing a verified cache.
    with tempfile.TemporaryDirectory() as temporary_dir:
        candidate=Path(temporary_dir)/destination.name
        candidate.write_bytes(content)
        new_rows,_=parse_openfootball(candidate,league,season)
    if destination.exists():
        old_rows,_=parse_openfootball(destination,league,season)
        if len(new_rows)<len(old_rows):
            raise ValueError('Refresh removed completed matches; old verified data preserved for review')
    digest=sha256(content)
    if destination.exists() and sha256(destination.read_bytes())!=digest:
        previous=destination.with_name(destination.stem+'.'+sha256(destination.read_bytes())[:16]+'.archive.json')
        if not previous.exists(): atomic_bytes(previous,destination.read_bytes())
        if manifest.exists(): atomic_bytes(previous.with_suffix('.manifest.json'),manifest.read_bytes())
    atomic_bytes(destination,content)
    write_json(manifest,{'source_name':'openfootball/football.json','source_url':url,'downloaded_at':utc_now(),
        'sha256':digest,'data_version':digest,'source_revision':revision,'competition':league,'season':season,'bytes':len(content),
        'etag':etag,'coverage':'Regular-season full-time results after conservative exclusions; no odds',
        'license':'Upstream public domain/CC0 football data; see docs/SOURCES.md'})
    return {'league':league,'season':season,'status':'downloaded','path':str(destination)}

def _acquire_batch(raw_dir, seasons, refresh):
    tasks=[(league,season) for season in (seasons or list(SEASONS)) for league in ('IT2','FR2','EN2')]
    outcomes=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures={pool.submit(download_archive,l,s,raw_dir,refresh):(l,s) for l,s in tasks}
        for future in concurrent.futures.as_completed(futures):
            league,season=futures[future]
            try: outcomes.append(future.result())
            except Exception as e: outcomes.append({'league':league,'season':season,'status':'error','error':str(e)})
    return sorted(outcomes,key=lambda x:(x['league'],x['season']))


def _promote_refresh(staging, raw_dir):
    """Copy only changed staged bytes; roll back ordinary promotion failures."""
    originals={}
    try:
        for source in sorted(staging.rglob('*')):
            if not source.is_file(): continue
            target=raw_dir/source.relative_to(staging)
            content=source.read_bytes()
            old=target.read_bytes() if target.exists() else None
            if old==content: continue
            originals[target]=old
            atomic_bytes(target,content)
    except BaseException:
        for target,old in reversed(list(originals.items())):
            if old is None:
                target.unlink(missing_ok=True)
            else:
                atomic_bytes(target,old)
        raise


def acquire(raw_dir=None, seasons=None, refresh=False):
    """Refresh in a staging copy, validating the complete dataset before promotion.

    Network errors leave individual cached files available. Cross-source identity
    or result inconsistencies reject the whole proposed refresh, preserving the
    default verified dataset rather than merely archiving a broken replacement.
    """
    raw_dir=Path(raw_dir or ROOT/'data/raw')
    if not refresh:
        outcomes=_acquire_batch(raw_dir,seasons,False)
    else:
        with tempfile.TemporaryDirectory(prefix='drawbot-refresh-') as temporary:
            staging=Path(temporary)/'raw'
            if raw_dir.exists(): shutil.copytree(raw_dir,staging)
            else: staging.mkdir()
            outcomes=_acquire_batch(staging,seasons,True)
            try:
                load_matches(staging)
                _promote_refresh(staging,raw_dir)
            except (OSError,ValueError,TypeError,KeyError) as exc:
                for outcome in outcomes:
                    if outcome['status']=='downloaded': outcome['status']='rejected'
                outcomes.append({'league':'ALL','season':'ALL','status':'error',
                    'error':'Refresh rejected; verified cache unchanged: '+str(exc)})
            # A temporary implementation path is never part of the public audit.
            for outcome in outcomes:
                for key in ('path','error'):
                    if key in outcome: outcome[key]=outcome[key].replace(str(staging),str(raw_dir))
    report=raw_dir.parent/'acquisition.json'
    write_json(report,{'updated_at':utc_now(),'outcomes':outcomes})
    return outcomes

def load_matches(raw_dir=None, report_dir=None):
    raw_dir=Path(raw_dir or ROOT/'data/raw')
    records,exclusions=[],[]
    for season in SEASONS:
        for league in ('IT2','FR2','EN2'):
            path=raw_dir/'openfootball'/season/(LEAGUES[league]['source']+'.json')
            if not path.exists(): continue
            manifest=path.with_suffix('.manifest.json')
            if not manifest.exists() or json.loads(manifest.read_text(encoding='utf-8'))['sha256']!=sha256(path.read_bytes()):
                raise ValueError(f'Unverified source file: {path}')
            rows,exc=parse_openfootball(path,league,season)
            # Verified CSV preferred for the whole EN2 season, avoiding cross-source identity ambiguity.
            supplemental=raw_dir/'sportbot'/season/'E1.csv'
            if league=='EN2' and supplemental.exists():
                metadata=json.loads(supplemental.with_suffix('.manifest.json').read_text(encoding='utf-8'))
                if metadata['sha256']!=sha256(supplemental.read_bytes()): raise ValueError('Supplemental integrity failure')
                provider_rows,extra=parse_football_data(supplemental,league,season)
                left={(r['date'],r['home'],r['away']):(r['hg'],r['ag']) for r in rows}
                right={(r['date'],r['home'],r['away']):(r['hg'],r['ag']) for r in provider_rows}
                if left!=right: raise ValueError('Cross-source alias/results mismatch; refuse ambiguous merge')
                rows=provider_rows
                exc+=extra
            records+=rows; exclusions+=exc
    frame=pd.DataFrame(records,columns=COLUMNS)
    if not frame.empty:
        frame['date']=pd.to_datetime(frame.date,utc=True)
        frame=frame.sort_values(['date','league','home','away']).reset_index(drop=True)
        duplicated=frame.duplicated(['league','date','home','away'],keep=False)
        for _,group in frame[duplicated].groupby(['league','date','home','away']):
            if group[['hg','ag']].drop_duplicates().shape[0]>1: raise ValueError('Conflicting duplicate outcomes')
        for _,row in frame[frame.duplicated('match_id')].iterrows():
            exclusions.append({'source_file':row.source_file,'reason':'Duplicate fixture','match_id':row.match_id})
        frame=frame.drop_duplicates('match_id').reset_index(drop=True)
    if report_dir:
        report_dir=Path(report_dir); report_dir.mkdir(parents=True,exist_ok=True)
        write_json(report_dir/'exclusions.json',exclusions)
        coverage=[]
        for league,meta in LEAGUES.items():
            part=frame[frame.league==league] if not frame.empty else frame
            coverage.append({'league':league,'name':meta['name'],'training_ready':bool(len(part)),
                'completed_matches':len(part),'seasons':sorted(part.season.unique()) if len(part) else [],
                'first_date':str(part.date.min()) if len(part) else None,'last_date':str(part.date.max()) if len(part) else None,
                'matches_with_draw_odds':int(part.odds_draw.notna().sum()) if len(part) else 0,
                'missing_fields':['known historical odds timestamps','verified injury/lineup/xG data','neutral/awarded flags'],
                'note':'Date-only; strict prior-date features; regular numbered matchdays only' if len(part) else 'Pending verified downloadable source; no forecasts'})
        write_json(report_dir/'coverage.json',coverage)
        frame.to_csv(report_dir/'matches.csv',index=False)
    return frame

def read_fixtures(path, matches=None):
    """User-supplied real fixtures require precise, timezone-aware kickoff times."""
    from datetime import datetime
    fixtures=pd.read_csv(path,keep_default_na=False)
    needed={'league','season','kickoff','home','away'}
    if not needed.issubset(fixtures.columns): raise ValueError(f'Fixture CSV needs {sorted(needed)}')
    rows=[]
    for item in fixtures.to_dict('records'):
        league=item['league']; require_league(league,active=True)
        kickoff=datetime.fromisoformat(str(item['kickoff']).replace('Z','+00:00'))
        if kickoff.tzinfo is None or kickoff.utcoffset() is None: raise ValueError('Kickoff must include timezone offset')
        kickoff=kickoff.astimezone(timezone.utc)
        _season_date(kickoff.date().isoformat(),str(item['season']))
        home,away=canonical_team(league,item['home']),canonical_team(league,item['away'])
        if home.casefold()==away.casefold(): raise ValueError('Same home and away team')
        if matches is not None:
            teams=set(matches.loc[matches.league==league,'home']) | set(matches.loc[matches.league==league,'away'])
            if home not in teams or away not in teams: raise ValueError(f'Unknown team in {league}; use verified source names, no guessed aliases')
        rows.append({**item,'home':home,'away':away,'kickoff':kickoff.isoformat(),'date':pd.Timestamp(kickoff).normalize(),
            'match_id':fixture_id(league,kickoff.isoformat(),home,away)})
    result=pd.DataFrame(rows)
    if len(result) and result.match_id.duplicated().any(): raise ValueError('Duplicate fixtures in import')
    return result
