# -*- coding: utf-8 -*-
"""最终候选清单：指标、逐年、子区间组合（含年度收益/回撤），两种协议。
输出 final_candidates.json / final_candidates_yearly.csv / final_candidates_portfolio.csv
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
from eval_lib import *

t = load()

C = {
    'baseline': (lambda d: pd.Series(True, index=d.index), 'baseline'),
    'S1_ret60<=20': (lambda d: d.ret60 <= 20, 'stock'),
    'S2_ret60_-10_20': (lambda d: (d.ret60 >= -10) & (d.ret60 <= 20), 'stock'),
    'S3_ret60_5_20': (lambda d: (d.ret60 >= 5) & (d.ret60 <= 20), 'stock'),
    'S4_ret60_5_25': (lambda d: (d.ret60 >= 5) & (d.ret60 <= 25), 'stock'),
    'S5_pos250_0.7_0.9': (lambda d: (d.pos250 >= 0.7) & (d.pos250 <= 0.9), 'stock'),
    'S6_pos250_0.65_0.85': (lambda d: (d.pos250 >= 0.65) & (d.pos250 <= 0.85), 'stock'),
    'S7_ret60<=20&pos250>=0.7': (lambda d: (d.ret60 <= 20) & (d.pos250 >= 0.7), 'stock'),
    'S8_pos250>=0.7': (lambda d: d.pos250 >= 0.7, 'stock'),
    'S9_ret60<=20&ret5<=6': (lambda d: (d.ret60 <= 20) & (d.ret5 <= 6), 'stock'),
    'M1_hs_up_ma20': (lambda d: d.hs_up_ma20 == True, 'market'),
    'M2_hs_up_ma20&mkt_temp>=50': (lambda d: (d.hs_up_ma20 == True) & (d.mkt_temp >= 50), 'market'),
    'M3_zbr>=30': (lambda d: d.zbr >= 30, 'market'),
    'M4_hs_up_ma20&zbr>=30': (lambda d: (d.hs_up_ma20 == True) & (d.zbr >= 30), 'market'),
    'M5_hs_up_ma20&zbr<=35': (lambda d: (d.hs_up_ma20 == True) & (d.zbr <= 35), 'market'),
    'M6_zbr_28_35': (lambda d: (d.zbr >= 28) & (d.zbr <= 35), 'market'),
    'M7_hs_vol20<=20': (lambda d: d.hs_vol20 <= 20, 'market'),
    'M8_hs_up_ma20&zbr_30_35': (lambda d: (d.hs_up_ma20 == True) & (d.zbr >= 30) & (d.zbr <= 35), 'market'),
    'C1_ret60<=20&hs_vol20<=20': (lambda d: (d.ret60 <= 20) & (d.hs_vol20 <= 20), 'stock+market'),
    'C2_ret60<=20&hs_up_ma20&mkt_temp>=50': (lambda d: (d.ret60 <= 20) & (d.hs_up_ma20 == True) & (d.mkt_temp >= 50), 'stock+market'),
}

base = t[t.base].copy()
bk = base[base.rk_base == 1]


def pick(name, fn, kind, protocol):
    if protocol == 'filter_then_rk1':
        cond = fn(base).fillna(False).astype(bool)
        s = base[cond.values].copy()
        s['rk_pick'] = s.groupby('buy_date').cumcount() + 1
        s = s[s.rk_pick == 1]
    elif protocol == 'base_rk1_AND':
        cond = fn(bk).fillna(False).astype(bool)
        s = bk[cond.values]
    else:
        raise ValueError(protocol)
    return s


def metrics(s):
    d = {}
    for p in ['full', '2015_2019', '2020_2026', 'train_2015_2021', 'oos_2022_2026',
              'train_2015_2020', 'oos_2021_2026', '2024_2026', '2020_2021', '2022_2023']:
        m = in_period(s, p)
        st = trade_stats(s.loc[m, 'net_r3'])
        for k in ['n', 'win', 'mean', 'median', 'avgwin', 'avgloss', 'pl', 'pf', 'std', 'tstat']:
            d[f'{p}_{k}'] = st.get(k)
    for p in ['full', '2015_2019', '2020_2026', 'train_2015_2021', 'oos_2022_2026',
              'train_2015_2020', 'oos_2021_2026', '2024_2026', '2020_2021', '2022_2023']:
        st, en = PERIODS[p]
        pf = portfolio(s, st, min(en, '2026-12-18'))
        for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'n', 'win', 'mean', 'pl', 'pf']:
            d[f'port_{p}_{k}'] = pf.get(k)
        d[f'port_{p}_yearly'] = pf['yearly']
    return d


out = {}
year_rows = []
port_rows = []
for name, (fn, kind) in C.items():
    protos = ['filter_then_rk1'] if name == 'baseline' else (
        ['filter_then_rk1', 'base_rk1_AND'] if kind == 'stock' else ['filter_then_rk1'])
    for proto in protos:
        key = name if proto == 'filter_then_rk1' else name + '__AND'
        s = pick(name, fn, kind, proto)
        out[key] = metrics(s)
        # yearly
        yy = yoy(s)
        for r in yy.to_dict('records'):
            year_rows.append(dict(candidate=key, **r))
        pf = portfolio(s, '2015-01-05', '2026-12-18')
        port_rows.append(dict(candidate=key, **{k: v for k, v in pf.items() if k != 'yearly'}))
        print(name, proto, 'n', len(s), 'mean', out[key]['full_mean'], 'win', out[key]['full_win'],
              'OOS n', out[key]['oos_2022_2026_n'], 'OOS mean', out[key]['oos_2022_2026_mean'],
              'CAGR', out[key]['port_full_cagr'], 'MDD', out[key]['port_full_mdd'], 'Sharpe', out[key]['port_full_sharpe'])

with open(os.path.join(HERE, 'final_candidates.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=1, default=float)
pd.DataFrame(year_rows).to_csv(os.path.join(HERE, 'final_candidates_yearly.csv'), index=False, encoding='utf-8')
pd.DataFrame(port_rows).to_csv(os.path.join(HERE, 'final_candidates_portfolio.csv'), index=False, encoding='utf-8')
print('saved', len(out))
