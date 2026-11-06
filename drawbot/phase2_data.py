"""Phase 2 dataset view: source precedence without editing Phase 1 inputs."""
from __future__ import annotations
from datetime import datetime,timezone
import json
from pathlib import Path

import pandas as pd
from .data import ROOT,load_matches,fixture_id,write_json
from .leagues import LEAGUES,require_league,SEASONS
from .primary_data import load_primary,primary_exclusions,canonical_primary_team
from .secondary_data import load_secondary_matches,secondary_coverage


def load_phase2_matches(raw_dir=None,report_dir=None,*,primary_index=None):
    root=Path(raw_dir or ROOT/'data/raw')
    legacy=load_matches(root)
    primary=load_primary(root/'phase2/football-data',index_snapshot=primary_index)
    secondary=load_secondary_matches(root/'phase2/secondary')
    frames=[];precedence=[]
    replacements=set(zip(primary.league,primary.season)) if len(primary) else set()
    if len(legacy):
        keep=[(r.league,r.season) not in replacements for r in legacy.itertuples()]
        frames.append(legacy.loc[keep].copy())
    if len(primary):frames.append(primary)
    if len(secondary):frames.append(secondary)
    if not frames:raise ValueError('No verified Phase 2 historical results available')
    records=[]
    for frame in frames:
        for row in frame.to_dict('records'):
            flag=row.get('training_eligible')
            row['training_eligible']=True if flag is None or pd.isna(flag) else bool(flag)
            records.append(row)
    matches=pd.DataFrame(records)
    matches['date']=pd.to_datetime(matches.date,utc=True)
    matches=matches.sort_values(['date','league','match_id']).reset_index(drop=True)
    if matches.match_id.duplicated().any():raise ValueError('Cross-source duplicate fixture; explicit source precedence required')
    for league,season in sorted(replacements):
        old=legacy.loc[(legacy.league==league)&(legacy.season==season)]
        fresh=primary.loc[(primary.league==league)&(primary.season==season)]
        precedence.append({'league':league,'season':season,'selected_source':'Football-Data.co.uk',
            'accepted_matches':len(fresh),'preserved_phase1_matches':len(old),
            'policy':'Replace whole competition-season in the derived view; original sources remain untouched'})
    if report_dir:
        report=Path(report_dir);report.mkdir(parents=True,exist_ok=True)
        other={r['league']:r for r in secondary_coverage(root/'phase2/secondary')}
        coverage=[]
        for league,meta in LEAGUES.items():
            part=matches.loc[matches.league==league]
            extra=other.get(league,{})
            primary_ready=league in ('IT2','FR2','EN2') and len(part)>0
            coverage.append({'league':league,'name':meta['name'],'completed_matches':len(part),
                'historical_archive_count':int(extra.get('completed_matches',0)) if not len(part) else 0,
                'training_ready':bool(primary_ready),'historical_season_verified':bool(len(part)),
                'forecast_ready':bool(primary_ready),'status': 'HISTORICAL_AND_RECENT_RESULTS' if primary_ready else extra.get('status','PENDING_SOURCE'),
                'seasons':sorted(part.season.dropna().unique()) if len(part) else [],
                'first_date':part.date.min().isoformat() if len(part) else extra.get('first_date'),
                'last_date':part.date.max().isoformat() if len(part) else extra.get('last_date'),
                'matches_with_draw_odds':int(part.odds_draw.notna().sum()) if len(part) else 0,
                'note':'Freshness, known teams and independent validation gates still apply to each forecast' if primary_ready else extra.get('note','No verified exact-competition source'),
                'source_name':'Football-Data.co.uk' if primary_ready and any(k[0]==league for k in replacements) else extra.get('source_name')})
        write_json(report/'coverage.json',coverage)
        write_json(report/'source_precedence.json',precedence)
        write_json(report/'data_exclusions.json',primary_exclusions(root/'phase2/football-data',index_snapshot=primary_index))
        matches.to_csv(report/'matches.csv',index=False)
    return matches


def read_phase2_fixtures(path,matches):
    """Manual verified fixtures: exact aliases, explicit season, aware kickoff."""
    items=pd.read_csv(path,keep_default_na=False)
    needed={'league','season','kickoff','home','away'}
    if not needed.issubset(items.columns):raise ValueError(f'Fixture CSV needs {sorted(needed)}')
    records=[]
    for item in items.to_dict('records'):
        league=item['league'];require_league(league)
        known=matches.loc[matches.league==league]
        if known.empty:raise ValueError(f'{league} pending verified training data')
        kickoff=datetime.fromisoformat(str(item['kickoff']).replace('Z','+00:00'))
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:raise ValueError('Kickoff must include an explicit timezone')
        kickoff=kickoff.astimezone(timezone.utc)
        bounds=SEASONS.get(str(item['season']))
        if bounds is None or not bounds['start']<=kickoff.date().isoformat()<bounds['end']:
            raise ValueError('Fixture falls outside explicit season metadata')
        home,away=canonical_primary_team(league,item['home']),canonical_primary_team(league,item['away'])
        teams=set(known.home)|set(known.away)
        if home.casefold()==away.casefold():raise ValueError('Identical fixture teams')
        if home not in teams or away not in teams:raise ValueError(f'Unknown or unmapped {league} team; verify source identity')
        records.append({**item,'home':home,'away':away,'kickoff':kickoff.isoformat(),
            'date':pd.Timestamp(kickoff).normalize(),'match_id':fixture_id(league,kickoff.isoformat(),home,away)})
    result=pd.DataFrame(records)
    if len(result) and result.match_id.duplicated().any():raise ValueError('Duplicate fixtures in import')
    return result


def snapshot_phase2_inputs(raw_dir,outdir,primary_index=None):
    """Keep the evaluated source pointers independent of later incremental refreshes."""
    import hashlib
    root=Path(raw_dir);report=Path(outdir)
    source=Path(primary_index) if primary_index else root/'phase2/football-data/index.json'
    index=json.loads(source.read_text(encoding='utf-8'))
    write_json(report/'primary_index_snapshot.json',index)
    write_json(report/'input_manifest.json',{'protocol_document':'docs/PHASE2_PROTOCOL.md',
        'protocol_sha256':hashlib.sha256((ROOT/'docs/PHASE2_PROTOCOL.md').read_bytes()).hexdigest(),
        'dataset_hash':json.loads((report/'evaluation.json').read_text(encoding='utf-8'))['dataset_hash'],
        'primary_index_snapshot':'primary_index_snapshot.json',
        'primary_index_sha256':hashlib.sha256((report/'primary_index_snapshot.json').read_bytes()).hexdigest(),
        'aliases_sha256':hashlib.sha256((ROOT/'data/team_aliases_phase2.json').read_bytes()).hexdigest(),
        'phase1_reference':'data/phase1_fingerprints.json',
        'note':'Immutable raw versions plus this index reproduce the evaluated dataset; later updates never replace this snapshot.'})
