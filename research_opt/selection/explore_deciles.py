# -*- coding: utf-8 -*-
"""探索性：训练期（2015-2021）单特征分位/分箱与净收益关系（仅用于提出候选，最终以 OOS 为准）。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
from eval_lib import *

pd.set_option('display.width', 260); pd.set_option('display.max_columns', 60)
t = load()
b = t[t.base & (t.rk_base == 1)].copy()
tr = b[b.sig_date <= '2021-12-31']

FEATS = ['vr', 'pos60', 'amt_pct', 'score_raw', 'rsi6', 'rsi12', 'rsi24', 'ma20_slope5', 'ma60_slope10',
         'dist_ma20', 'dist_ma60', 'ret5', 'ret20', 'ret60', 'dist_hi20', 'dist_hi60', 'atr_pct',
         'amt_yi', 'day_close_pos', 'gap', 'big_day_age', 'n_big_20', 'up_streak', 'pct_chg',
         'amplitude', 'hs_ret5', 'hs_ret20', 'hs_dret', 'hs_vol20', 'zbr', 'zbr_pct', 'amt_pct',
         'mkt_temp', 'hs_dist_ma20', 'hs_ma20_slope5']
rows = []
for f in FEATS:
    x = pd.to_numeric(tr[f], errors='coerce')
    y = tr['net_r3']
    m = x.notna()
    if m.sum() < 30:
        continue
    try:
        q = pd.qcut(x[m], 5, duplicates='drop')
    except Exception:
        continue
    g = pd.DataFrame({'q': q.values, 'y': y[m].values}).groupby('q', observed=True)['y'].agg(['count', 'mean', 'median', lambda s: (s > 0).mean() * 100])
    g.columns = ['n', 'mean', 'median', 'win']
    rows.append((f, g))
for f, g in rows:
    print('==', f, ' | train n', int(g.n.sum()))
    print(g.round(2).to_string())

print('\n==== categorical means (base rk1, train) ====')
for f in ['ma_bull', 'ma20_gt_ma60', 'ma5_gt_ma20', 'macd_golden', 'hist_expand', 'hs_up_ma20',
          'hs_up_ma60', 'level', 'verdict']:
    g = tr.groupby(f)['net_r3'].agg(['count', 'mean', lambda s: (s > 0).mean() * 100])
    g.columns = ['n', 'mean', 'win']
    print(f, g.round(2).to_dict('index'))

print('\n==== yearly feature means (base rk1) ====')
cols = ['vr', 'pos60', 'amt_pct', 'score_raw', 'rsi6', 'rsi12', 'ma20_slope5', 'dist_ma20', 'ret5', 'ret20',
        'atr_pct', 'amt_yi', 'day_close_pos', 'gap', 'big_day_age', 'hs_ret5', 'hs_ret20', 'zbr', 'zbr_pct', 'mkt_temp']
print(b.groupby(b.sig_date.str[:4])[cols].mean().round(2).to_string())
