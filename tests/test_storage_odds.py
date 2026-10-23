"""Synthetic unit fixtures isolate arithmetic, ledger rules, and settlement."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import math
import sqlite3

import pytest

from drawbot.odds import (decimal_odds, metrics, market_probabilities, utc_timestamp,
                         price_is_fresh, forecast_is_fresh, rank_predictions)
from drawbot.storage import PredictionStore
import drawbot.storage as storage_module

NOW = datetime(2026, 10, 23, 12, tzinfo=timezone.utc)


class Clock(datetime):
    current = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)


@pytest.fixture
def store(tmp_path, monkeypatch):
    Clock.current = NOW
    monkeypatch.setattr(storage_module, 'datetime', Clock)
    return PredictionStore(tmp_path/'private.sqlite')


def prediction(**changes):
    p = dict(fixture_id='unit-fixture-1', league='EN2', season='2026-27', home='Unit Home', away='Unit Away',
             kickoff=(NOW+timedelta(days=2)).isoformat(), generated_at=(NOW-timedelta(minutes=5)).isoformat(),
             model_version='unit-model', probability=.35, status='RESEARCH', reliability='research',
             bookmaker='Unit bookmaker', odds_draw=3.2, odds_timestamp=(NOW-timedelta(minutes=10)).isoformat(),
             features={'baseline':.28})
    p.update(changes)
    return p


@pytest.mark.parametrize('value',[None,'',True,False,1,0,-1,float('nan'),float('inf'),'-inf','nonsense'])
def test_invalid_decimal_odds_rejected(value):
    with pytest.raises(ValueError):
        decimal_odds(value)


def test_decimal_metrics_and_market_margin():
    assert decimal_odds('3.5') == 3.5
    m = metrics(.3, 4)
    assert m['break_even_probability'] == .25
    assert m['edge'] == pytest.approx(.05)
    assert m['expected_return'] == pytest.approx(.2)
    market = market_probabilities(2, 3, 4)
    assert sum(market[k] for k in ['home','draw','away']) == pytest.approx(1)
    assert market['overround'] == pytest.approx(1/2+1/3+1/4-1)
    assert market['draw'] != 1/3


@pytest.mark.parametrize('value',[True,-.1,1.1,float('nan'),float('inf')])
def test_probability_bounds(value):
    with pytest.raises(ValueError):
        metrics(value,3)


def test_probability_endpoints():
    assert metrics(0,3)['expected_return'] == -1
    assert metrics(1,3)['expected_return'] == 2


def test_explicit_timezone_required():
    with pytest.raises(ValueError):
        utc_timestamp('2026-10-23T12:00:00')
    assert utc_timestamp('2026-10-23T13:00:00+01:00') == NOW


def test_price_freshness_and_timestamp_boundaries():
    p = prediction()
    assert price_is_fresh(p,NOW)
    assert not price_is_fresh({**p,'odds_timestamp':(NOW-timedelta(hours=25)).isoformat()},NOW)
    assert not price_is_fresh({**p,'odds_timestamp':(NOW+timedelta(hours=1)).isoformat()},NOW)
    assert not price_is_fresh({**p,'bookmaker':' '},NOW)
    assert not price_is_fresh({**p,'odds_timestamp':None},NOW)


def test_separate_probability_and_value_rankings():
    high = prediction(fixture_id='high',probability=.4,odds_draw=2)
    valuable = prediction(fixture_id='valuable',probability=.3,odds_draw=4)
    no_odds = prediction(fixture_id='no-odds',probability=.38,odds_draw=None)
    r = rank_predictions([valuable,high,no_odds],NOW)
    assert [p['fixture_id'] for p in r['most_likely_draws']] == ['high','no-odds','valuable']
    assert [p['fixture_id'] for p in r['best_estimated_value']] == ['valuable']
    assert no_odds.get('expected_return') is None  # input unchanged


@pytest.mark.parametrize('changes',[{'status':'PASS'},{'reliability':'stale'},{'withhold':True},
                                    {'odds_timestamp':(NOW-timedelta(days=2)).isoformat()},
                                    {'probability_generated_at':(NOW-timedelta(days=2)).isoformat()}])
def test_value_ranking_can_be_empty(changes):
    r = rank_predictions([prediction(**changes)],NOW)
    assert len(r['most_likely_draws']) == 1
    assert not r['best_estimated_value']


def test_settled_and_started_matches_excluded_from_rankings():
    r = rank_predictions([prediction(settlement_status='VOID'),prediction(kickoff=NOW.isoformat())],NOW)
    assert not r['most_likely_draws']
    assert rank_predictions([],NOW) == {'most_likely_draws':[],'best_estimated_value':[]}


def test_save_is_idempotent_but_forecast_revisions_are_preserved(store):
    p = prediction()
    first = store.save(p)
    again = store.save(p)
    assert first['id'] == again['id']
    revised = store.save({**p,'generated_at':NOW.isoformat(),'probability':.36})
    assert revised['revision'] == 2
    assert len(store.list_predictions()) == 1
    history = store.list_predictions(latest=False)
    assert [h['probability'] for h in history] == [.35,.36]
    assert history[0]['features'] == {'baseline':.28}


def test_fixture_id_cannot_change_identity(store):
    p=prediction()
    store.save(p)
    for key,value in [('home','Different'),('away','Different'),('league','FR2'),
                      ('kickoff',(NOW+timedelta(days=3)).isoformat())]:
        with pytest.raises(ValueError,match='different fixture'):
            store.save({**p,key:value,'generated_at':NOW.isoformat()})


def test_out_of_order_and_future_generation_rejected(store):
    p = prediction()
    store.save(p)
    with pytest.raises(ValueError,match='generation order'):
        store.save({**p,'generated_at':(NOW-timedelta(hours=1)).isoformat(),
                    'odds_timestamp':(NOW-timedelta(hours=2)).isoformat(),'probability':.4})
    with pytest.raises(ValueError,match='future'):
        store.save({**p,'generated_at':(NOW+timedelta(minutes=1)).isoformat()})


@pytest.mark.parametrize('changes',[{'status':'BET'},{'league':'IR1'},{'league':'UNKNOWN'},
                                    {'probability':float('nan')},{'probability':True},
                                    {'home':' Unit Away '},{'kickoff':'2026-10-25T12:00:00'},
                                    {'generated_at':(NOW+timedelta(days=2)).isoformat()},
                                    {'bookmaker':' '},{'bookmaker':None},{'odds_timestamp':None},
                                    {'odds_timestamp':NOW.isoformat()},
                                    {'probability_generated_at':NOW.isoformat()}])
def test_invalid_forecast_rejected(store,changes):
    with pytest.raises(ValueError):
        store.save(prediction(**changes))


def test_no_odds_is_supported(store):
    p=store.save(prediction(odds_draw=None,bookmaker=None,odds_timestamp=None))
    assert p['expected_return'] is None
    assert store.performance()['priced_settled'] == 0


def test_new_postkickoff_forecast_or_revision_rejected(store):
    store.save(prediction())
    Clock.current = NOW+timedelta(days=3)
    with pytest.raises(ValueError,match='before kickoff'):
        store.save(prediction(probability=.4))
    with pytest.raises(ValueError,match='before kickoff'):
        store.save(prediction(fixture_id='late'))


def test_manual_odds_revision_does_not_refresh_model_probability_age(store):
    old = prediction(generated_at=(NOW-timedelta(days=2)).isoformat(),odds_draw=None)
    original = store.save(old)
    revised = store.add_odds(original['fixture_id'],4,'Actual manual bookmaker',(NOW-timedelta(minutes=1)).isoformat())
    assert revised['revision'] == 2
    assert revised['probability'] == original['probability']
    assert revised['probability_generated_at'] == original['generated_at']
    assert price_is_fresh(revised,NOW)
    assert not forecast_is_fresh(revised,NOW)
    assert not rank_predictions([revised],NOW)['best_estimated_value']
    assert len(store.list_predictions(latest=False)) == 2


def test_manual_odds_require_known_fixture_and_bookmaker(store):
    with pytest.raises(ValueError,match='Unknown'):
        store.add_odds('missing',3,'Book',NOW.isoformat())
    store.save(prediction())
    with pytest.raises(ValueError,match='bookmaker'):
        store.add_odds('unit-fixture-1',3,None,NOW.isoformat())


def test_settlement_rules_void_and_revision_deduplication(store):
    original=prediction()
    store.save(original)
    store.save({**original,'generated_at':NOW.isoformat(),'probability':.36})
    store.save(prediction(fixture_id='loss'))
    store.save(prediction(fixture_id='void'))
    store.save(prediction(fixture_id='pass',status='PASS'))
    with pytest.raises(ValueError,match='before kickoff'):
        store.settle('unit-fixture-1',1,1)
    Clock.current=NOW+timedelta(days=3)
    store.settle('unit-fixture-1',1,1)
    store.settle('loss',1,0)
    store.settle('void',status='VOID')
    store.settle('pass',0,0)
    result=store.performance()
    assert result['unique_fixtures'] == 4
    assert result['settled_count'] == 3
    assert result['void_count'] == 1
    assert result['research_settled'] == 2
    assert result['draw_hit_rate'] == .5
    assert result['priced_settled'] == 2
    assert result['flat_stake_profit_loss'] == pytest.approx(1.2)
    assert result['yield'] == pytest.approx(.6)
    assert result['maximum_drawdown'] in (0,1)
    assert result['longest_losing_streak'] == 1
    assert len(store.list_predictions(latest=False)) == 5
    assert store.list_predictions(latest=False)[-1]['probability'] in (.35,.36)
    with sqlite3.connect(store.path) as db:
        assert db.execute('SELECT COUNT(*) FROM settlement_events').fetchone()[0] == 4
    # Correcting a settlement changes results, never original forecast payloads.
    before=[(p['id'],p['probability'],p['generated_at']) for p in store.list_predictions(latest=False)]
    store.settle('unit-fixture-1',status='VOID')
    after=[(p['id'],p['probability'],p['generated_at']) for p in store.list_predictions(latest=False)]
    assert before == after
    assert store.performance()['void_count'] == 2


@pytest.mark.parametrize('scores',[(True,0),(-1,1),(1.1,1),(None,0)])
def test_invalid_settlement_scores_rejected(store,scores):
    store.save(prediction())
    Clock.current=NOW+timedelta(days=3)
    with pytest.raises(ValueError):
        store.settle('unit-fixture-1',*scores)


def test_unknown_settlement_and_invalid_status(store):
    with pytest.raises(ValueError,match='Unknown'):
        store.settle('missing',0,0)
    with pytest.raises(ValueError,match='status'):
        store.settle('missing',status='PENDING')
