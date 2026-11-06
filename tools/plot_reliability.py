"""Optional export: python tools/plot_reliability.py (install .[plots] if needed)."""
from pathlib import Path
import json
import os
ROOT=Path(__file__).resolve().parents[1]
os.environ.setdefault('MPLCONFIGDIR',str(ROOT/'.drawbot/matplotlib-cache'))
os.environ.setdefault('XDG_CACHE_HOME',str(ROOT/'.drawbot/cache'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
import argparse
parser=argparse.ArgumentParser()
parser.add_argument('--phase2',action='store_true',help='Export the separate Phase 2 reliability report')
args=parser.parse_args()
REPORT=ROOT/'reports/phase2' if args.phase2 else ROOT/'reports'
report=json.loads((REPORT/'evaluation.json').read_text(encoding='utf-8'))
all_bands=pd.read_csv(REPORT/'calibration.csv')
league_bands=pd.read_csv(REPORT/'calibration_by_league.csv')
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'svg.hashsalt':'drawbot-reliability-v1'})
fig,axes=plt.subplots(2,2,figsize=(9,8),sharex=True,sharey=True)
for axis,(code,title) in zip(axes.flat,[('ALL','All leagues'),('EN2','Championship'),('FR2','Ligue 2'),('IT2','Serie B')]):
    frame=all_bands if code=='ALL' else league_bands[league_bands.league==code]
    frame=frame[frame.n>0]
    axis.plot([0,1],[0,1],linestyle='--',color='#88958e',linewidth=1,label='Perfect reliability')
    axis.errorbar(frame.mean_probability.to_numpy(float),frame.draw_rate.to_numpy(float),yerr=[(frame.draw_rate-frame.wilson_low).to_numpy(float),(frame.wilson_high-frame.draw_rate).to_numpy(float)],fmt='o',capsize=4,color='#16704a',label='Observed rate; 95% Wilson interval')
    for row in frame.itertuples():
        axis.annotate(f'n={row.n}',(row.mean_probability,row.draw_rate),xytext=(9,6),textcoords='offset points',fontsize=8)
    axis.set(title=f'{title} · n={int(frame.n.sum())}',xlim=(0,1),ylim=(0,1))
    axis.grid(alpha=.18)
for axis in axes[-1]:axis.set_xlabel('Mean predicted draw probability')
for axis in axes[:,0]:axis.set_ylabel('Observed draw frequency')
fig.suptitle('DrawBot Phase 2 test 2025–26: empirical reliability' if args.phase2 else 'DrawBot final test 2024–25: empirical reliability',fontsize=14,y=.98)
fig.text(.5,.02,'Selected league baseline. No post-hoc calibration. Intervals describe bin-level sampling uncertainty.',ha='center',fontsize=9)
fig.tight_layout(rect=(0,.045,1,.95))
fig.savefig(REPORT/'reliability.svg',metadata={'Date':None,'Description':'Dataset '+report['dataset_hash']+'; source calibration.csv/calibration_by_league.csv; fixed v1 final test.'})
plt.close(fig)
print('Saved',REPORT/'reliability.svg')
