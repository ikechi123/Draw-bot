"""Conservative adapters for the Phase 2 secondary-source archive.

Only an explicit competition-season artifact can become training data. Country
slices lacking seasons/stages remain inspectable dated archives, never silently
assigned seasons. All original Phase 1 inputs remain untouched.
"""
from __future__ import annotations

import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

import pandas as pd

from .data import ROOT, COLUMNS, fixture_id, team_name

SECONDARY_ROOT = ROOT/'data/raw/phase2/secondary'
COUNTRIES = {'IR1':'iran','KE1':'kenya','ZA1':'south-africa'}
ITALY_COMMIT='48954d163c312aa705efacb64f771267031fe6eb'
WORLD_COMMIT='6ba5e7e8f8657b6ccdeb0e89778765423f8d5aaf'
WORLD_HASH='a3f4ec5d922179bd15a7fba889471e71cffa4800cb5109982e956610e658db8d'
MONTHS={name:i+1 for i,name in enumerate(('Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'))}
WEEKDAYS=('Mon','Tue','Wed','Thu','Fri','Sat','Sun')


def _verified(path):
    path=Path(path)
    metadata=json.loads(path.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    if hashlib.sha256(path.read_bytes()).hexdigest()!=metadata['sha256']:
        raise ValueError(f'Secondary archive integrity failure: {path}')
    return metadata


def _row(path,league,season,date,home,away,hg,ag,round_label,**extra):
    home,away=team_name(home),team_name(away)
    if home.casefold()==away.casefold():raise ValueError('Identical home and away identity')
    if any(type(g) is not int or not 0<=g<=30 for g in (hg,ag)):
        raise ValueError('Invalid regulation-time score')
    result=dict(zip(COLUMNS,[fixture_id(league,date,home,away),league,season,pd.Timestamp(date,tz='UTC'),
        home,away,hg,ag,None,None,None,'unavailable',str(path),round_label,'date',False,None,False]))
    result.update(extra)
    return result


def _unique(records,exclusions):
    result={}
    for row in records:
        old=result.get(row['match_id'])
        if old:
            if (old['hg'],old['ag'])!=(row['hg'],row['ag']):
                raise ValueError('Conflicting duplicate secondary outcomes')
            exclusions.append({'source_file':row['source_file'],'reason':'Duplicate fixture','match_id':row['match_id']})
        else:result[row['match_id']]=row
    return list(result.values()),exclusions


def parse_serie_c_text(path,league='IT3A',season='2024-25'):
    """Parse only the verified Group A regular-season Football.TXT artifact."""
    path=Path(path)
    if league!='IT3A' or season!='2024-25':
        raise ValueError('Explicit secondary competition/season metadata unavailable')
    text=path.read_bytes().decode('utf-8-sig')
    if path.name!='3-seriec_a.txt' or not text.startswith('= Italian Serie C (North & Central West) 2024/25'):
        raise ValueError('Source does not verify Serie C Group A 2024/25 identity')
    # The source season/header supplies this cross-year boundary. Do not use a
    # generic calendar-year rule for Iran, Kenya, Argentina or other seasons.
    season_start=pd.Timestamp('2024-07-01',tz='UTC')
    season_end=pd.Timestamp('2025-07-01',tz='UTC')
    records,exclusions=[],[]
    day=None;round_label=None
    for number,line in enumerate(text.splitlines(),1):
        stripped=line.strip()
        if stripped.startswith('▪'):
            match=re.fullmatch(r'▪\s*Matchday (\d+)',stripped)
            round_label=f'Matchday {match[1]}' if match and 1<=int(match[1])<=38 else None
            day=None
            continue
        date_match=re.fullmatch(r'(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2})(?: (\d{4}))?',stripped)
        if date_match:
            month=MONTHS[date_match[2]]
            year=int(date_match[4]) if date_match[4] else (2024 if month>=7 else 2025)
            try:
                candidate=pd.Timestamp(datetime(year,month,int(date_match[3])),tz='UTC')
                if not season_start<=candidate<season_end or WEEKDAYS[candidate.weekday()]!=date_match[1]:
                    raise ValueError('Date/weekday outside explicit source season')
                day=candidate.date().isoformat()
            except ValueError:
                day=None
            continue
        if not re.search(r'\s+v\s+',line):continue
        try:
            if round_label is None:raise ValueError('Unclassified/non-regular stage')
            if day is None:raise ValueError('Missing/invalid explicit season date')
            if re.search(r'\b(?:awarded|abandoned|postponed|penalties|aet)\b',line,re.I):
                raise ValueError('Flagged/extra-time match needs review')
            left,right=re.split(r'\s+v\s+',stripped,maxsplit=1)
            home=re.sub(r'^\d{2}:\d{2}\s+','',left)
            score=re.fullmatch(r'(.+?)\s+(\d+)-(\d+)(?:\s+\(\d+-\d+\))?',right)
            if not score:raise ValueError('No unambiguous completed regulation-time score')
            away,hg,ag=score[1],int(score[2]),int(score[3])
            records.append(_row(path,league,season,day,home,away,hg,ag,round_label,
                season_metadata_status='EXPLICIT_SOURCE_SEASON',training_eligible=True))
        except ValueError as exc:
            exclusions.append({'source_file':str(path),'row':number,'date':day,'reason':str(exc)})
    return _unique(records,exclusions)


def parse_worldfootball_slice(path,league):
    """Read a country subset, preserving unknown season/stage rather than guessing."""
    if league not in COUNTRIES:raise ValueError('Unsupported secondary country competition')
    path=Path(path);records=[];exclusions=[]
    with path.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream)
        required={'home','away','date','gh','ga','full_time','competition','home_ident','away_ident','level'}
        if not required.issubset(reader.fieldnames or []):raise ValueError('Missing original source fields')
        for number,item in enumerate(reader,2):
            try:
                if item['competition']!=COUNTRIES[league] or item['level']!='national':
                    raise ValueError('Wrong source competition or international fixture')
                if item['full_time']!='F':raise ValueError('Extra-time/penalty or unknown full-time status')
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',item['date']):raise ValueError('Invalid source date')
                datetime.fromisoformat(item['date'])
                goals=[float(item[k]) for k in ('gh','ga')]
                if any(not pd.notna(g) or not g.is_integer() for g in goals):raise ValueError('Missing/noninteger goals')
                if not item['home_ident'] or not item['away_ident']:raise ValueError('Missing source team identifier')
                records.append(_row(path,league,None,item['date'],item['home'],item['away'],int(goals[0]),int(goals[1]),None,
                    source_home_ident=item['home_ident'],source_away_ident=item['away_ident'],
                    season_metadata_status='UNVERIFIED',training_eligible=False))
            except (ValueError,TypeError) as exc:
                exclusions.append({'source_file':str(path),'row':number,'date':item.get('date'),'reason':str(exc)})
    return _unique(records,exclusions)


def load_secondary_matches(root=None,include_unmapped=False):
    """Return verified-season history; optionally include explicitly untrainable archives."""
    root=Path(root or SECONDARY_ROOT)
    rows=[]
    path=root/'openfootball_italy/2024-25/3-seriec_a.txt'
    if path.exists():
        metadata=_verified(path)
        if metadata.get('competition')!='IT3A' or metadata.get('group')!='A' or metadata.get('season')!='2024-25':
            raise ValueError('Secondary group/season manifest mismatch')
        part,_=parse_serie_c_text(path);rows+=part
    if include_unmapped:
        for league,country in COUNTRIES.items():
            path=root/'schochastics'/(country+'.csv')
            if path.exists():
                metadata=_verified(path)
                if metadata.get('competition')!=league or metadata.get('original_source_sha256')!=WORLD_HASH:
                    raise ValueError('Secondary country/source manifest mismatch')
                part,_=parse_worldfootball_slice(path,league);rows+=part
    result=pd.DataFrame(rows,columns=COLUMNS+['season_metadata_status','training_eligible','source_home_ident','source_away_ident'])
    if len(result):result=result.sort_values(['date','league','match_id']).reset_index(drop=True)
    return result


def secondary_coverage(root=None):
    root=Path(root or SECONDARY_ROOT)
    frame=load_secondary_matches(root,include_unmapped=True)
    result=[]
    for league in ('IR1','AR2','AR4','IT3A','ZA1','KE1'):
        part=frame.loc[frame.league==league]
        explicit=league=='IT3A' and len(part)>0
        result.append({'league':league,'completed_matches':len(part),'training_ready':bool(explicit),
            'forecast_ready':False,'seasons':['2024-25'] if explicit else [],
            'first_date':part.date.min().isoformat() if len(part) else None,
            'last_date':part.date.max().isoformat() if len(part) else None,
            'source_name':'openfootball/italy' if explicit else 'schochastics/football-data' if len(part) else None,
            'odds_available':False,'kickoff_timezone_known':False,
            'status':'ARCHIVED_SINGLE_STALE_SEASON' if explicit else 'ARCHIVED_SEASON_UNVERIFIED' if len(part) else 'PENDING_SOURCE',
            'note':'Only one partial regular season; prior final-test period is not a new validation opportunity' if explicit else
                'Dated full-time results archived; no verified season/stage labels, excluded from training and live forecasts' if len(part) else
                'No exact-division free downloadable source verified; top-division Argentina is excluded'})
    return result


def acquire_secondary(root=None,cache_dir=None):
    """Reproduce pinned archives, reusing shipped slices and preserving raw bytes.

    PyArrow20.0.0 is optional and needed only to recreate the derived country
    slices from the16MB consolidated Parquet; ordinary use needs no PyArrow.
    This does not pretend to be a current fixture or fresh results feed.
    """
    from datetime import timezone
    import urllib.request
    from .data import atomic_bytes,write_json
    root=Path(root or SECONDARY_ROOT)
    cache=Path(cache_dir or ROOT/'.drawbot/source-cache/schochastics'/WORLD_COMMIT)
    path=root/'openfootball_italy/2024-25/3-seriec_a.txt'
    outcomes=[]
    italy_url=f'https://raw.githubusercontent.com/openfootball/italy/{ITALY_COMMIT}/2024-25/3-seriec_a.txt'
    if path.exists():
        _verified(path)
        outcomes.append({'league':'IT3A','status':'cached'})
    else:
        with urllib.request.urlopen(italy_url,timeout=30) as response:content=response.read()
        # Parse in a temporary directory before saving a new retained artifact.
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            candidate=Path(temporary)/path.name;candidate.write_bytes(content)
            parse_serie_c_text(candidate)
        atomic_bytes(path,content)
        write_json(path.with_suffix('.manifest.json'),{'source_name':'openfootball/italy','source_commit':ITALY_COMMIT,
            'source_url':italy_url,'retrieved_at':datetime.now(timezone.utc).isoformat(),
            'sha256':hashlib.sha256(content).hexdigest(),'bytes':len(content),'artifact_kind':'original_source_bytes',
            'competition':'IT3A','group':'A','season':'2024-25','license':'CC0-1.0'})
        outcomes.append({'league':'IT3A','status':'downloaded'})
    missing=[]
    for league,country in COUNTRIES.items():
        path=root/'schochastics'/(country+'.csv')
        if path.exists():
            _verified(path);outcomes.append({'league':league,'status':'cached_unmapped_season_archive'})
        else:missing.append((league,country,path))
    if not missing:return {'outcomes':outcomes,'coverage':secondary_coverage(root)}
    try:
        import pyarrow
        import pyarrow.parquet as parquet
    except ImportError as exc:
        raise RuntimeError('Recreating country slices requires optional pyarrow==20.0.0; included archived slices work without it') from exc
    original=cache/'games.parquet'
    source_url=f'https://raw.githubusercontent.com/schochastics/football-data/{WORLD_COMMIT}/data/results/games.parquet'
    if original.exists():content=original.read_bytes()
    else:
        with urllib.request.urlopen(source_url,timeout=60) as response:content=response.read()
    if hashlib.sha256(content).hexdigest()!=WORLD_HASH:raise ValueError('Consolidated source checksum mismatch; no derived slices changed')
    if not original.exists():atomic_bytes(original,content)
    for league,country,path in missing:
        frame=parquet.read_table(original,filters=[('competition','=',country)]).to_pandas()
        content=frame.to_csv(index=False,lineterminator='\n').encode('utf-8')
        metadata={'source_name':'schochastics/football-data, by David Schoch','source_commit':WORLD_COMMIT,
            'source_url':source_url,'retrieved_at':datetime.now(timezone.utc).isoformat(),
            'original_source_sha256':WORLD_HASH,'original_source_bytes':original.stat().st_size,
            'sha256':hashlib.sha256(content).hexdigest(),'bytes':len(content),'artifact_kind':'derived_source_slice_NOT_original_raw',
            'extraction':{'predicate':f'competition == {country!r}','columns':'all original17fields','serializer':'pandas CSV UTF-8 LF, index=False','reader':'pyarrow'+pyarrow.__version__,'pandas_serializer_version':pd.__version__},
            'competition':league,'source_competition':country,'source_rows':len(frame),
            'minimum_date':str(frame.date.min()),'maximum_date':str(frame.date.max()),
            'license':'Open Data Commons Attribution License1.0','license_url':'https://opendatacommons.org/licenses/by/1-0/',
            'attribution':'David Schoch, schochastics/football-data; DrawBot selected country-specific rows and serialized them to CSV. No endorsement implied.',
            'season_metadata':None,'training_ready':False,
            'limitations':['No verified season or stage metadata; archived only, excluded from training','No odds timestamps or verified kickoff timezone']}
        # Parse before committing a derived artifact; no invention of missing scores.
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            candidate=Path(temporary)/path.name;candidate.write_bytes(content)
            parse_worldfootball_slice(candidate,league)
        atomic_bytes(path,content);write_json(path.with_suffix('.manifest.json'),metadata)
        outcomes.append({'league':league,'status':'extracted_unmapped_season_archive'})
    return {'outcomes':outcomes,'coverage':secondary_coverage(root)}
