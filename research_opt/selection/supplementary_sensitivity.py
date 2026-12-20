# -*- coding: utf-8 -*-
"""补充敏感性：对初步候选做更细的阈值/区间切分，检查是否平滑、是否为孤立的尖峰。
这些阈值是在看过第一轮结果后补测的，计入多重比较总数。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
from eval_lib import *

t = load()
base = t[t.base].copy()
bk = base[base.rk_base == 1]
SUP = []


def add(name, fn):
    SUP.append((name, fn))


for v in [16, 18, 20, 22, 25, 30, 35]:
    add(f'ret60<={v}', lambda d, v=v: d.ret60 <= v)
for lo, hi in [(0, 20), (5, 20), (10, 20), (0, 25), (5, 25), (10, 25), (5, 30), (10, 30), (-5, 20), (-10, 20)]:
    add(f'{lo}<=ret60<={hi}', lambda d, lo=lo, hi=hi: (d.ret60 >= lo) & (d.ret60 <= hi))
for v in [4.5, 5, 5.5, 6, 6.5, 7, 8, 9]:
    add(f'ret5<={v}', lambda d, v=v: d.ret5 <= v)
for lo, hi in [(0, 5), (0, 7), (3, 7), (4, 8), (5, 10), (0, 6), (-2, 6), (2, 8)]:
    add(f'{lo}<=ret5<={hi}', lambda d, lo=lo, hi=hi: (d.ret5 >= lo) & (d.ret5 <= hi))
for v in [0.55, 0.6, 0.65, 0.7, 0.75, 0.8]:
    add(f'pos250>={v}', lambda d, v=v: d.pos250 >= v)
for lo, hi in [(0.5, 0.8), (0.6, 0.85), (0.6, 0.9), (0.65, 0.85), (0.7, 0.9), (0.55, 0.8), (0.5, 0.9)]:
    add(f'{lo}<=pos250<={hi}', lambda d, lo=lo, hi=hi: (d.pos250 >= lo) & (d.pos250 <= hi))
for v in [1.5, 2]:
    add(f'n_big_20>={v}', lambda d, v=v: d.n_big_20 >= v)
for v in [6, 7, 8, 9]:
    add(f'dist_ma20>={v}', lambda d, v=v: d.dist_ma20 >= v)
for v in [0.15, 0.2, 0.25, 0.3]:
    add(f'atr_pct<={v+0.0:.2f}', lambda d, v=v: d.atr_pct <= v) if False else None
for v in [3.5, 4.0]:
    add(f'atr_pct<={v}', lambda d, v=v: d.atr_pct <= v)
for v in [24, 26, 28, 30, 32, 34, 36]:
    add(f'zbr>={v}', lambda d, v=v: d.zbr >= v)
for v in [10, 12, 14, 16, 18, 20, 22]:
    add(f'hs_vol20<={v}', lambda d, v=v: d.hs_vol20 <= v)
for v in [0.5, 1.0, 1.5]:
    add(f'hs_dist_ma20>={v}', lambda d, v=v: d.hs_dist_ma20 >= v)
for v in [45, 50, 55, 60]:
    add(f'hs_up_ma20 & mkt_temp>={v}', lambda d, v=v: (d.hs_up_ma20 == True) & (d.mkt_temp >= v))
for v in [30, 35, 40]:
    add(f'hs_up_ma20 & zbr<={v}', lambda d, v=v: (d.hs_up_ma20 == True) & (d.zbr <= v))
for v in [30, 35, 40]:
    add(f'hs_up_ma20 & zbr>={v}', lambda d, v=v: (d.hs_up_ma20 == True) & (d.zbr >= v))
# 组合（事后提出，仅少量）
add('ret60<=20 & ret5<=6', lambda d: (d.ret60 <= 20) & (d.ret5 <= 6))
add('ret60<=20 & pos250>=0.7', lambda d: (d.ret60 <= 20) & (d.pos250 >= 0.7))
add('ret60<=20 & zbr>=30', lambda d: (d.ret60 <= 20) & (d.zbr >= 30))
add('ret60<=20 & hs_up_ma20', lambda d: (d.ret60 <= 20) & (d.hs_up_ma20 == True))
add('ret60<=20 & hs_vol20<=20', lambda d: (d.ret60 <= 20) & (d.hs_vol20 <= 20))
add('ret60<=20 & hs_up_ma20 & mkt_temp>=50', lambda d: (d.ret60 <= 20) & (d.hs_up_ma20 == True) & (d.mkt_temp >= 50))
add('ret5<=6 & zbr>=30', lambda d: (d.ret5 <= 6) & (d.zbr >= 30))
add('ret5<=6 & hs_up_ma20', lambda d: (d.ret5 <= 6) & (d.hs_up_ma20 == True))
add('ret5<=6 & hs_vol20<=20', lambda d: (d.ret5 <= 6) & (d.hs_vol20 <= 20))
add('ret60<=20 & ret5<=6 & hs_up_ma20', lambda d: (d.ret60 <= 20) & (d.ret5 <= 6) & (d.hs_up_ma20 == True))
add('pos250>=0.7 & zbr>=30', lambda d: (d.pos250 >= 0.7) & (d.zbr >= 30))
add('ret60<=20 & ret5<=6 & zbr>=30', lambda d: (d.ret60 <= 20) & (d.ret5 <= 6) & (d.zbr >= 30))
add('ret60 5-25 & hs_up_ma20', lambda d: (d.ret60 >= 5) & (d.ret60 <= 25) & (d.hs_up_ma20 == True))


def summarize(sub, name, family):
    rec = dict(family=family, rule=name)
    for p in ['full', '2015_2019', '2020_2026', 'train_2015_2021', 'oos_2022_2026', '2024_2026']:
        m = in_period(sub, p)
        st = trade_stats(sub.loc[m, 'net_r3'])
        for k, v in st.items():
            rec[f'{p}_{k}'] = v
    for p in ['full', 'train_2015_2021', 'oos_2022_2026']:
        s, e = PERIODS[p]
        pf = portfolio(sub, s, min(e, '2026-12-18'))
        rec[f'port_{p}_cagr'] = pf['cagr']; rec[f'port_{p}_mdd'] = pf['mdd']
        rec[f'port_{p}_sharpe'] = pf['sharpe']; rec[f'port_{p}_n'] = pf['n']; rec[f'port_{p}_final'] = pf['final']
    return rec


rows = [summarize(bk, 'BASELINE_rk1', 'baseline')]
for name, fn in SUP:
    if name.startswith('atr_pct<=0.15'):
        continue
    # 主协议：条件在 base 上再取每日 rk1（市场日级条件与 AND 等价）
    cond = fn(base).fillna(False).astype(bool)
    sub = base[cond.values].copy()
    sub['rk_new'] = sub.groupby('buy_date').cumcount() + 1
    sub = sub[sub.rk_new == 1]
    rows.append(summarize(sub, name, 'filter_then_rk1'))
    # 辅协议：基准 rk1 固定后 ∩ 条件
    cond2 = fn(bk).fillna(False).astype(bool)
    rows.append(summarize(bk[cond2.values], name, 'base_rk1_AND'))
out = pd.DataFrame(rows)
out.to_csv(os.path.join(HERE, 'supplementary_results.csv'), index=False, encoding='utf-8')
cols = ['rule', 'full_n', 'full_win', 'full_mean', 'full_pl', 'full_pf', 'train_2015_2021_n', 'train_2015_2021_mean', 'oos_2022_2026_n', 'oos_2022_2026_mean', 'oos_2022_2026_win', '2015_2019_mean', '2020_2026_mean', '2024_2026_mean', 'port_full_cagr', 'port_full_mdd', 'port_full_sharpe', 'port_oos_2022_2026_cagr', 'port_oos_2022_2026_mdd', 'port_oos_2022_2026_sharpe']
for proto in ['filter_then_rk1', 'base_rk1_AND']:
    x = out[out.family == proto]
    print('\n====', proto, 'supplementary')
    print(x[cols].round(2).to_string(index=False))
print('\nN supplementary rules:', len(SUP))
