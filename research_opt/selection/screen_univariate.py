# -*- coding: utf-8 -*-
"""单条件候选网格（全部在信号日 T 可得的信息上定义）。

协议（主）：在三道过滤后的样本内再加条件 cond，再按生产顺序（level/score/code，即 ord）
          每日取第 1 只 —— 与现有「过滤后 rk=1」同口径。
协议（辅）：固定基准 rk1 再叠加 cond（不做补位），用于区分「换了一只票」还是「同样的票更稳」。

输出 univariate_results.csv，一行一个 (rule, protocol)。
"""
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
from eval_lib import *

t = load()
base = t[t.base].copy()
bk = base[base.rk_base == 1]

R = []  # (family, name, df->bool)


def add(family, name, fn):
    R.append((family, name, fn))


# ---------------- 现有三阈值敏感性 + 增量（个股） ----------------
for v in [2.3, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0, 8.0]:
    add('vr', f'vr>={v}', lambda d, v=v: d.vr >= v)
for v in [3.0, 3.5, 4.0, 5.0, 6.0, 8.0, 10.0]:
    add('vr', f'vr<{v}', lambda d, v=v: d.vr < v)
add('vr', '2<=vr<4', lambda d: (d.vr >= 2) & (d.vr < 4))
add('vr', '2.5<=vr<5', lambda d: (d.vr >= 2.5) & (d.vr < 5))
add('vr', '3<=vr<6', lambda d: (d.vr >= 3) & (d.vr < 6))

for p in [0.5, 0.6, 0.7, 0.75, 0.8, 0.85]:
    add('pos60', f'pos60<={p}', lambda d, p=p: d.pos60 <= p)
for p in [0.4, 0.5, 0.6, 0.7, 0.8]:
    add('pos60', f'pos60>={p}', lambda d, p=p: d.pos60 >= p)
add('pos60', '0.5<=pos60<=0.8', lambda d: (d.pos60 >= 0.5) & (d.pos60 <= 0.8))
add('pos60', '0.6<=pos60<=0.85', lambda d: (d.pos60 >= 0.6) & (d.pos60 <= 0.85))
add('pos60', 'pos60<=0.8 & >=0.6', lambda d: (d.pos60 >= 0.6) & (d.pos60 <= 0.8))

for a in [55, 60, 65, 70, 75, 80, 85, 90]:
    add('amt_pct', f'amt_pct>={a}', lambda d, a=a: d.amt_pct >= a)
for a in [60, 70, 80, 90]:
    add('amt_pct', f'amt_pct<{a}', lambda d, a=a: d.amt_pct < a)
add('amt_pct', '50<=amt_pct<=80', lambda d: (d.amt_pct >= 50) & (d.amt_pct <= 80))
add('amt_pct', '60<=amt_pct<=90', lambda d: (d.amt_pct >= 60) & (d.amt_pct <= 90))

for v in [65, 68, 70, 72, 74, 76, 78]:
    add('rsi6', f'rsi6<={v}', lambda d, v=v: d.rsi6 <= v)
for v in [62, 65, 68, 70, 72, 75]:
    add('rsi6', f'rsi6>={v}', lambda d, v=v: d.rsi6 >= v)
add('rsi6', '65<=rsi6<=75', lambda d: (d.rsi6 >= 65) & (d.rsi6 <= 75))
add('rsi6', '68<=rsi6<=78', lambda d: (d.rsi6 >= 68) & (d.rsi6 <= 78))
add('rsi6', 'rsi6<=rsi12', lambda d: d.rsi6 <= d.rsi12)
add('rsi6', 'rsi6-rsi12>=5', lambda d: d.rsi6 - d.rsi12 >= 5)

for v in [60, 62, 64, 66, 68, 70]:
    add('rsi12', f'rsi12<={v}', lambda d, v=v: d.rsi12 <= v)
for v in [60, 62, 64, 66, 68]:
    add('rsi12', f'rsi12>={v}', lambda d, v=v: d.rsi12 >= v)
add('rsi12', '60<=rsi12<=68', lambda d: (d.rsi12 >= 60) & (d.rsi12 <= 68))
for v in [55, 57, 59, 61, 63]:
    add('rsi24', f'rsi24<={v}', lambda d, v=v: d.rsi24 <= v)

add('trend', 'ma_bull', lambda d: d.ma_bull == True)
add('trend', 'not ma_bull', lambda d: d.ma_bull == False)
add('trend', 'ma20_gt_ma60', lambda d: d.ma20_gt_ma60 == True)
add('trend', 'ma5_gt_ma20', lambda d: d.ma5_gt_ma20 == True)
add('trend', 'ma60_slope10>0', lambda d: d.ma60_slope10 > 0)
add('trend', 'ma60_slope10>1', lambda d: d.ma60_slope10 > 1)
for v in [0, 0.5, 1.0, 1.5, 2.0, 2.5]:
    add('trend', f'ma20_slope5>{v}', lambda d, v=v: d.ma20_slope5 > v)
for v in [0.5, 1.0, 1.5, 2.0]:
    add('trend', f'ma20_slope5<{v}', lambda d, v=v: d.ma20_slope5 < v)
add('trend', '0<ma20_slope5<=2', lambda d: (d.ma20_slope5 > 0) & (d.ma20_slope5 <= 2))

for v in [5, 6, 7, 8, 10, 12, 15]:
    add('dist_ma20', f'dist_ma20<={v}', lambda d, v=v: d.dist_ma20 <= v)
for v in [4, 6, 8, 10, 12]:
    add('dist_ma20', f'dist_ma20>={v}', lambda d, v=v: d.dist_ma20 >= v)
add('dist_ma20', '3<=dist_ma20<=10', lambda d: (d.dist_ma20 >= 3) & (d.dist_ma20 <= 10))

for v in [-2, 0, 2, 4, 6, 8]:
    add('ret5', f'ret5<={v}', lambda d, v=v: d.ret5 <= v)
for v in [3, 5, 7, 9, 12]:
    add('ret5', f'ret5>={v}', lambda d, v=v: d.ret5 >= v)
add('ret5', '0<=ret5<=8', lambda d: (d.ret5 >= 0) & (d.ret5 <= 8))

for v in [5, 8, 10, 12, 15, 18, 20]:
    add('ret20', f'ret20<={v}', lambda d, v=v: d.ret20 <= v)
for v in [5, 8, 10, 12, 15, 18]:
    add('ret20', f'ret20>={v}', lambda d, v=v: d.ret20 >= v)
add('ret20', '5<=ret20<=15', lambda d: (d.ret20 >= 5) & (d.ret20 <= 15))

for v in [-5, 0, 5, 10, 15, 20]:
    add('ret60', f'ret60<={v}', lambda d, v=v: d.ret60 <= v)
for v in [0, 5, 10, 15, 20, 30]:
    add('ret60', f'ret60>={v}', lambda d, v=v: d.ret60 >= v)
add('ret60', '0<=ret60<=20', lambda d: (d.ret60 >= 0) & (d.ret60 <= 20))

for v in [-5, -3, -2, -1, -0.5]:
    add('dist_hi20', f'dist_hi20>={v}', lambda d, v=v: d.dist_hi20 >= v)
for v in [-2, -5, -8, -12]:
    add('dist_hi20', f'dist_hi20<={v}', lambda d, v=v: d.dist_hi20 <= v)
for v in [-3, -5, -8, -12]:
    add('dist_hi60', f'dist_hi60>={v}', lambda d, v=v: d.dist_hi60 >= v)

for v in [2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0]:
    add('atr_pct', f'atr_pct<={v}', lambda d, v=v: d.atr_pct <= v)
for v in [3.0, 3.5, 4.0, 4.5, 5.0]:
    add('atr_pct', f'atr_pct>={v}', lambda d, v=v: d.atr_pct >= v)
add('atr_pct', '3<=atr_pct<=4.5', lambda d: (d.atr_pct >= 3) & (d.atr_pct <= 4.5))

for v in [1, 2, 3, 5, 8, 10, 15]:
    add('amount', f'amt_yi>={v}', lambda d, v=v: d.amt_yi >= v)
for v in [3, 5, 8, 10, 15, 20, 30]:
    add('amount', f'amt_yi<{v}', lambda d, v=v: d.amt_yi < v)
add('amount', '2<=amt_yi<=20', lambda d: (d.amt_yi >= 2) & (d.amt_yi <= 20))

for v in [0.4, 0.5, 0.6, 0.7, 0.8]:
    add('close_pos', f'day_close_pos>={v}', lambda d, v=v: d.day_close_pos >= v)
for v in [0.3, 0.5, 0.6, 0.7]:
    add('close_pos', f'day_close_pos<={v}', lambda d, v=v: d.day_close_pos <= v)

for v in [0, 0.1, 0.15, 0.2, 0.3, 0.4]:
    add('gap', f'gap<={v}', lambda d, v=v: d.gap <= v)
for v in [0, 0.15, 0.2, 0.3, 0.4, 0.5]:
    add('gap', f'gap>={v}', lambda d, v=v: d.gap >= v)
add('gap', '0<=gap<=0.3', lambda d: (d.gap >= 0) & (d.gap <= 0.3))
add('gap', '0.1<=gap<=0.4', lambda d: (d.gap >= 0.1) & (d.gap <= 0.4))

for v in [0, 1, 2, 3, 5, 8]:
    add('big_day_age', f'big_day_age<={v}', lambda d, v=v: d.big_day_age <= v)
for v in [1, 2, 3, 5, 8, 10]:
    add('big_day_age', f'big_day_age>={v}', lambda d, v=v: d.big_day_age >= v)
for v in [2, 3, 4]:
    add('n_big_20', f'n_big_20>={v}', lambda d, v=v: d.n_big_20 >= v)
add('n_big_20', 'n_big_20<=1', lambda d: d.n_big_20 <= 1)

for v in [0, 1, 2, 3]:
    add('up_streak', f'up_streak>={v}', lambda d, v=v: d.up_streak >= v)
for v in [0, 1, 2, 3]:
    add('up_streak', f'up_streak<={v}', lambda d, v=v: d.up_streak <= v)

for v in [-1, 0, 2, 3, 4, 5, 6]:
    add('pct_chg', f'pct_chg>={v}', lambda d, v=v: d.pct_chg >= v)
for v in [0, 2, 4, 6]:
    add('pct_chg', f'pct_chg<={v}', lambda d, v=v: d.pct_chg <= v)
add('pct_chg', '3<=pct_chg<=8', lambda d: (d.pct_chg >= 3) & (d.pct_chg <= 8))

for v in [4, 5, 6, 7, 8, 10]:
    add('amplitude', f'amplitude<={v}', lambda d, v=v: d.amplitude <= v)
for v in [6, 7, 8, 9, 10]:
    add('amplitude', f'amplitude>={v}', lambda d, v=v: d.amplitude >= v)

for v in [75, 78, 80, 82, 84, 85, 86, 87, 88, 90]:
    add('score_raw', f'score_raw>={v}', lambda d, v=v: d.score_raw >= v)
for v in [78, 80, 82, 84, 86]:
    add('score_raw', f'score_raw<={v}', lambda d, v=v: d.score_raw <= v)
add('score_raw', '82<=score_raw<=90', lambda d: (d.score_raw >= 82) & (d.score_raw <= 90))

for v in [0.3, 0.5, 0.6, 0.7, 0.8, 0.9]:
    add('pos250', f'pos250>={v}', lambda d, v=v: d.pos250 >= v)
for v in [0.5, 0.7, 0.8, 0.9]:
    add('pos250', f'pos250<={v}', lambda d, v=v: d.pos250 <= v)

add('level', 'level=满仓猛干', lambda d: d.level == '满仓猛干')
add('level', 'level=轻仓尝试', lambda d: d.level == '轻仓尝试')
add('level', 'verdict=出手', lambda d: d.verdict == '出手')
add('level', 'downgrade空', lambda d: d.downgrade.isna())

# ---------------- 市场环境闸门（日级，作用于基准 rk1） ----------------
M = []  # (family, name, df->bool) on bk


def addm(name, fn):
    M.append(('market', name, fn))


for v in [-1, 0, 0.5, 1, 2, 3]:
    addm(f'hs_ret5>={v}', lambda d, v=v: d.hs_ret5 >= v)
for v in [0, 1, 2, 3]:
    addm(f'hs_ret5<={v}', lambda d, v=v: d.hs_ret5 <= v)
for v in [-2, 0, 1, 2, 3, 5]:
    addm(f'hs_ret20>={v}', lambda d, v=v: d.hs_ret20 >= v)
for v in [0, 2, 4, 6]:
    addm(f'hs_ret20<={v}', lambda d, v=v: d.hs_ret20 <= v)
for v in [-1, -0.5, 0, 0.3, 0.5, 1]:
    addm(f'hs_dret>={v}', lambda d, v=v: d.hs_dret >= v)
for v in [0, 0.5, 1]:
    addm(f'hs_dret<={v}', lambda d, v=v: d.hs_dret <= v)
for v in [12, 15, 18, 20, 22, 25, 30, 35]:
    addm(f'hs_vol20<={v}', lambda d, v=v: d.hs_vol20 <= v)
for v in [12, 15, 20, 25]:
    addm(f'hs_vol20>={v}', lambda d, v=v: d.hs_vol20 >= v)
for v in [0, 1, 2, 3, 4, 6]:
    addm(f'hs_dist_ma20<={v}', lambda d, v=v: d.hs_dist_ma20 <= v)
for v in [0, 1, 2]:
    addm(f'hs_dist_ma20>={v}', lambda d, v=v: d.hs_dist_ma20 >= v)
for v in [0, 0.2, 0.5, 1.0]:
    addm(f'hs_ma20_slope5>={v}', lambda d, v=v: d.hs_ma20_slope5 >= v)
addm('hs_up_ma20', lambda d: d.hs_up_ma20 == True)
addm('hs_up_ma60', lambda d: d.hs_up_ma60 == True)
addm('hs_up_ma20 & hs_up_ma60', lambda d: (d.hs_up_ma20 == True) & (d.hs_up_ma60 == True))
addm('not hs_up_ma20', lambda d: d.hs_up_ma20 == False)
addm('hs_up_streak==0', lambda d: d.hs_up_streak == 0)
addm('hs_up_streak>=1', lambda d: d.hs_up_streak >= 1)
addm('hs_up_streak>=3', lambda d: d.hs_up_streak >= 3)
addm('hs_up_streak<=2', lambda d: d.hs_up_streak <= 2)
addm('hs_down_streak==0', lambda d: d.hs_down_streak == 0)
addm('hs_down_streak>=1', lambda d: d.hs_down_streak >= 1)
for v in [20, 25, 30, 35, 40, 45]:
    addm(f'zbr<={v}', lambda d, v=v: d.zbr <= v)
for v in [25, 30, 35, 40]:
    addm(f'zbr>={v}', lambda d, v=v: d.zbr >= v)
for v in [20, 30, 40, 50, 60, 70, 80]:
    addm(f'zbr_pct<={v}', lambda d, v=v: d.zbr_pct <= v)
for v in [30, 50, 70]:
    addm(f'zbr_pct>={v}', lambda d, v=v: d.zbr_pct >= v)
for v in [55, 60, 65, 70, 75, 80, 85, 90]:
    addm(f'amt_pct>={v}', lambda d, v=v: d.amt_pct >= v)
for v in [70, 80, 90, 95]:
    addm(f'amt_pct<={v}', lambda d, v=v: d.amt_pct <= v)
for v in [35, 40, 45, 50, 55, 60, 65, 70, 75]:
    addm(f'mkt_temp>={v}', lambda d, v=v: d.mkt_temp >= v)
for v in [50, 60, 70, 75, 80]:
    addm(f'mkt_temp<={v}', lambda d, v=v: d.mkt_temp <= v)
for v in [0.4, 0.45, 0.5, 0.55, 0.6]:
    addm(f'red_ratio>={v}', lambda d, v=v: d.red_ratio >= v)
for v in [0, 10, 20, 30, 50]:
    addm(f'zt_dt_diff>={v}', lambda d, v=v: d.zt_dt_diff >= v)
# 少数事先有逻辑的组合（不是穷举）
addm('hs_up_ma20 & amt_pct>=60', lambda d: (d.hs_up_ma20 == True) & (d.amt_pct >= 60))
addm('hs_up_ma20 & zbr<=35', lambda d: (d.hs_up_ma20 == True) & (d.zbr <= 35))
addm('hs_up_ma20 & hs_vol20<=25', lambda d: (d.hs_up_ma20 == True) & (d.hs_vol20 <= 25))
addm('hs_up_ma60 & hs_ret5>=0', lambda d: (d.hs_up_ma60 == True) & (d.hs_ret5 >= 0))
addm('hs_up_ma20 & mkt_temp>=50', lambda d: (d.hs_up_ma20 == True) & (d.mkt_temp >= 50))
addm('amt_pct>=60 & zbr<=35', lambda d: (d.amt_pct >= 60) & (d.zbr <= 35))
addm('hs_up_ma20 & hs_down_streak==0', lambda d: (d.hs_up_ma20 == True) & (d.hs_down_streak == 0))
addm('hs_up_ma60 & hs_vol20<=25', lambda d: (d.hs_up_ma60 == True) & (d.hs_vol20 <= 25))
addm('hs_up_ma20 & zbr_pct<=70', lambda d: (d.hs_up_ma20 == True) & (d.zbr_pct <= 70))
addm('hs_up_ma20 & hs_ret5>=-1', lambda d: (d.hs_up_ma20 == True) & (d.hs_ret5 >= -1))
addm('hs_vol20<=25 & zbr<=40', lambda d: (d.hs_vol20 <= 25) & (d.zbr <= 40))
addm('hs_ret5>=-1 & zbr<=40', lambda d: (d.hs_ret5 >= -1) & (d.zbr <= 40))
addm('hs_up_ma20 & hs_ret20>=-2', lambda d: (d.hs_up_ma20 == True) & (d.hs_ret20 >= -2))


def summarize(sub, rule, family, protocol, npass):
    rec = dict(family=family, rule=rule, protocol=protocol)
    for p in ['full', '2015_2019', '2020_2026', 'train_2015_2021', 'oos_2022_2026',
              'train_2015_2020', 'oos_2021_2026', '2024_2026']:
        m = in_period(sub, p)
        st = trade_stats(sub.loc[m, 'net_r3'])
        for k, v in st.items():
            rec[f'{p}_{k}'] = v
    for p in ['full', 'train_2015_2021', 'oos_2022_2026']:
        s, e = PERIODS[p]
        e = min(e, '2026-12-18')
        pf = portfolio(sub, s, e)
        rec[f'port_{p}_cagr'] = pf['cagr']; rec[f'port_{p}_mdd'] = pf['mdd']
        rec[f'port_{p}_sharpe'] = pf['sharpe']; rec[f'port_{p}_n'] = pf['n']
        rec[f'port_{p}_final'] = pf['final']; rec[f'port_{p}_calmar'] = pf['calmar']
    rec['pass_base_all'] = int(npass)
    return rec


def main():
    t0 = time.time()
    rows = []
    # 基准
    rows.append(summarize(bk, 'BASELINE_rk1', 'baseline', 'base', int(t.base.sum())))
    rows.append(summarize(base, 'BASELINE_all', 'baseline', 'base_all', int(t.base.sum())))
    for i, (fam, name, fn) in enumerate(R):
        try:
            cond = fn(base).fillna(False).astype(bool)
        except Exception as e:
            print('ERR', name, e); continue
        # 协议主：三过滤 + 新条件再取每日 rk1
        sub = base[cond.values].copy()
        npass = int(len(sub))
        if len(sub):
            sub['rk_new'] = sub.groupby('buy_date').cumcount() + 1
            sub = sub[sub.rk_new == 1]
        rows.append(summarize(sub, name, fam, 'filter_then_rk1', npass))
        # 协议辅：基准 rk1 ∩ 条件
        cond_bk = fn(bk).fillna(False).astype(bool)
        rows.append(summarize(bk[cond_bk.values], name, fam, 'base_rk1_AND', int(cond_bk.sum())))
        if (i + 1) % 20 == 0:
            print(f'  stock {i+1}/{len(R)} t={time.time()-t0:.0f}s')
    for i, (fam, name, fn) in enumerate(M):
        cond = fn(bk).fillna(False).astype(bool)
        sub = bk[cond.values]
        rows.append(summarize(sub, name, fam, 'market_gate', int(cond.sum())))
        if (i + 1) % 20 == 0:
            print(f'  market {i+1}/{len(M)} t={time.time()-t0:.0f}s')
    out = pd.DataFrame(rows)
    out.to_csv(os.path.join(HERE, 'univariate_results.csv'), index=False, encoding='utf-8')
    print('rules stock', len(R), 'market', len(M), 'rows', len(out), 'time', round(time.time() - t0, 1))
    # 打印训练期 top（按训练均值 - 基准），要求全样本 n>=100, OOS n>=40
    base_tr = out[(out.rule == 'BASELINE_rk1') & (out.protocol == 'base')].iloc[0]
    for proto in ['filter_then_rk1', 'base_rk1_AND', 'market_gate']:
        x = out[out.protocol == proto].copy()
        x = x[(x.full_n >= 100) & (x.oos_2022_2026_n >= 40)]
        x['tr_delta'] = x.train_2015_2021_mean - base_tr.train_2015_2021_mean
        x['oos_delta'] = x.oos_2022_2026_mean - base_tr.oos_2022_2026_mean
        x = x.sort_values('tr_delta', ascending=False)
        print('\n==== top train delta', proto, 'n_rules', len(x))
        cols = ['family', 'rule', 'full_n', 'full_win', 'full_mean', 'full_pl', 'full_pf',
                'train_2015_2021_n', 'train_2015_2021_mean', 'train_2015_2021_win',
                'oos_2022_2026_n', 'oos_2022_2026_mean', 'oos_2022_2026_win', 'oos_2022_2026_pf',
                '2015_2019_mean', '2020_2026_mean', '2024_2026_mean', 'tr_delta', 'oos_delta']
        print(x[cols].head(25).round(2).to_string(index=False))


def _cond_map(t, idx, cond):
    return pd.Series(cond.values, index=idx)


if __name__ == '__main__':
    main()
