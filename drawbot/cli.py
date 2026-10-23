"""Beginner-friendly local workflow. All commands use the independent project."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from .data import ROOT, acquire, load_matches, read_fixtures, utc_now, write_json
from .leagues import LEAGUES


def _parser():
    p=argparse.ArgumentParser(prog='drawbot',description='DrawBot: full-time draw probability research, no automatic betting.')
    p.add_argument('--raw-dir',type=Path,default=ROOT/'data/raw')
    p.add_argument('--reports',type=Path,default=ROOT/'reports')
    p.add_argument('--db',type=Path,default=ROOT/'.drawbot/history.sqlite')
    sub=p.add_subparsers(dest='command',required=True)
    fetch=sub.add_parser('acquire',help='Acquire/cache verified public historical sources; existing raw files stay unchanged')
    fetch.add_argument('--seasons',nargs='+',help='Explicit season IDs, e.g. 2024-25')
    fetch.add_argument('--refresh',action='store_true',help='Check latest public source (preserve old verified versions)')
    sub.add_parser('prepare',help='Validate cached sources; write coverage and exclusion reports')
    sub.add_parser('evaluate',help='Run the predeclared chronological model comparison and save a deployment artifact')
    sub.add_parser('train',help='Refit the previously selected model; does not reopen the final test')
    pred=sub.add_parser('predict',help='Predict real upcoming fixtures from CSV; save forecasts before kickoff')
    pred.add_argument('csv',type=Path,help='Columns league,season,kickoff,home,away; optional odds_draw,bookmaker,odds_timestamp')
    pred.add_argument('--output',type=Path,default=ROOT/'.drawbot/last_prediction_run.json')
    odds=sub.add_parser('odds',help='Record an observed draw price as a new immutable prediction revision')
    odds.add_argument('fixture_id');odds.add_argument('price',type=float)
    odds.add_argument('--bookmaker',required=True);odds.add_argument('--timestamp',required=True)
    result=sub.add_parser('result',help='Settle a saved prediction using a confirmed regulation-time result')
    result.add_argument('fixture_id');result.add_argument('--home-goals',type=int);result.add_argument('--away-goals',type=int)
    result.add_argument('--void',action='store_true')
    sub.add_parser('history',help='Show saved forecasts and revisions')
    sub.add_parser('performance',help='Summarize unique recorded research forecasts and hypothetical returns')
    sub.add_parser('teams',help='List exact verified team names for fixture CSV input')
    update=sub.add_parser('update',help='Refresh sources safely and settle completed saved fixtures')
    update.add_argument('--retrain',action='store_true',help='Refresh previously selected deployment model after source changes')
    serve=sub.add_parser('serve',help='Start the private local browser dashboard')
    serve.add_argument('--port',type=int,default=8765)
    serve.add_argument('--refresh-hours',type=float,default=0,help='Optional result/model refresh interval while running; 0 disables')
    return p


def _predict(args,matches):
    from .research import predict_fixtures
    from .storage import PredictionStore
    from .odds import rank_predictions,utc_timestamp
    fixtures=read_fixtures(args.csv,matches)
    generated=datetime.now(timezone.utc)
    if len(fixtures) and any(utc_timestamp(x)<=generated for x in fixtures.kickoff):
        raise ValueError('Only real upcoming fixtures can be recorded; kickoff must be after now')
    predictions=predict_fixtures(matches,fixtures,args.reports/'model.pkl') if len(fixtures) else []
    by_id={r['match_id']:r for r in fixtures.to_dict('records')}
    pending=[];withheld=[]
    # Validate the full import before writing any prediction into the ledger.
    for forecast in predictions:
        source=by_id[forecast['match_id']]
        if forecast['probability'] is None:
            withheld.append({**forecast,'kickoff':source['kickoff'],'reason':forecast['reliability']})
            continue
        odds=source.get('odds_draw')
        p={'fixture_id':forecast['match_id'],'league':forecast['league'],'season':source['season'],
           'home':forecast['home'],'away':forecast['away'],'kickoff':source['kickoff'],
           'generated_at':generated.isoformat(),'probability_generated_at':generated.isoformat(),
           'model_version':forecast['model_version'],'probability':forecast['probability'],
           'status':forecast['status'],'reliability':forecast['reliability'],
           'features':{**forecast['reasoning'],'reference':forecast['feature_reference']},
           'warnings':forecast.get('warnings',[])+['Research probabilities: empirical calibration only; no validated BET status.'],
           'reasoning':[f"Expected goals: {forecast['lambda_home']:.2f} home / {forecast['lambda_away']:.2f} away (Poisson diagnostic).",
                        f"Prior league draw baseline: {100*forecast['baseline']:.1f}%.",
                        'Team-strength diagnostics are supporting context; the selected model is '+forecast['model_version'].split('-')[-1]+'.',
                        'No verified injuries, lineups or competition-incentive features.'],
           'odds_draw':None if odds in (None,'') else odds,
           'bookmaker':source.get('bookmaker') or None,'odds_timestamp':source.get('odds_timestamp') or None}
        PredictionStore._validate(p)
        pending.append(p)
    store=PredictionStore(args.db)
    saved=[store.save(p) for p in pending]
    output={'generated_at':generated.isoformat(),'saved':len(saved),'withheld':withheld,
            'rankings':rank_predictions(saved),'note':'No BET recommendations; unavailable or stale history is withheld.'}
    write_json(args.output,output)
    return {'saved':len(saved),'withheld':len(withheld),'output':str(args.output),'rankings':output['rankings']}


def _settle_available(db,matches):
    from .storage import PredictionStore
    store=PredictionStore(db)
    results={r.match_id:r for r in matches.itertuples()}
    settled=0
    for forecast in store.list_predictions():
        if forecast['settlement_status']!='PENDING': continue
        result=results.get(forecast['fixture_id'])
        if result is None: continue
        # Date-only results are ingested conservatively on later dates, never today's live scores.
        if result.date.date()>=datetime.now(timezone.utc).date(): continue
        store.settle(forecast['fixture_id'],int(result.hg),int(result.ag));settled+=1
    return settled


def run_update(raw_dir,reports,db,retrain=False):
    outcomes=acquire(raw_dir,refresh=True)
    matches=load_matches(raw_dir,reports)
    if matches.empty:raise ValueError('No verified historical data after refresh')
    summary={'updated_at':utc_now(),'outcomes':outcomes,'settled':_settle_available(db,matches)}
    if retrain:
        from .research import refresh_artifact
        artifact=refresh_artifact(matches,Path(reports)/'model.pkl')
        summary['training']={k:v for k,v in artifact.items() if k!='models'}
    return summary


def main(argv=None):
    parser=_parser();args=parser.parse_args(argv)
    try:
        if args.command=='serve':
            from .dashboard import serve
            if args.refresh_hours<0 or not __import__('math').isfinite(args.refresh_hours):
                raise ValueError('Refresh interval must be finite and nonnegative')
            stop=None
            if args.refresh_hours:
                import threading
                stop=threading.Event()
                def scheduler():
                    while not stop.is_set():
                        try:
                            summary=run_update(args.raw_dir,args.reports,args.db,retrain=True)
                            write_json(ROOT/'.drawbot/last_update.json',summary)
                        except Exception as exc:
                            write_json(ROOT/'.drawbot/last_update.json',{'updated_at':utc_now(),'error':str(exc),'note':'Previous verified data retained; inspect update error'})
                        if stop.wait(args.refresh_hours*3600): break
                threading.Thread(target=scheduler,name='drawbot-refresh',daemon=True).start()
            try: serve(args.db,port=args.port)
            finally:
                if stop:stop.set()
            return 0
        if args.command in ('odds','result','history','performance'):
            from .storage import PredictionStore
            store=PredictionStore(args.db)
            if args.command=='odds': output=store.add_odds(args.fixture_id,args.price,args.bookmaker,args.timestamp)
            elif args.command=='result':
                output=store.settle(args.fixture_id,args.home_goals,args.away_goals,'VOID' if args.void else 'SETTLED')
            elif args.command=='history':output=store.list_predictions(latest=False)
            else:output=store.performance()
        elif args.command=='acquire':
            outcomes=acquire(args.raw_dir,args.seasons,args.refresh)
            # Source gaps are reported; success requires some usable cache, not every absent archive.
            matches=load_matches(args.raw_dir,args.reports)
            if matches.empty:raise ValueError('No verified completed matches available; inspect data/acquisition.json')
            output={'outcomes':outcomes,'usable_matches':len(matches),'note':'See coverage.json; missing sources remain pending.'}
        else:
            if args.command=='update':
                output=run_update(args.raw_dir,args.reports,args.db,args.retrain)
                write_json(ROOT/'.drawbot/last_update.json',output)
                print(json.dumps(output,ensure_ascii=False,indent=2,default=str,allow_nan=False))
                return 0
            matches=load_matches(args.raw_dir,args.reports)
            if matches.empty:raise ValueError('No verified historical data. Run acquire or inspect source access errors.')
            if args.command=='prepare':output={'matches':len(matches),'coverage':str(args.reports/'coverage.json')}
            elif args.command=='evaluate':
                from .research import run_research
                output=run_research(matches,args.reports)
                from .market_report import generate_market_report
                generate_market_report(args.reports/'historical_predictions.csv',args.reports/'market_diagnostics.json')
            elif args.command=='train':
                from .research import refresh_artifact
                artifact=refresh_artifact(matches,args.reports/'model.pkl')
                output={k:v for k,v in artifact.items() if k!='models'}
            elif args.command=='predict':output=_predict(args,matches)
            elif args.command=='teams':
                output={lg:sorted(set(part.home)|set(part.away)) for lg,part in matches.groupby('league')}
        print(json.dumps(output,ensure_ascii=False,indent=2,default=str,allow_nan=False))
        return 0
    except (ValueError,FileNotFoundError,KeyError,RuntimeError,OSError) as exc:
        print(f'DrawBot: {exc}',file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
