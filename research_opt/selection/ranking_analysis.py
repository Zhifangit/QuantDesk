# -*- coding: utf-8 -*-
"""选股排序（rank1）影响分析。
U1: 通过三道过滤的 357 笔（生产口径在过滤后按 ord 取每日第 1 只）。
U2: 全部竞价确认的 3881 笔（生产口径每日第 1 只是 ord 最靠前者；仅作参考，无法重建 top10 之外的全市场排序）。
每个替代分数都在同一候选池内、按 buy_date 取分数最高者 1 只。所有特征均为 T 日/开盘可得。
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
from eval_lib import *

t = load()
base = t[t.base].copy()
base['rk_base'] = base.groupby('buy_date').cumcount() + 1

SCORES = {
    'current_order(ord)': lambda d: -d.ord,
    'score_raw': lambda d: d.score_raw,
    'vr_low': lambda d: -d.vr,
    'vr_high': lambda d: d.vr,
    'vr_near_2.5': lambda d: -np.abs(np.log(d.vr / 2.5)),
    'pos60_low': lambda d: -d.pos60,
    'pos60_high': lambda d: d.pos60,
    'pos250_high': lambda d: d.pos250,
    'pos250_low': lambda d: -d.pos250,
    'ret5_low': lambda d: -d.ret5,
    'ret5_high': lambda d: d.ret5,
    'ret20_low': lambda d: -d.ret20,
    'ret20_high': lambda d: d.ret20,
    'ret60_low': lambda d: -d.ret60,
    'ret60_high': lambda d: d.ret60,
    'rsi6_low': lambda d: -d.rsi6,
    'rsi6_high': lambda d: d.rsi6,
    'ma20_slope5_high': lambda d: d.ma20_slope5,
    'ma20_slope5_low': lambda d: -d.ma20_slope5,
    'dist_ma20_low': lambda d: -d.dist_ma20,
    'dist_ma20_high': lambda d: d.dist_ma20,
    'dist_hi20_high': lambda d: d.dist_hi20,
    'atr_low': lambda d: -d.atr_pct,
    'atr_high': lambda d: d.atr_pct,
    'amount_high': lambda d: d.amt_yi,
    'amount_low': lambda d: -d.amt_yi,
    'big_day_age_low': lambda d: -d.big_day_age,
    'n_big_20_high': lambda d: d.n_big_20,
    'day_close_pos_high': lambda d: d.day_close_pos,
    'gap_low': lambda d: -d.gap,
    'gap_high': lambda d: d.gap,
    'trend_composite': lambda d: d.ret20 / 10 + d.ma20_slope5 + (d.pos250 - 0.5) * 10 - d.atr_pct / 2,
    'trend_composite2': lambda d: d.ret20 / 10 + d.ma20_slope5 + d.pos250 * 10 - d.atr_pct / 2 - d.vr / 2,
}

out = {}
rows = []
for uname, U in [('U1_base357', base), ('U2_all3881', t)]:
    U = U.copy()
    U['ord'] = U['ord'].astype(float)
    # 生产/基准：按 ord 每日第一只（U1 即 base rk1；U2 为 ord 第一）
    cur = U.sort_values(['buy_date', 'ord']).groupby('buy_date').head(1)
    for sname, fn in SCORES.items():
        v = fn(U)
        tmp = U.assign(_s=v).sort_values(['buy_date', '_s'], ascending=[True, False])
        pick = tmp.groupby('buy_date').head(1)
        rec = dict(universe=uname, score=sname, n=len(pick))
        for p in ['full', 'train_2015_2021', 'oos_2022_2026']:
            m = in_period(pick, p)
            st = trade_stats(pick.loc[m, 'net_r3'])
            rec[f'{p}_n'] = st['n']; rec[f'{p}_win'] = st['win']; rec[f'{p}_mean'] = st['mean']
            rec[f'{p}_pf'] = st['pf']; rec[f'{p}_median'] = st['median']
        for p in ['full', 'train_2015_2021', 'oos_2022_2026']:
            st, en = PERIODS[p]
            pf = portfolio(pick, st, min(en, '2026-12-18'))
            rec[f'port_{p}_cagr'] = pf['cagr']; rec[f'port_{p}_mdd'] = pf['mdd']
            rec[f'port_{p}_sharpe'] = pf['sharpe']; rec[f'port_{p}_calmar'] = pf['calmar']
        # 与当前排序相比换了多少只
        rec['changed_vs_current'] = int((pick.set_index('buy_date').index.to_series() != cur.set_index('buy_date').index.to_series()).sum()) if False else int((pick.sort_values('buy_date').code.values != cur.sort_values('buy_date').code.values).sum())
        rows.append(rec)
    # 基准 current 单独一行同 score 名
    print(uname, 'days', U.buy_date.nunique(), 'current n', len(cur), 'mean', trade_stats(cur.net_r3)['mean'])

df = pd.DataFrame(rows)
df.to_csv(os.path.join(HERE, 'ranking_results.csv'), index=False, encoding='utf-8')
with open(os.path.join(HERE, 'ranking_results.json'), 'w', encoding='utf-8') as f:
    json.dump(rows, f, ensure_ascii=False, indent=1, default=float)
cols = ['score', 'n', 'changed_vs_current', 'full_win', 'full_mean', 'full_pf', 'train_2015_2021_mean', 'oos_2022_2026_n', 'oos_2022_2026_mean', 'oos_2022_2026_win', 'port_full_cagr', 'port_full_mdd', 'port_full_sharpe', 'port_oos_2022_2026_cagr', 'port_oos_2022_2026_sharpe']
for u in ['U1_base357', 'U2_all3881']:
    print('\n====', u)
    print(df[df.universe == u][cols].round(2).sort_values('full_mean', ascending=False).to_string(index=False))
print('ranking tests:', len(SCORES) * 2)
