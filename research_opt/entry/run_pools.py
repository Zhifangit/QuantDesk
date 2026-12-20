# -*- coding: utf-8 -*-
"""基准池汇总 + 全部信号（不限制每日一只）组合评估。输出 pools_summary.csv / all_signals_portfolio.csv"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import common as C

HERE = os.path.dirname(os.path.abspath(__file__))
df = C.load()
rule_now = df['rule_now']; inz = df['inzone']; zp = df['zone_pos']
R1 = inz & (zp >= 0.8)
rr = df['rr_now']; ret20 = df['ret20']; ret5 = df['ret5']
R1c = R1 & (rr < 2) & (ret20 < 20)
R1c2 = R1 & (rr < 2) & (ret5 <= 10)


def stat(s, fee=C.FEE):
    a = pd.to_numeric(pd.Series(s), errors='coerce').dropna().to_numpy(float) - fee
    n = len(a)
    if n == 0:
        return dict(n=0)
    w = a[a > 0]; l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    return dict(n=int(n), win=round(float((a > 0).mean() * 100), 1), mean=round(float(a.mean()), 3),
                median=round(float(np.median(a)), 3),
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(w) and len(l) and l.mean() != 0 else None,
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
                t=round(float(a.mean() / (sd / np.sqrt(n))), 2) if n > 1 and sd > 0 else None)


def first(mask, univ):
    return df[mask & univ].groupby('buy_date', sort=False).head(1)


POOLS = [
    ('全候选（不筛，190301）', pd.Series(True, index=df.index), False),
    ('全候选 & 竞价通过（31116）', df['ap'], False),
    ('全候选 & 三道过滤（13703）', df['F'], False),
    ('全候选 & 三道过滤 & 竞价通过（全部信号, 1645）', df['F'] & df['ap'], False),
    ('全候选 & 三道过滤 & 竞价通过 & 每日第一只（P2, 848）', df['rk_Fap'] == 1, False),
    ('全候选 & 三道过滤 & 当日 pick_rank 第一', df['rk_F'] == 1, False),
    ('in_top10 & 竞价通过（3881）', df['top'] & df['ap'], False),
    ('in_top10 & 三道过滤（2864）', df['top'] & df['F'], False),
    ('in_top10 & 三道过滤 & 当日 pick_rank 第一', df['rk_top10F'] == 1, False),
    ('in_top10 & 三道过滤 & 竞价通过（全部信号, 357）', df['top'] & df['F'] & df['ap'], False),
    ('in_top10 & 三道过滤 & 竞价通过 & 每日第一只（P1, 305）', df['rk_top10Fap'] == 1, False),
    ('in_top10 & 当日 pick_rank 第一', df['rk_top10'] == 1, False),
    ('全候选 & 竞价通过 & 每日第一只', df['rk_ap'] == 1, False),
    ('全候选 & pick_rank==1（不筛，未竞价）', df['pick_rank'] == 1, False),
]
rows = []
for nm, m, _ in POOLS:
    sub = df[m]
    rec = dict(pool=nm, n_rows=len(sub))
    rec.update({'f_' + k: v for k, v in stat(sub['r3']).items()})
    rec['r1_mean'] = round(float((sub['r1'] - C.FEE).mean()), 3)
    rec['r5_mean'] = round(float((sub['r5'] - C.FEE).mean()), 3)
    rec['f_r1_' + 'mean'] = rec['r1_mean']; rec['f_r5_' + 'mean'] = rec['r5_mean']
    tr = sub[sub.sig_date <= '2021-12-31']; oo = sub[sub.sig_date >= '2022-01-01']
    rec['tr_n'] = len(tr); rec['tr_mean'] = round(float((tr['r3'] - C.FEE).mean()), 3)
    rec['tr_t'] = stat(tr['r3']).get('t')
    rec['oos_n'] = len(oo); rec['oos_mean'] = round(float((oo['r3'] - C.FEE).mean()), 3)
    rec['oos_t'] = stat(oo['r3']).get('t')
    rec['years'] = sub.sig_date.nunique()
    rows.append(rec)
pools = pd.DataFrame(rows)
pools.to_csv(os.path.join(HERE, 'pools_summary.csv'), index=False, encoding='utf-8')
print(pools[['pool', 'n_rows', 'f_n', 'f_win', 'f_mean', 'f_median', 'f_pf', 'f_t', 'tr_n', 'tr_mean', 'oos_n', 'oos_mean', 'oos_t', 'r1_mean', 'r5_mean']].to_string(index=False))

# ---- 全部信号（不限每日一只）
allrows = []
UNIVS = {'U1_top10F': df['top'] & df['F'], 'U2_F': df['F']}
RULES = {'base': rule_now, 'R1_zp08': R1, 'R1_rr2_ret20lt20': R1c, 'R1_rr2_ret5': R1c2}
for uk, um in UNIVS.items():
    for nm, m in RULES.items():
        sub = df[m & um]
        rec = dict(universe=uk, rule=nm, n=len(sub))
        rec.update({'t_' + k: v for k, v in stat(sub['r3']).items()})
        pf = C.portfolio(sub, ret_col='r3', h=3)
        rec.update({('port_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        allrows.append(rec)
allp = pd.DataFrame(allrows)
allp.to_csv(os.path.join(HERE, 'all_signals_portfolio.csv'), index=False, encoding='utf-8')
print('\n== ALL SIGNALS (no daily-first cap) ==')
print(allp[['universe', 'rule', 'n', 't_win', 't_mean', 't_median', 't_pf', 't_t', 'port_cagr', 'port_mdd', 'port_sharpe', 'port_calmar', 'port_avg_expo']].to_string(index=False))
