"""Synthetic fixtures below are isolated bookmaker-arithmetic unit tests only."""
import itertools
import json

import pandas as pd
import pytest

from drawbot.market_report import generate_market_report, _losing_streak_bounds


def fixture(i,**changes):
    return {'match_id':f'unit-{i}','period':'validation','league':'EN2','season':'2020-21',
            'date':f'2021-01-{i+1:02d}','draw':i%2,'probability':.35,
            'odds_home':2.2,'odds_draw':3.5,'odds_away':3.2,
            'odds_kind':'closing_snapshot_timestamp_unknown',**changes}


def report(tmp_path,rows):
    source=tmp_path/'predictions.csv';out=tmp_path/'report.json'
    pd.DataFrame(rows).to_csv(source,index=False)
    result=generate_market_report(source,out)
    assert result==json.loads(out.read_text(encoding='utf-8'))
    return result


def test_complete_prices_compare_identical_matches_and_keep_execution_null(tmp_path):
    r=report(tmp_path,[fixture(i) for i in range(4)])['periods']['validation']
    assert r['valid_complete_1x2_prices']==4
    assert r['model_on_identical_priced_matches']['n']==4
    assert r['margin_adjusted_market_on_identical_matches']['n']==4
    fair=(1/3.5)/(1/2.2+1/3.5+1/3.2)
    assert r['margin_adjusted_market_on_identical_matches']['mean_probability']==pytest.approx(fair)
    assert r['executable_yield'] is None and r['execution_eligible_count']==0
    paper=r['paper_closing_scenario']
    assert paper['selected_matches']==4 and paper['draws']==2
    assert paper['flat_stake_profit_loss']==pytest.approx(3)
    assert paper['yield']==pytest.approx(.75)
    assert paper['longest_losing_streak'] is None
    assert paper['longest_losing_streak_bounds']==[1,1]


def test_final_period_without_prices_is_not_profitability_evidence(tmp_path):
    rows=[fixture(0),fixture(1,period='final_test',odds_home=None,odds_draw=None,odds_away=None)]
    r=report(tmp_path,rows)['periods']['final_test']
    assert r['forecasts']==1 and r['valid_complete_1x2_prices']==0
    assert r['paper_closing_scenario'] is None and r['executable_profit_loss'] is None


@pytest.mark.parametrize('value',[1.,0.,-2.,float('inf'),float('nan'),'bad'])
def test_invalid_or_missing_odds_excluded(tmp_path,value):
    r=report(tmp_path,[fixture(0,odds_draw=value)])['periods']['validation']
    assert r['valid_complete_1x2_prices']==0


def test_duplicate_exact_forecasts_are_counted_once(tmp_path):
    r=report(tmp_path,[fixture(0),fixture(0)])
    assert r['duplicate_fixture_rows_removed']==1
    assert r['periods']['validation']['forecasts']==1


def test_conflicting_duplicate_prices_rejected(tmp_path):
    with pytest.raises(ValueError,match='Conflicting'):
        report(tmp_path,[fixture(0),fixture(0,odds_draw=4)])


def test_cross_period_duplicate_rejected(tmp_path):
    with pytest.raises(ValueError,match='more than one'):
        report(tmp_path,[fixture(0),fixture(0,period='final_test')])


@pytest.mark.parametrize('changes',[{'probability':1.1},{'draw':2},{'league':'IR1'},{'period':'training'}])
def test_bad_model_outcomes_or_scope_rejected(tmp_path,changes):
    with pytest.raises(ValueError):report(tmp_path,[fixture(0,**changes)])


def test_nonclosing_prices_not_silently_treated_as_closing(tmp_path):
    r=report(tmp_path,[fixture(0,odds_kind='historical_snapshot_timestamp_unknown')])['periods']['validation']
    assert r['model_on_identical_priced_matches']['n']==1
    assert r['paper_closing_scenario']['priced_matches']==0
    assert r['paper_closing_scenario']['yield'] is None


def test_no_positive_expected_value_gives_empty_selection(tmp_path):
    r=report(tmp_path,[fixture(0,probability=.2)])['periods']['validation']['paper_closing_scenario']
    assert r['selected_matches']==0 and r['yield'] is None
    assert r['exclusions']['nonpositive_expected_return']==1


def test_date_batched_drawdown_and_bootstrap_are_repeatable(tmp_path):
    rows=[fixture(0,draw=0),fixture(1,date='2021-01-01',draw=1),fixture(2,draw=0)]
    a=report(tmp_path,rows)
    b=report(tmp_path,rows)
    assert a==b
    p=a['periods']['validation']['paper_closing_scenario']
    assert p['maximum_date_batch_drawdown']==pytest.approx(1.)
    assert p['longest_losing_streak_bounds']==[1,2]


def test_streak_bounds_match_all_small_within_date_orders():
    for day1 in [[0],[1],[0,0],[0,1],[0,0,1],[0,1,1]]:
        for day2 in [[0],[1],[0,0],[0,1],[0,0,1],[0,1,1]]:
            possibilities=[]
            for first in set(itertools.permutations(day1)):
                for second in set(itertools.permutations(day2)):
                    longest=streak=0
                    for drawn in first+second:
                        streak=0 if drawn else streak+1
                        longest=max(longest,streak)
                    possibilities.append(longest)
            frame=pd.DataFrame({'date':['2021-01-01']*len(day1)+['2021-01-02']*len(day2),'draw':day1+day2})
            assert _losing_streak_bounds(frame)==[min(possibilities),max(possibilities)]
