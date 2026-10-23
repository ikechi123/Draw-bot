"""Small, deterministic probability models and strictly pre-day football features."""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import i0e
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

PRIMARY_LEAGUES = ('EN2', 'FR2', 'IT2')
FEATURES = ['baseline', 'lambda_home', 'lambda_away', 'goal_total', 'goal_gap',
            'elo_gap', 'home_attack', 'away_attack', 'home_defence', 'away_defence',
            'recent_goal_gap', 'home_venue_rate', 'away_venue_rate', 'log_experience',
            'league_EN2', 'league_FR2', 'league_IT2']
CANDIDATES = ('baseline', 'poisson', 'dixon_coles', 'pooled_logistic', 'league_logistic')


def draw_probability(home: float, away: float) -> float:
    """Exact Poisson diagonal sum, including its infinite score tail."""
    if not math.isfinite(home + away) or home < 0 or away < 0:
        raise ValueError('Expected goals must be finite and nonnegative')
    return float(math.exp(-(math.sqrt(home) - math.sqrt(away)) ** 2) * i0e(2 * math.sqrt(home * away)))


def score_breakdown(home: float, away: float) -> dict:
    p = draw_probability(home, away)
    terms = [math.exp(-home-away) * (home*away)**k / math.factorial(k)**2 for k in range(3)]
    return {'0-0': terms[0], '1-1': terms[1], '2-2': terms[2], 'other_draws': max(0., p-sum(terms))}


def dc_probability(home: float, away: float, rho: float = -.05) -> float:
    independent = draw_probability(home, away)
    if not math.isfinite(rho):
        raise ValueError('Dixon-Coles rho must be finite')
    if min(1-home*away*rho, 1+home*rho, 1+away*rho, 1-rho) < 0:
        raise ValueError('Dixon-Coles adjustment yields negative cell probability')
    return float(independent - 2*rho*home*away*math.exp(-home-away))


class GoalModel:
    """Time-weighted, ridge-regularized team attack/defence Poisson GLM."""
    def fit(self, history: pd.DataFrame, cutoff) -> 'GoalModel':
        cutoff = pd.Timestamp(cutoff)
        h = history.loc[history.date.lt(cutoff) & history.date.ge(cutoff-pd.Timedelta(days=1461))]
        self.teams = sorted(set(h.home) | set(h.away))
        self.index = {t: i for i, t in enumerate(self.teams)}
        self.params = np.zeros(2*len(self.teams))
        if h.empty:
            self.mu_home, self.mu_away = 1.4, 1.1
            return self
        age = (cutoff-h.date).dt.total_seconds().to_numpy()/86400
        w = np.exp(-np.log(2)*age/365)
        gh, ga = h.hg.to_numpy(float), h.ag.to_numpy(float)
        self.mu_home = max(.2, float(np.average(gh, weights=w)))
        self.mu_away = max(.2, float(np.average(ga, weights=w)))
        n = len(self.teams)
        hi = h.home.map(self.index).to_numpy(int)
        ai = h.away.map(self.index).to_numpy(int)
        def objective(p):
            eh = math.log(self.mu_home) + p[hi] + p[n+ai]
            ea = math.log(self.mu_away) + p[ai] + p[n+hi]
            lh, la = np.exp(eh), np.exp(ea)
            loss = np.sum(w*(lh-gh*eh+la-ga*ea)) + 10*np.sum(p*p)
            dh, da = w*(lh-gh), w*(la-ga)
            grad = np.r_[np.bincount(hi, dh, minlength=n)+np.bincount(ai, da, minlength=n),
                         np.bincount(ai, dh, minlength=n)+np.bincount(hi, da, minlength=n)] + 20*p
            return loss, grad
        fit = minimize(objective, self.params, jac=True, method='L-BFGS-B',
                       bounds=[(-1.5, 1.5)]*(2*n), options={'maxiter': 100, 'ftol': 1e-8})
        if not fit.success or not np.isfinite(fit.fun):
            raise RuntimeError(f'Poisson fit failed: {fit.message}')
        self.params = fit.x
        return self

    def expected(self, home: str, away: str) -> tuple[float, float]:
        n = len(self.teams)
        def a(t): return self.params[self.index[t]] if t in self.index else 0.
        def d(t): return self.params[n+self.index[t]] if t in self.index else 0.
        return (float(np.clip(self.mu_home*math.exp(a(home)+d(away)), .1, 5)),
                float(np.clip(self.mu_away*math.exp(a(away)+d(home)), .1, 5)))


def _empty_state():
    return {'n': 0, 'gf': 0., 'ga': 0., 'recent_n': 0., 'recent_gf': 0., 'recent_ga': 0.,
            'last': None, 'home_n': 0, 'home_gf': 0., 'away_n': 0, 'away_gf': 0., 'elo': 1500.}


def _decay(s, date):
    if s['last'] is not None:
        q = math.exp(-math.log(2)*(date-s['last']).days/90)
        for k in ['recent_n', 'recent_gf', 'recent_ga']: s[k] *= q
    s['last'] = date


def _prepare(matches):
    m = matches.copy()
    if m.empty:
        return pd.DataFrame(columns=['match_id','league','season','date','home','away','hg','ag']).astype({'date':'datetime64[ns, UTC]'})
    required = {'match_id','league','date','home','away','hg','ag'}
    if not required.issubset(m.columns):
        raise ValueError('Completed match table is missing required columns')
    if m[list(required)].isna().any().any():
        raise ValueError('Completed match table contains missing required values')
    goals=m[['hg','ag']].to_numpy(float)
    if not np.isfinite(goals).all() or (goals<0).any() or (goals!=np.floor(goals)).any():
        raise ValueError('Completed goals must be nonnegative integers')
    if (m.home==m.away).any():
        raise ValueError('A team cannot play itself')
    m['date'] = pd.to_datetime(m.date, utc=True).dt.normalize()
    if not set(m.league).issubset(PRIMARY_LEAGUES):
        raise ValueError('Training contains unsupported or unverified league')
    if m.match_id.duplicated().any(): raise ValueError('Duplicate match identifiers')
    return m.sort_values(['date', 'league', 'match_id']).reset_index(drop=True)


def build_features(matches: pd.DataFrame, fixtures: pd.DataFrame | None = None) -> pd.DataFrame:
    """Features for history or future fixtures; no outcome from the same day is visible.

    Poisson is refitted on the first observed day of each league/month, before
    processing that day. Historical dates are day precision, never false kickoff UTC.
    """
    m = _prepare(matches)
    if fixtures is not None:
        f = fixtures.copy()
        if f.empty: return pd.DataFrame()
        f['date'] = pd.to_datetime(f.date, utc=True).dt.normalize()
        if not set(f.league).issubset(PRIMARY_LEAGUES): raise ValueError('Unsupported league')
        if f.match_id.duplicated().any(): raise ValueError('Duplicate fixture identifiers')
        if f[['match_id','league','date','home','away']].isna().any().any(): raise ValueError('Missing fixture identity')
        if (f.home==f.away).any(): raise ValueError('A team cannot play itself')
        f['_fixture'] = True
        m['_fixture'] = False
        combined = pd.concat([m, f], ignore_index=True)
    else:
        combined = m.copy()
        combined['_fixture'] = False
    if combined.empty: return pd.DataFrame()
    states = defaultdict(_empty_state)
    leagues = defaultdict(lambda: {'n': 0, 'draw': 0, 'hg': 0., 'ag': 0.})
    goal_models, goal_month, records = {}, {}, []
    for day, batch in combined.sort_values(['date','league','match_id']).groupby('date', sort=True):
        for lg, part in batch.groupby('league'):
            month = (day.year, day.month)
            if goal_month.get(lg) != month:
                history = m.loc[(m.league == lg) & m.date.lt(day)]
                goal_models[lg] = GoalModel().fit(history, day)
                goal_month[lg] = month
            league = leagues[lg]
            league_gf = (league['hg']+league['ag']+50)/(2*league['n']+40)
            for _, r in part.iterrows():
                hs, aws = states[(lg,r.home)], states[(lg,r.away)]
                _decay(hs, day); _decay(aws, day)
                lh, la = goal_models[lg].expected(r.home, r.away)
                baseline = (league['draw']+8.4)/(league['n']+30)
                attack_h = (hs['gf']+20*league_gf)/(hs['n']+20)
                attack_a = (aws['gf']+20*league_gf)/(aws['n']+20)
                defence_h = (hs['ga']+20*league_gf)/(hs['n']+20)
                defence_a = (aws['ga']+20*league_gf)/(aws['n']+20)
                recent_h = (hs['recent_gf']-hs['recent_ga'])/(hs['recent_n']+10)
                recent_a = (aws['recent_gf']-aws['recent_ga'])/(aws['recent_n']+10)
                row = r.to_dict()
                row.update(baseline=baseline, lambda_home=lh, lambda_away=la,
                    poisson_probability=draw_probability(lh,la), dixon_coles_probability=dc_probability(lh,la),
                    goal_total=lh+la, goal_gap=abs(lh-la), elo_gap=abs(hs['elo']+60-aws['elo'])/400,
                    home_attack=attack_h, away_attack=attack_a, home_defence=defence_h, away_defence=defence_a,
                    recent_goal_gap=abs(recent_h-recent_a), home_venue_rate=(hs['home_gf']+20*league_gf)/(hs['home_n']+20),
                    away_venue_rate=(aws['away_gf']+20*league_gf)/(aws['away_n']+20),
                    log_experience=math.log1p(min(hs['n'],aws['n'])), prior_league_matches=league['n'],
                    prior_home_matches=hs['n'], prior_away_matches=aws['n'],
                    eligible=(league['n']>=200 and min(hs['n'],aws['n'])>=5))
                row.update({f'league_{x}': int(lg==x) for x in PRIMARY_LEAGUES})
                if not r['_fixture']: row['draw'] = int(r.hg==r.ag)
                records.append(row)
        # Deliberately update every league/team only after the entire date's forecasts.
        for _, r in batch.loc[~batch['_fixture'].astype(bool)].iterrows():
            lg, hg, ag = r.league, int(r.hg), int(r.ag)
            league = leagues[lg]
            league['n']+=1; league['draw']+=int(hg==ag); league['hg']+=hg; league['ag']+=ag
            hs, aws = states[(lg,r.home)], states[(lg,r.away)]
            expectation = 1/(1+10**((aws['elo']-hs['elo']-60)/400))
            result = 1. if hg>ag else .5 if hg==ag else 0.
            delta = 20*(result-expectation)
            hs['elo']+=delta; aws['elo']-=delta
            for s,gf,ga in [(hs,hg,ag),(aws,ag,hg)]:
                s['n']+=1; s['gf']+=gf; s['ga']+=ga
                s['recent_n']+=1; s['recent_gf']+=gf; s['recent_ga']+=ga
            hs['home_n']+=1; hs['home_gf']+=hg; aws['away_n']+=1; aws['away_gf']+=ag
    result = pd.DataFrame(records)
    return result.loc[result['_fixture'].astype(bool)].reset_index(drop=True) if fixtures is not None else result.drop(columns='_fixture')


def fit_classifier(features: pd.DataFrame):
    if len(features)<100 or features.draw.nunique()<2: return None
    model = make_pipeline(StandardScaler(), LogisticRegression(C=1., max_iter=1000, random_state=1729))
    model.fit(features[FEATURES], features.draw.astype(int))
    return model


def fit_candidates(training: pd.DataFrame) -> dict:
    return {'pooled_logistic': fit_classifier(training),
            'league_logistic': {lg: fit_classifier(training.loc[training.league==lg]) for lg in PRIMARY_LEAGUES}}


def candidate_predictions(features: pd.DataFrame, fitted: dict) -> dict:
    if features.empty:
        return {name: np.array([],dtype=float) for name in CANDIDATES}
    out = {'baseline': features.baseline.to_numpy(), 'poisson': features.poisson_probability.to_numpy(),
           'dixon_coles': features.dixon_coles_probability.to_numpy()}
    pooled = fitted['pooled_logistic']
    out['pooled_logistic'] = pooled.predict_proba(features[FEATURES])[:,1] if pooled is not None else out['baseline'].copy()
    probabilities = out['baseline'].copy()
    for lg, classifier in fitted['league_logistic'].items():
        mask = features.league.eq(lg).to_numpy()
        if classifier is not None and mask.any(): probabilities[mask] = classifier.predict_proba(features.loc[mask,FEATURES])[:,1]
    out['league_logistic'] = probabilities
    return {k: np.clip(v, 1e-6, 1-1e-6) for k,v in out.items()}


def dataset_hash(matches: pd.DataFrame) -> str:
    canonical = matches.sort_values('match_id')[['match_id','league','season','date','home','away','hg','ag']].astype(str).to_csv(index=False)
    return hashlib.sha256(canonical.encode()).hexdigest()
