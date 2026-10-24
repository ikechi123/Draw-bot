"""Market diagnostics for frozen Phase 2 forecasts, without changing selection."""
from pathlib import Path
import hashlib
import pandas as pd
from .data import write_json
from .market_report import _validated,_period_report


def generate_phase2_market_report(predictions_path,output_path):
    source=Path(predictions_path);content=source.read_bytes()
    frame=pd.read_csv(source)
    mapping={'phase2_selection':'validation','phase2_test':'final_test'}
    if not set(frame.period).issubset(mapping):raise ValueError('Expected Phase 2 selection/test forecasts only')
    frame['period']=frame.period.map(mapping)
    checked,duplicates=_validated(frame)
    report={'format':1,'protocol':'docs/PHASE2_PROTOCOL.md','source_predictions_sha256':hashlib.sha256(content).hexdigest(),
        'purpose':'Margin-adjusted bookmaker comparison after model selection; never chooses or tunes models',
        'duplicate_rows_removed':duplicates,
        'odds_timing':'Closing/snapshot prices have unknown exact collection times; executable betting claims remain withheld.',
        'periods':{name:_period_report(checked.loc[checked.period.eq(internal)]) for name,internal in mapping.items()}}
    write_json(output_path,report)
    return report
