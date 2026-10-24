"""Append-only Football-Data archives for Phase 2; Phase 1 files stay untouched."""
from __future__ import annotations

import concurrent.futures
import csv
from datetime import datetime, timezone
import io
import json
import math
from pathlib import Path
import re
import urllib.error
import urllib.request

import pandas as pd

from .data import COLUMNS, ROOT, _season_date, atomic_bytes, canonical_team, fixture_id, sha256, team_name, utc_now, write_json
from .leagues import LEAGUES, SEASONS

PRIMARY_ROOT = ROOT/'data/raw/phase2/football-data'
PRIMARY = ('IT2','FR2','EN2')
SOURCE_BASE = 'https://www.football-data.co.uk/mmz4281'
ALIAS_PATH = ROOT/'data/team_aliases_phase2.json'


def _is_utf8(content):
    try:content.decode('utf-8-sig');return True
    except UnicodeDecodeError:return False

def _team_normalizer(league):
    mapping={}
    for path in (ROOT/'data/team_aliases.json',ALIAS_PATH):
        aliases=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        mapping.update({team_name(k).casefold():team_name(v) for k,v in aliases.get(league,{}).items()})
    def normalize(value):
        result=team_name(value);seen=set()
        while result.casefold() in mapping:
            if result.casefold() in seen: raise ValueError('Cyclic reviewed team aliases')
            seen.add(result.casefold())
            updated=mapping[result.casefold()]
            if updated==result:break
            result=updated
        return result
    return normalize


def canonical_primary_team(league, value):
    return _team_normalizer(league)(value)


def parse_primary_csv(content, league, season, *, source_file='', now=None, aliases=True):
    """Validate scores independently of missing prices; never create kickoff UTC times.

    Provider full-time FTR/FTHG/FTAG fields are regulation-time league scores.
    Status/neutral/awarded flags are unavailable, a residual source limitation.
    """
    if league not in PRIMARY: raise ValueError('Unsupported primary competition')
    if season not in SEASONS: raise ValueError('Unknown source season metadata')
    if isinstance(content,bytes):
        try:text=content.decode('utf-8-sig')
        except UnicodeDecodeError:text=content.decode('cp1252')
    else:text=str(content)
    reader=csv.DictReader(io.StringIO(text))
    required={'Div','Date','HomeTeam','AwayTeam','FTHG','FTAG','FTR'}
    if not required.issubset(reader.fieldnames or []): raise ValueError('Historical CSV required fields missing')
    cutoff=pd.Timestamp(now or datetime.now(timezone.utc))
    if cutoff.tzinfo is None: raise ValueError('Current time must be timezone-aware')
    cutoff=cutoff.tz_convert('UTC').normalize()
    rows=[];excluded=[]
    normalize=_team_normalizer(league) if aliases else team_name
    for number,row in enumerate(reader,2):
        if not any(str(v or '').strip() for v in row.values()): continue
        if row.get('Div')!=LEAGUES[league]['division']:
            raise ValueError(f'Wrong competition division at row {number}')
        try:
            raw_date=(row.get('Date') or '').strip()
            date_format='%d/%m/%Y' if re.fullmatch(r'\d{2}/\d{2}/\d{4}',raw_date) else '%d/%m/%y'
            if not re.fullmatch(r'\d{2}/\d{2}/(?:\d{2}|\d{4})',raw_date): raise ValueError('Invalid day-first date')
            date=_season_date(datetime.strptime(raw_date,date_format).strftime('%Y-%m-%d'),season)
            if date>cutoff: raise ValueError('Future-dated completed score excluded')
            if row.get('FTR') not in ('H','D','A'): raise ValueError('No completed full-time result')
            values=[(row.get(k) or '').strip() for k in ('FTHG','FTAG')]
            if not all(re.fullmatch(r'\d{1,2}',v) and int(v)<=30 for v in values): raise ValueError('Invalid full-time score')
            hg,ag=map(int,values)
            if row['FTR']!=('D' if hg==ag else 'H' if hg>ag else 'A'): raise ValueError('Full-time result label disagrees with score')
            home,away=normalize(row.get('HomeTeam')),normalize(row.get('AwayTeam'))
            if home.casefold()==away.casefold(): raise ValueError('Same team on both sides')
            odds=[None,None,None];kind='unavailable';bookmaker=None
            for prefix,label in [('B365C','Bet365 closing'),('AvgC','Market average closing'),('B365','Bet365 snapshot'),('Avg','Market average snapshot')]:
                candidates=[]
                for suffix in 'HDA':
                    try:
                        price=float(row.get(prefix+suffix) or 'nan')
                        candidates.append(price if math.isfinite(price) and price>1 else None)
                    except (TypeError,ValueError):candidates.append(None)
                if all(p is not None for p in candidates):
                    odds=candidates;bookmaker=label
                    kind='closing_snapshot_timestamp_unknown' if prefix.endswith('C') else 'historical_snapshot_timestamp_unknown'
                    break
            result=dict(zip(COLUMNS,[fixture_id(league,date.isoformat(),home,away),league,season,date,home,away,hg,ag,
                *odds,kind,source_file,'regular season','date',False,None,False]))
            result['bookmaker']=bookmaker
            result['odds_timestamp']=None
            rows.append(result)
        except (ValueError,TypeError,KeyError) as exc:
            excluded.append({'source_file':source_file,'row':number,'date':row.get('Date'),'home':row.get('HomeTeam'),
                             'away':row.get('AwayTeam'),'reason':str(exc)})
    result=pd.DataFrame(rows,columns=COLUMNS+['bookmaker','odds_timestamp'])
    if len(result):
        duplicate=result.match_id.duplicated(keep=False)
        for _,group in result.loc[duplicate].groupby('match_id'):
            if len(group[['hg','ag']].drop_duplicates())>1: raise ValueError('Conflicting duplicate result')
        if duplicate.any(): raise ValueError('Duplicate fixtures in provider archive')
    return result,excluded


def _read_index(root):
    path=root/'index.json'
    if not path.exists():return {'format':1,'entries':{}}
    index=json.loads(path.read_text(encoding='utf-8'))
    if index.get('format')!=1 or not isinstance(index.get('entries'),dict):raise ValueError('Unsupported primary source index')
    return index


def _source_paths(root,entry):
    path=root/entry['file'];manifest=root/entry['manifest']
    if not path.resolve().is_relative_to(root.resolve()) or not manifest.resolve().is_relative_to(root.resolve()):
        raise ValueError('Source path escapes raw archive')
    return path,manifest


def _verify_entry(root,entry):
    path,manifest=_source_paths(root,entry)
    meta=json.loads(manifest.read_text(encoding='utf-8'))
    content=path.read_bytes()
    if sha256(content)!=meta['sha256'] or meta['sha256']!=entry['sha256']:raise ValueError('Primary archive integrity failure')
    if meta['league']!=entry['league'] or meta['season']!=entry['season']:raise ValueError('Primary archive identity mismatch')
    return path,meta,content


def acquire_primary(raw_dir=None,seasons=None,refresh=False):
    """Download immutable source versions; failed updates preserve active valid entries."""
    root=Path(raw_dir or PRIMARY_ROOT)
    index=_read_index(root);entries=dict(index['entries']);outcomes=[]
    selected=list(seasons or SEASONS)
    if not set(selected).issubset(SEASONS):raise ValueError('Unknown source season metadata')
    tasks=[(league,season) for league in PRIMARY for season in selected]
    def retrieve(league,season):
        key=league+'/'+season;previous=entries.get(key);metadata=None
        if previous:
            path,metadata,old=_verify_entry(root,previous)
            if not refresh:return {'league':league,'season':season,'status':'cached','path':str(path)},None
        code=season[2:4]+str(int(season[:4])+1)[2:]
        url=f"{SOURCE_BASE}/{code}/{LEAGUES[league]['division']}.csv"
        headers={'User-Agent':'DrawBot/0.2 personal football research; cached downloads'}
        if metadata and metadata.get('etag'):headers['If-None-Match']=metadata['etag']
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=30) as response:
                content=response.read();etag=response.headers.get('ETag');modified=response.headers.get('Last-Modified')
        except urllib.error.HTTPError as exc:
            if exc.code==304 and previous:return {'league':league,'season':season,'status':'unchanged','path':str(path)},None
            raise
        digest=sha256(content)
        if previous and digest==previous['sha256']:return {'league':league,'season':season,'status':'unchanged','path':str(path)},None
        frame,excluded=parse_primary_csv(content,league,season,source_file=url)
        if frame.empty:raise ValueError('No verified completed matches in downloaded archive')
        if previous:
            old_frame,_=parse_primary_csv(old,league,season,source_file=url)
            if len(frame)<len(old_frame):raise ValueError('Downloaded update removed verified completed matches; cached version retained')
        relative=Path(season)/(LEAGUES[league]['division']+'.'+digest[:16]+'.csv')
        manifest_relative=relative.with_suffix('.manifest.json')
        dest=root/relative;manifest=root/manifest_relative
        meta={'source_name':'Football-Data.co.uk','source_url':url,'downloaded_at':utc_now(),
            'sha256':digest,'data_version':digest,'league':league,'competition':LEAGUES[league]['name'],'season':season,
            'bytes':len(content),'encoding':('utf-8-sig' if _is_utf8(content) else 'cp1252'),'etag':etag,'last_modified':modified,'completed_matches':len(frame),
            'first_date':frame.date.min().isoformat(),'last_date':frame.date.max().isoformat(),
            'matches_with_full_1x2':int(frame[['odds_home','odds_draw','odds_away']].notna().all(axis=1).sum()),
            'historical_odds_timestamp':None,'kickoff_timezone_verified':False,
            'data_terms':'Freely downloadable for personal research; provider retains its data terms. No paid services used.',
            'limitations':['Date-only historical features; provider clock time is not relabelled UTC.',
                'Unknown awarded/abandoned/neutral flags may remain in source.',
                'Exact historical quote collection times unavailable; prices are not early-time executable evidence.'],
            'exclusions':excluded}
        if dest.exists() and dest.read_bytes()!=content:raise ValueError('Immutable archive filename collision')
        if not dest.exists():atomic_bytes(dest,content)
        if not manifest.exists():write_json(manifest,meta)
        entry={'league':league,'season':season,'file':relative.as_posix(),'manifest':manifest_relative.as_posix(),'sha256':digest}
        return {'league':league,'season':season,'status':'downloaded','path':str(dest),'completed_matches':len(frame)},entry
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures={pool.submit(retrieve,l,s):(l,s) for l,s in tasks}
        for future in concurrent.futures.as_completed(futures):
            league,season=futures[future]
            try:
                outcome,entry=future.result();outcomes.append(outcome)
                if entry:entries[league+'/'+season]=entry
            except Exception as exc:outcomes.append({'league':league,'season':season,'status':'error','error':str(exc)})
    # New index only refers to validated immutable files. Existing files are never rewritten.
    write_json(root/'index.json',{'format':1,'updated_at':utc_now(),'entries':dict(sorted(entries.items()))})
    outcomes.sort(key=lambda x:(x['league'],x['season']))
    write_json(root/'last_acquisition.json',{'updated_at':utc_now(),'outcomes':outcomes})
    return outcomes


def load_primary(raw_dir=None,*,index_snapshot=None):
    root=Path(raw_dir or PRIMARY_ROOT)
    index=json.loads(Path(index_snapshot).read_text(encoding='utf-8')) if index_snapshot else _read_index(root)
    if index.get('format')!=1 or not isinstance(index.get('entries'),dict):raise ValueError('Invalid primary index snapshot')
    frames=[]
    for key,entry in sorted(index['entries'].items()):
        path,meta,content=_verify_entry(root,entry)
        frame,_=parse_primary_csv(content,entry['league'],entry['season'],source_file=str(path),now=meta['downloaded_at'])
        frames.append(frame)
    result=pd.concat(frames,ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS+['bookmaker','odds_timestamp'])
    if len(result):
        blocked={r['match_id'] for r in known_awarded_exclusions()}
        result=result.loc[~result.match_id.isin(blocked)].reset_index(drop=True)
    return result


def primary_exclusions(raw_dir=None,*,index_snapshot=None):
    root=Path(raw_dir or PRIMARY_ROOT);excluded=[]
    index=json.loads(Path(index_snapshot).read_text(encoding='utf-8')) if index_snapshot else _read_index(root)
    for entry in index['entries'].values():
        path,meta,content=_verify_entry(root,entry)
        _,items=parse_primary_csv(content,entry['league'],entry['season'],source_file=str(path),now=meta['downloaded_at']);excluded+=items
    existing_ids=set()
    for entry in _read_index(root)['entries'].values():
        _,meta,content=_verify_entry(root,entry)
        frame,_=parse_primary_csv(content,entry['league'],entry['season'],now=meta['downloaded_at'])
        existing_ids.update(frame.match_id)
    excluded.extend(r for r in known_awarded_exclusions() if r['match_id'] in existing_ids)
    return excluded


def known_awarded_exclusions():
    result=[]
    for path in sorted((ROOT/'data/raw/openfootball').glob('*/*.json')):
        if '.manifest.' in path.name:continue
        league=next((key for key in PRIMARY if path.name==LEAGUES[key]['source']+'.json'),None)
        if league is None:continue
        manifest=path.with_suffix('.manifest.json')
        if not manifest.exists() or sha256(path.read_bytes())!=json.loads(manifest.read_text(encoding='utf-8'))['sha256']:
            raise ValueError('Known-status reference archive integrity failure')
        for item in json.loads(path.read_bytes()).get('matches',[]):
            if item.get('status')!='awarded':continue
            home,away=canonical_primary_team(league,item['team1']),canonical_primary_team(league,item['team2'])
            result.append({'match_id':fixture_id(league,item['date'],home,away),'league':league,'season':path.parent.name,
                'date':item['date'],'home':home,'away':away,'reason':'Known awarded result excluded from played regulation-time modelling',
                'reference_file':str(path),'source_status':'awarded'})
    return result


def derive_phase2_aliases(raw_dir=None, phase1_raw_dir=None, output_path=None, evidence_path=None):
    """Derive reviewed exact-match aliases, without edit distance or guessed suffixes.

    A unique intersection of same-date, same-role, same-score observations must
    identify a team on at least three appearances, and at least three entire
    mapped fixtures must then agree. Renamed spellings are connected only via
    the provider's stable native identity with those independent confirmations.
    """
    from collections import defaultdict
    from .data import parse_openfootball
    root=Path(raw_dir or PRIMARY_ROOT)
    phase1=Path(phase1_raw_dir or ROOT/'data/raw')
    native_frames={};old_rows={};candidates=defaultdict(list);skipped=[]
    for key,entry in _read_index(root)['entries'].items():
        league,season=entry['league'],entry['season']
        old=phase1/'openfootball'/season/(LEAGUES[league]['source']+'.json')
        if not old.exists():continue
        path,meta,content=_verify_entry(root,entry)
        frame,_=parse_primary_csv(content,league,season,source_file=str(path),now=meta['downloaded_at'],aliases=False)
        rows,_=parse_openfootball(old,league,season)
        native_frames[(league,season)]=frame;old_rows[(league,season)]=rows
        by_role=defaultdict(set)
        for match in rows:
            for role,team in [('home',match['home']),('away',match['away'])]:
                by_role[(match['date'],role,match['hg'],match['ag'])].add(team)
        flagged_dates={pd.Timestamp(item['date'],tz='UTC') for item in json.loads(old.read_bytes()).get('matches',[]) if item.get('status')}
        appearances=defaultdict(list)
        for match in frame.itertuples():
            if match.date in flagged_dates:continue
            for role,team in [('home',match.home),('away',match.away)]:
                observed=by_role.get((match.date,role,match.hg,match.ag),set())
                if observed:appearances[team].append(observed)
        for native,observations in appearances.items():
            intersection=set.intersection(*observations) if observations else set()
            if len(observations)>=3 and len(intersection)==1:
                candidates[(league,native)].append({'season':season,'canonical':next(iter(intersection)),
                    'same_date_role_score_observations':len(observations),'source_file':str(path),'reference_file':str(old),
                    'source_sha256':meta['sha256']})
            else:
                skipped.append({'league':league,'season':season,'native_name':native,'reason':'No unique >=3-observation exact-role/date/score intersection'})
    old_aliases=json.loads((ROOT/'data/team_aliases.json').read_text(encoding='utf-8'))
    maps={lg:{} for lg in PRIMARY};evidence=[];proposal={}
    for (league,native),observations in sorted(candidates.items()):
        names={r['canonical'] for r in observations}
        preferred=old_aliases.get(league,{}).get(native)
        chosen=preferred if preferred in names else max(observations,key=lambda r:r['season'])['canonical']
        proposal[(league,native)]=(chosen,observations)
        if native!=chosen:maps[league][native]=chosen
        for variant in names:
            if variant!=chosen:
                existing=maps[league].get(variant)
                if existing and existing!=chosen:raise ValueError('Ambiguous source spelling maps to distinct teams')
                maps[league][variant]=chosen
    def resolve(league,name):
        result=name
        for _ in range(3):
            updated=maps[league].get(result,result)
            if updated==result:break
            result=updated
        return result
    full_counts=defaultdict(int);disagreements=[]
    for (league,season),frame in native_frames.items():
        references={(m['date'],resolve(league,m['home']),resolve(league,m['away'])):(m['hg'],m['ag']) for m in old_rows[(league,season)]}
        for row in frame.itertuples():
            key=(row.date,resolve(league,row.home),resolve(league,row.away))
            reference=references.get(key)
            if reference==(row.hg,row.ag):
                full_counts[(league,row.home)]+=1;full_counts[(league,row.away)]+=1
            elif reference is not None:
                disagreements.append({'league':league,'season':season,'date':row.date.isoformat(),'home':row.home,'away':row.away,
                    'provider_score':[row.hg,row.ag],'reference_score':list(reference),'treatment':'Recorded disagreement; source precedence must be explicit, never counted twice'})
    approved={lg:{} for lg in PRIMARY}
    for (league,native),(chosen,observations) in proposal.items():
        confirmations=full_counts[(league,native)]
        if confirmations<3:
            skipped.append({'league':league,'native_name':native,'reason':'Fewer than three complete mapped fixtures confirmed'})
            continue
        for name in {native}|{r['canonical'] for r in observations}:
            if name!=chosen:
                if name in approved[league] and approved[league][name]!=chosen:raise ValueError('Conflicting approved team aliases')
                approved[league][name]=chosen
        evidence.append({'league':league,'native_name':native,'canonical':chosen,
            'complete_exact_fixture_confirmations':confirmations,'observations':observations})
    approved={lg:dict(sorted(values.items())) for lg,values in approved.items()}
    write_json(output_path or ALIAS_PATH,approved)
    result={'method':'Unique >=3 appearance intersection by source date, home/away role and exact full-time score; then >=3 full mapped-fixture score confirmations. No fuzzy matching.',
        'minimum_confirmations':3,'aliases':evidence,'unresolved':skipped,'score_disagreements':disagreements,
        'limitations':['Source spellings may change; aliases connect only identities supported by overlapping real fixtures.',
            'A score disagreement is not resolved by changing raw data; preserve sources and use documented league-season precedence.']}
    write_json(evidence_path or ROOT/'data/team_aliases_phase2_evidence.json',result)
    return approved,result
