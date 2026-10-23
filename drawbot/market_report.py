"""Bookmaker diagnostics for recorded research forecasts, never an executable strategy.

Closing-price arithmetic is explicitly counterfactual when quote/prediction
availability timestamps are absent. It cannot justify a betting recommendation,
change the already selected model, or establish attainable historical returns.
"""
from __future__ import annotations

from pathlib import Path
import hashlib

import numpy as np
import pandas as pd

from .data import write_json
from .research import probability_metrics

REQUIRED = {'match_id','period','league','season','date','draw','probability',
            'odds_home','odds_draw','odds_away','odds_kind'}
PERIODS = ('validation','final_test')
RANGES = ((1.,2.5),(2.5,3.),(3.,3.5),(3.5,4.),(4.,float('inf')))


def _validated(frame):
    missing=REQUIRED-set(frame.columns)
    if missing: raise ValueError(f'Missing historical prediction fields: {sorted(missing)}')
    frame=frame.copy()
    if not set(frame.period).issubset(PERIODS):
        raise ValueError('Market diagnostics accept validation/final_test forecasts only')
    if not set(frame.league).issubset({'EN2','FR2','IT2'}):
        raise ValueError('Unsupported or unverified league in historical predictions')
    if frame[['match_id','date','league','season']].isna().any().any():
        raise ValueError('Missing fixture identity or date')
    frame['date']=pd.to_datetime(frame.date,utc=True,errors='raise').dt.normalize()
    frame['probability']=pd.to_numeric(frame.probability,errors='raise')
    frame['draw']=pd.to_numeric(frame.draw,errors='raise')
    probability_metrics(frame.draw,frame.probability)
    identities=['period','match_id']
    duplicated=frame.duplicated(identities,keep=False)
    relevant=sorted(REQUIRED)+[c for c in ('hg','ag','home','away','model') if c in frame]
    for _,part in frame.loc[duplicated].groupby(identities):
        if len(part[relevant].drop_duplicates())!=1:
            raise ValueError('Conflicting duplicate historical fixture forecasts')
    removed=int(frame.duplicated(identities).sum())
    frame=frame.drop_duplicates(identities).sort_values(['date','match_id']).reset_index(drop=True)
    if frame.match_id.duplicated().any():
        raise ValueError('A fixture appears in more than one evaluation period')
    for column in ('odds_home','odds_draw','odds_away'):
        frame[column]=pd.to_numeric(frame[column],errors='coerce')
    return frame,removed


def _losing_streak_bounds(frame):
    """Bounds over within-date orderings; unknown kickoff order is not invented."""
    if frame.empty: return None
    days=[(int(part.draw.sum()),len(part)-int(part.draw.sum())) for _,part in frame.groupby('date')]
    trailing=maximum=0
    for wins,losses in days:
        maximum=max(maximum,trailing+losses)
        trailing=losses if wins else trailing+losses
    def feasible(limit):
        trail=0
        for wins,losses in days:
            if not wins:
                trail+=losses
                if trail>limit:return False
            else:
                if losses>limit-trail+limit*wins:return False
                trail=max(0,losses-(limit-trail+limit*(wins-1)))
        return True
    low,high=0,len(frame)
    while low<high:
        middle=(low+high)//2
        if feasible(middle):high=middle
        else:low=middle+1
    return [low,maximum]


def _paper_statistics(priced, repetitions=200):
    selected=priced.loc[priced.expected_return.gt(0)].copy()
    n=len(selected)
    result={'priced_matches':len(priced),'selected_matches':n,'selection_rule':'estimated probability * closing draw odds - 1 > 0; threshold fixed at zero',
            'selection_frequency':n/len(priced) if len(priced) else None,'void_count':0,
            'draws':int(selected.draw.sum()) if n else 0,
            'draw_hit_rate':float(selected.draw.mean()) if n else None,
            'mean_probability':float(selected.probability.mean()) if n else None,
            'mean_draw_odds':float(selected.odds_draw.mean()) if n else None,
            'flat_stake_profit_loss':None,'yield':None,'maximum_date_batch_drawdown':None,
            'longest_losing_streak':None,'longest_losing_streak_bounds':None,'yield_date_block_95':None,
            'uncertainty_method':f'Whole UTC-date bootstrap; {repetitions} resamples; seed 1729; sampling variation only',
            'timing_warning':'No within-day ordering is assumed. Drawdown settles whole dates; losing-streak bounds cover possible within-date orders.'}
    if not n:return result
    selected['paper_profit']=np.where(selected.draw.eq(1),selected.odds_draw-1.,-1.)
    daily=selected.groupby('date').paper_profit.agg(['sum','count'])
    profits=daily['sum'].to_numpy(float);counts=daily['count'].to_numpy(int)
    path=np.r_[0.,np.cumsum(profits)]
    rng=np.random.default_rng(1729)
    sampled=rng.integers(0,len(daily),size=(repetitions,len(daily)))
    yields=profits[sampled].sum(axis=1)/counts[sampled].sum(axis=1)
    result.update(flat_stake_profit_loss=float(selected.paper_profit.sum()),
                  yield_=float(selected.paper_profit.mean()),
                  maximum_date_batch_drawdown=float(np.max(np.maximum.accumulate(path)-path)),
                  longest_losing_streak_bounds=_losing_streak_bounds(selected),
                  yield_date_block_95=[float(x) for x in np.quantile(yields,[.025,.975])])
    result['yield']=result.pop('yield_')
    return result


def _period_report(frame):
    odds=frame[['odds_home','odds_draw','odds_away']]
    good=odds.notna().all(axis=1)&np.isfinite(odds).all(axis=1)&odds.gt(1).all(axis=1)
    priced=frame.loc[good].copy()
    missing=odds.isna().any(axis=1)
    report={'forecasts':len(frame),'valid_complete_1x2_prices':len(priced),
            'missing_or_non_numeric_triplets':int(missing.sum()),
            'invalid_finite_or_decimal_triplets':int((~good&~missing).sum()),
            'execution_eligible_count':0,'executable_profit_loss':None,'executable_yield':None,
            'execution_reason':'Historical forecasts have no verified quote/prediction availability timeline; all execution claims are withheld.',
            'model_on_identical_priced_matches':None,'margin_adjusted_market_on_identical_matches':None,
            'mean_overround':None,'paper_closing_scenario':None}
    if priced.empty:return report
    implied=1./priced[['odds_home','odds_draw','odds_away']]
    fair_draw=implied.odds_draw/implied.sum(axis=1)
    report['model_on_identical_priced_matches']=probability_metrics(priced.draw,priced.probability)
    report['margin_adjusted_market_on_identical_matches']=probability_metrics(priced.draw,fair_draw)
    report['mean_overround']=float((implied.sum(axis=1)-1.).mean())
    report['unknown_quote_timestamp_count']=int(priced.get('odds_timestamp',pd.Series(index=priced.index,dtype=object)).isna().sum())
    closing=priced.loc[priced.odds_kind.eq('closing_snapshot_timestamp_unknown')].copy()
    closing['expected_return']=closing.probability*closing.odds_draw-1.
    scenario=_paper_statistics(closing)
    scenario['classification']='Counterfactual recorded-closing-price arithmetic; not an executable backtest or actual betting result'
    scenario['by_league']={str(k):_paper_statistics(p) for k,p in closing.groupby('league')}
    scenario['by_season']={str(k):_paper_statistics(p) for k,p in closing.groupby('season')}
    scenario['by_odds_range']={f'[{lower:g},{upper:g})':_paper_statistics(closing.loc[closing.odds_draw.ge(lower)&closing.odds_draw.lt(upper)]) for lower,upper in RANGES}
    scenario['exclusions']={'complete_valid_prices_not_explicitly_closing':len(priced)-len(closing),
                            'nonpositive_expected_return':int(closing.expected_return.le(0).sum()),
                            'missing_or_invalid_complete_prices':len(frame)-len(priced)}
    report['paper_closing_scenario']=scenario
    return report


def generate_market_report(predictions_path, output_path):
    """Diagnose fixed recorded forecasts; does not fit, select or alter any model."""
    predictions_path=Path(predictions_path)
    raw=predictions_path.read_bytes()
    frame,duplicates=_validated(pd.read_csv(predictions_path))
    report={'format':1,'source_predictions_sha256':hashlib.sha256(raw).hexdigest(),
            'purpose':'Bookmaker diagnostics only; no model selection, calibration or final-test tuning',
            'duplicate_fixture_rows_removed':duplicates,
            'odds_timing':'Recorded closing fields have unknown collection timestamps. They are never treated as early or live prices.',
            'uncertainty_limitations':'Date-block intervals omit model, source, price-availability and cross-date dependence uncertainty.',
            'periods':{period:_period_report(frame.loc[frame.period.eq(period)]) for period in PERIODS}}
    write_json(output_path,report)
    return report
