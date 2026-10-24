"""Isolated synthetic arithmetic tests; real reports use archived forecasts."""
import pandas as pd
import pytest
from drawbot.phase2_market import generate_phase2_market_report


def row(period):
    return {'match_id':period,'period':period,'league':'EN2','season':'2025-26','date':'2025-08-01',
            'draw':1,'probability':.3,'odds_home':2.,'odds_draw':3.5,'odds_away':4.,'odds_kind':'closing_snapshot_timestamp_unknown'}


def test_phase2_market_partitions_and_no_execution_claim(tmp_path):
    path=tmp_path/'predictions.csv';pd.DataFrame([row('phase2_selection'),row('phase2_test')]).to_csv(path,index=False)
    result=generate_phase2_market_report(path,tmp_path/'report.json')
    assert set(result['periods'])=={'phase2_selection','phase2_test'}
    for part in result['periods'].values():
        assert part['forecasts']==1 and part['valid_complete_1x2_prices']==1
        assert part['executable_yield'] is None and part['execution_eligible_count']==0


def test_protected_or_unrecognized_periods_cannot_enter_market_output(tmp_path):
    path=tmp_path/'predictions.csv';pd.DataFrame([row('phase1_final')]).to_csv(path,index=False)
    with pytest.raises(ValueError,match='Phase 2'):generate_phase2_market_report(path,tmp_path/'out.json')
