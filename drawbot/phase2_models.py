"""Phase 2 causal football features and a fixed, small match-specific model budget.

Phase 1 code is reused for verified probability arithmetic and the joint Poisson
likelihood; its protected final-test labels are excluded from Poisson refits.
"""
from __future__ import annotations

from collections import defaultdict, deque
import math

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .leagues import LEAGUES
from .models import GoalModel, draw_probability, dc_probability

PROTECTED_START = pd.Timestamp('2024-07-01', tz='UTC')
PROTECTED_END = pd.Timestamp('2025-07-01', tz='UTC')
CANDIDATES = ('baseline', 'poisson', 'dixon_coles', 'pooled_logistic', 'interaction_logistic')
BASE_FEATURES = [
    'baseline', 'recent_league_draw_rate', 'poisson_probability',
    'lambda_home', 'lambda_away', 'goal_total', 'goal_gap', 'elo_gap',
    'home_attack', 'away_attack', 'home_defence', 'away_defence',
    'recent_home_attack', 'recent_away_attack', 'recent_home_defence', 'recent_away_defence',
    'recent_goal_gap', 'opponent_form_gap', 'home_venue_rate', 'away_venue_rate',
    'home_draw_rate', 'away_draw_rate', 'home_rest_days', 'away_rest_days',
    'rest_gap', 'home_congestion', 'away_congestion', 'log_experience',
] + ['league_' + league for league in LEAGUES]
INTERACTIONS = ['balance_low_scoring', 'defence_balance_low_scoring', 'attack_balance',
                'total_squared', 'goal_gap_squared', 'congested_balance']
FEATURES = BASE_FEATURES + INTERACTIONS


def protected_mask(dates):
    dates = pd.to_datetime(dates, utc=True)
    return (dates >= PROTECTED_START) & (dates < PROTECTED_END)


def prepare_matches(matches):
    if matches.empty:
        return pd.DataFrame(columns=['match_id','league','season','date','home','away','hg','ag']).astype({'date':'datetime64[ns, UTC]'})
    result = matches.copy()
    if 'training_eligible' in result.columns:
        result = result.loc[result.training_eligible.fillna(True).astype(bool)].copy()
        if result.empty:
            return pd.DataFrame(columns=['match_id','league','season','date','home','away','hg','ag']).astype({'date':'datetime64[ns, UTC]'})
    required = {'match_id','league','season','date','home','away','hg','ag'}
    if not required.issubset(result.columns): raise ValueError('Missing completed-match columns')
    if result[list(required)].isna().any().any(): raise ValueError('Missing completed-match values')
    if not set(result.league).issubset(LEAGUES): raise ValueError('Unsupported competition')
    if result.match_id.duplicated().any(): raise ValueError('Duplicate match identifiers')
    goals = result[['hg','ag']].to_numpy(float)
    if not np.isfinite(goals).all() or (goals < 0).any() or (goals != np.floor(goals)).any():
        raise ValueError('Scores must be finite nonnegative integers')
    if (result.home == result.away).any(): raise ValueError('A team cannot play itself')
    result['date'] = pd.to_datetime(result.date, utc=True).dt.normalize()
    if result.date.isna().any(): raise ValueError('Missing match date')
    return result.sort_values(['date','league','match_id']).reset_index(drop=True)


def _team_state():
    return {'n':0,'gf':0.,'ga':0.,'draw':0,'rn':0.,'rgf':0.,'rga':0.,'residual':0.,
            'home_n':0,'home_gf':0.,'away_n':0,'away_gf':0.,'elo':1500.,
            'decay_day':None,'last_match':None,'dates':deque()}


def _decay(state, day, keys, half_life):
    previous = state['decay_day']
    if previous is not None:
        factor = math.exp(-math.log(2) * (day - previous).days / half_life)
        for key in keys: state[key] *= factor
    state['decay_day'] = day


def build_phase2_features(matches, fixtures=None):
    """All source-date fixtures are predicted before that date's outcomes enter state.

    Counts/Elo/form from the protected prior test can be used causally for later
    fixtures. Goal likelihood fitting always excludes that protected period.
    """
    history = prepare_matches(matches)
    if fixtures is None:
        combined = history.copy(); combined['_fixture'] = False
    else:
        future = fixtures.copy()
        if future.empty: return pd.DataFrame()
        required = {'match_id','league','date','home','away'}
        if not required.issubset(future.columns) or future[list(required)].isna().any().any():
            raise ValueError('Missing fixture identity')
        if not set(future.league).issubset(LEAGUES): raise ValueError('Unsupported competition')
        if future.match_id.duplicated().any(): raise ValueError('Duplicate fixture identifiers')
        if (future.home == future.away).any(): raise ValueError('A team cannot play itself')
        future['date'] = pd.to_datetime(future.date, utc=True).dt.normalize()
        future['_fixture'] = True
        history['_fixture'] = False
        combined = pd.concat([history, future], ignore_index=True)
    if combined.empty: return pd.DataFrame()
    states = defaultdict(_team_state)
    leagues = defaultdict(lambda: {'n':0,'draw':0,'hg':0.,'ag':0.,'rn':0.,'rdraw':0.,'decay_day':None})
    models, model_month, records = {}, {}, []
    fitting_history = history.loc[~protected_mask(history.date)]
    for day, batch in combined.sort_values(['date','league','match_id']).groupby('date', sort=True):
        expectations = {}
        for league, group in batch.groupby('league', sort=True):
            month = (day.year,day.month)
            if model_month.get(league) != month:
                old = fitting_history.loc[(fitting_history.league == league) & (fitting_history.date < day)]
                models[league] = GoalModel().fit(old, day)
                model_month[league] = month
            ls = leagues[league]
            _decay(ls,day,['rn','rdraw'],365)
            league_scoring = (ls['hg']+ls['ag']+50)/(2*ls['n']+40)
            baseline = (ls['draw']+8.4)/(ls['n']+30)
            for _, row in group.iterrows():
                home,away = states[(league,row.home)],states[(league,row.away)]
                for state in (home,away):
                    _decay(state,day,['rn','rgf','rga','residual'],90)
                    while state['dates'] and state['dates'][0] < day-pd.Timedelta(days=14):
                        state['dates'].popleft()
                lh,la = models[league].expected(row.home,row.away)
                expectation = 1/(1+10**((away['elo']-home['elo']-60)/400))
                expectations[row.match_id] = expectation
                ha=(home['gf']+20*league_scoring)/(home['n']+20)
                aa=(away['gf']+20*league_scoring)/(away['n']+20)
                hd=(home['ga']+20*league_scoring)/(home['n']+20)
                ad=(away['ga']+20*league_scoring)/(away['n']+20)
                hra=(home['rgf']+10*ha)/(home['rn']+10)
                ara=(away['rgf']+10*aa)/(away['rn']+10)
                hrd=(home['rga']+10*hd)/(home['rn']+10)
                ard=(away['rga']+10*ad)/(away['rn']+10)
                rest_h=min(30,(day-home['last_match']).days) if home['last_match'] is not None else 7
                rest_a=min(30,(day-away['last_match']).days) if away['last_match'] is not None else 7
                gap,total=abs(lh-la),lh+la
                values=row.to_dict()
                values.update(
                    baseline=baseline,recent_league_draw_rate=(ls['rdraw']+8.4)/(ls['rn']+30),
                    poisson_probability=draw_probability(lh,la),dixon_coles_probability=dc_probability(lh,la),
                    lambda_home=lh,lambda_away=la,goal_total=total,goal_gap=gap,
                    elo_gap=abs(home['elo']+60-away['elo'])/400,
                    home_attack=ha,away_attack=aa,home_defence=hd,away_defence=ad,
                    recent_home_attack=hra,recent_away_attack=ara,recent_home_defence=hrd,recent_away_defence=ard,
                    recent_goal_gap=abs((hra-hrd)-(ara-ard)),
                    opponent_form_gap=abs(home['residual']/(home['rn']+10)-away['residual']/(away['rn']+10)),
                    home_venue_rate=(home['home_gf']+20*league_scoring)/(home['home_n']+20),
                    away_venue_rate=(away['away_gf']+20*league_scoring)/(away['away_n']+20),
                    home_draw_rate=(home['draw']+20*baseline)/(home['n']+20),
                    away_draw_rate=(away['draw']+20*baseline)/(away['n']+20),
                    home_rest_days=rest_h,away_rest_days=rest_a,rest_gap=abs(rest_h-rest_a),
                    home_congestion=len(home['dates']),away_congestion=len(away['dates']),
                    log_experience=math.log1p(min(home['n'],away['n'])),
                    balance_low_scoring=1/((1+gap)*(1+total)),
                    defence_balance_low_scoring=1/((1+abs(hd-ad))*(1+total)),
                    attack_balance=abs(ha-aa),total_squared=total*total,goal_gap_squared=gap*gap,
                    congested_balance=(len(home['dates'])+len(away['dates']))/(1+gap),
                    prior_league_matches=ls['n'],prior_home_matches=home['n'],prior_away_matches=away['n'],
                    prior_home_date=home['last_match'],prior_away_date=away['last_match'],
                    eligible=(ls['n']>=200 and min(home['n'],away['n'])>=5),
                    protected_period=bool(PROTECTED_START <= day < PROTECTED_END))
                values.update({'league_'+key:int(league==key) for key in LEAGUES})
                if not row['_fixture']: values['draw']=int(row.hg==row.ag)
                records.append(values)
        # Batch outcomes after every forecast on the date; no same-day result leakage.
        for _, row in batch.loc[~batch['_fixture'].astype(bool)].iterrows():
            league,hg,ag=row.league,int(row.hg),int(row.ag)
            ls=leagues[league]
            ls['n']+=1;ls['draw']+=int(hg==ag);ls['hg']+=hg;ls['ag']+=ag
            ls['rn']+=1;ls['rdraw']+=int(hg==ag)
            home,away=states[(league,row.home)],states[(league,row.away)]
            result=1. if hg>ag else .5 if hg==ag else 0.
            residual=result-expectations[row.match_id]
            home['elo']+=20*residual;away['elo']-=20*residual
            for state,gf,ga,adjustment in [(home,hg,ag,residual),(away,ag,hg,-residual)]:
                state['n']+=1;state['gf']+=gf;state['ga']+=ga;state['draw']+=int(hg==ag)
                state['rn']+=1;state['rgf']+=gf;state['rga']+=ga;state['residual']+=adjustment
                state['last_match']=day;state['dates'].append(day)
            home['home_n']+=1;home['home_gf']+=hg;away['away_n']+=1;away['away_gf']+=ag
    frame=pd.DataFrame(records)
    if fixtures is not None: return frame.loc[frame['_fixture'].astype(bool)].reset_index(drop=True)
    return frame.drop(columns='_fixture')


def fit_phase2_models(training):
    """Fit only unprotected eligible rows, with scaler fitted to this partition only."""
    if len(training) and protected_mask(training.date).any():
        raise ValueError('Protected Phase 1 final-test labels cannot fit Phase 2 classifiers')
    if len(training) and (pd.to_datetime(training.date,utc=True)>=pd.Timestamp('2023-07-01',tz='UTC')).any():
        raise ValueError('Classifier fitting must precede the frozen calibration/test process')
    if 'eligible' in training.columns:training=training.loc[training.eligible].copy()
    if 'training_eligible' in training.columns:training=training.loc[training.training_eligible.fillna(True).astype(bool)].copy()
    fitted={'classifiers':{},'trained_leagues':[],'training_n':len(training)}
    if training.empty or len(training)<500 or training.draw.nunique()<2:
        return fitted
    counts=training.groupby('league').size()
    fitted['trained_leagues']=sorted(counts[counts>=200].index)
    for name,columns,c in [('pooled_logistic',BASE_FEATURES,.3),('interaction_logistic',FEATURES,.1)]:
        model=make_pipeline(StandardScaler(),LogisticRegression(C=c,max_iter=1500,random_state=1729))
        model.fit(training[columns],training.draw.astype(int))
        fitted['classifiers'][name]=model
    return fitted


def phase2_probabilities(features,fitted):
    if features.empty:return {name:np.array([],dtype=float) for name in CANDIDATES}
    baseline=features.baseline.to_numpy(float)
    output={'baseline':baseline,'poisson':features.poisson_probability.to_numpy(float),
            'dixon_coles':features.dixon_coles_probability.to_numpy(float)}
    allowed=features.league.isin(fitted.get('trained_leagues',[])).to_numpy()
    for name,columns in [('pooled_logistic',BASE_FEATURES),('interaction_logistic',FEATURES)]:
        p=baseline.copy();model=fitted.get('classifiers',{}).get(name)
        if model is not None and allowed.any():p[allowed]=model.predict_proba(features.loc[allowed,columns])[:,1]
        output[name]=p
    return {name:np.clip(values,1e-6,1-1e-6) for name,values in output.items()}
