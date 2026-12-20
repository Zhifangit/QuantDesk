# -*- coding: utf-8 -*-
"""把候选家族的阈值敏感性（两协议）整理成精简文本，便于人工审阅。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
pd.set_option('display.width', 400); pd.set_option('display.max_columns', 60); pd.set_option('display.max_rows', 500)
r = pd.read_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'univariate_results.csv'))
cols = ['rule', 'full_n', 'full_win', 'full_mean', 'full_pl', 'full_pf',
        'train_2015_2021_n', 'train_2015_2021_mean', 'train_2015_2021_win',
        'oos_2022_2026_n', 'oos_2022_2026_mean', 'oos_2022_2026_win', 'oos_2022_2026_pf',
        '2015_2019_n', '2015_2019_mean', '2020_2026_mean', '2024_2026_mean',
        'train_2015_2020_mean', 'oos_2021_2026_mean',
        'port_full_cagr', 'port_full_mdd', 'port_full_sharpe',
        'port_train_2015_2021_cagr', 'port_train_2015_2021_sharpe',
        'port_oos_2022_2026_cagr', 'port_oos_2022_2026_mdd', 'port_oos_2022_2026_sharpe']
lines = []
for proto in ['filter_then_rk1', 'base_rk1_AND']:
    for fam in ['ret5', 'pos250', 'n_big_20', 'dist_ma20', 'ret60', 'up_streak', 'atr_pct', 'score_raw', 'pct_chg', 'gap']:
        x = r[(r.protocol == proto) & (r.family == fam)]
        lines.append(f'\n==== {proto} / {fam} ====')
        lines.append(x[cols].round(2).to_string(index=False))
lines.append('\n==== market all ====')
x = r[(r.protocol == 'market_gate')]
lines.append(x[cols].round(2).to_string(index=False))
lines.append('\n==== baseline ====')
lines.append(r[r.family == 'baseline'][cols].round(2).to_string(index=False))
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'candidate_detail.txt')
with open(out, 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines))
print('wrote', out)
