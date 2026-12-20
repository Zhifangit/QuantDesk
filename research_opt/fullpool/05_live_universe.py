# -*- coding: utf-8 -*-
"""05_live_universe.py — live 股票池近似 vs 研究全池：universe 设置敏感性与主策略对照。

【lookahead 警告】live 池用 2026-12 当前 spot/ext_quote 快照过滤历史，只能作为
“live universe 规则会挡掉哪些历史信号”的近似诊断，不是干净回测。
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, PERIODS, PORT_PERIODS, load, trade_stats, portfolio_periods
from live_lib import pool_codes, live_rank, base_flow, rk1_after, universe_specs, snapshot

sys.stdout.reconfigure(encoding='utf-8')

RULES = {
    'none': lambda P: pd.Series(True, index=P.index),
    'ret60<=20': lambda P: P.ret60 <= 20,
    'ret60<=18': lambda P: P.ret60 <= 18,
    'ret60<=20&vr<=3': lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3),
    'ret60<=20&vr<=4': lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 4),
    'ret60<=20&atr<=5': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5),
    'ret60<=20&atr<=5&vr<=4': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 4),
    'ret60<=20&atr<=5&vr<=3': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 3),
    'ret60<=20&pos250>=0.7': lambda P: (P.ret60 <= 20) & (P.pos_in_250d >= 0.7),
    'ret60<=20&atr<=5&pos250>=0.7': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.pos_in_250d >= 0.7),
    'ret60<=20&zbr>=30': lambda P: (P.ret60 <= 20) & (P.zbr >= 30),
    'ret60<=20&hs_vol20<=20': lambda P: (P.ret60 <= 20) & (P.hs_vol20 <= 20),
    'atr<=5': lambda P: P.atr_pct <= 5,
    'vr<=3': lambda P: P.vol_ratio <= 3,
    'zbr>=30': lambda P: P.zbr >= 30,
}


def metrics(sub):
    st = trade_stats(sub.net3)
    out = dict(n=st['n'], win=st['win'], mean=st['mean'], median=st['median'], pl=st['pl'],
               pf=st['pf'], t=st['t'])
    for lab, s, e in [('train', '2015-01-01', '2021-12-31'), ('oos', '2022-01-01', '2026-12-31'),
                      ('1519', '2015-01-01', '2019-12-31'), ('2026', '2020-01-01', '2026-12-31'),
                      ('2426', '2024-01-01', '2026-12-31')]:
        x = sub[(sub.sig_date >= s) & (sub.sig_date <= e)]
        z = trade_stats(x.net3)
        out['n_' + lab] = z['n']; out['mean_' + lab] = z['mean']; out['pf_' + lab] = z['pf']
        out['win_' + lab] = z['win']; out['t_' + lab] = z['t']
    p = portfolio_periods(sub)
    for k in PORT_PERIODS:
        out['cagr_' + k] = p[k]['cagr']; out['mdd_' + k] = p[k]['mdd']; out['sharpe_' + k] = p[k]['sharpe']
        out['calmar_' + k] = p[k]['calmar']; out['pn_' + k] = p[k]['n']; out['final_' + k] = p[k]['final']
    return out


def main():
    t0 = time.time()
    df = load()
    rows = []
    uni_rows = []
    specs = universe_specs()
    sx = snapshot()
    for label, kw in specs:
        if kw is None:
            sub = df.copy()
            sub['is_full_flag'] = sub['level'].eq('满仓猛干').astype(int)
            sub['pr_live'] = sub['pick_rank']
            sub['in_top10_live'] = sub['in_top10']
            n_codes = df['code'].nunique()
        else:
            codes = pool_codes(**kw)
            sub = live_rank(df, codes)
            n_codes = len(codes & set(df['code'].unique()))
        uni_rows.append(dict(universe=label, n_codes_in_candidates=n_codes,
                             n_rows=len(sub), n_sig_days=sub.sig_date.nunique(),
                             params=json.dumps(kw, ensure_ascii=False) if kw else 'research full'))
        for K in ([5, 6, 8, 10, 12, 15] if kw in (None,) or label in
                  ('U1_live_strict_current', 'U2_mv100_to0-100', 'U3_mv0_to0-100') else [10]):
            base = base_flow(sub, K=K)
            for rname, fn in RULES.items():
                m = fn(base).fillna(False).astype(bool).values
                s_all = base[m]
                r1 = rk1_after(s_all)
                for scope, s in [('rk1', r1), ('all', s_all)]:
                    if len(s) == 0:
                        continue
                    r = dict(universe=label, K=K, rule=rname, scope=scope)
                    r.update(metrics(s))
                    rows.append(r)
        # 当前 live 顺序（B1 近似）: 先 F → 每日 score 前10 → A，再每日首只/全部
        if kw is not None and (label in ('U1_live_strict_current', 'U2_mv100_to0-100', 'U3_mv0_to0-100')):
            fpool = sub[sub.F].sort_values(['buy_date', 'code'], kind='mergesort').sort_values(
                ['buy_date', 'score'], ascending=[True, False], kind='mergesort').copy()
            fpool['rk_score'] = fpool.groupby('buy_date', sort=False).cumcount() + 1
            for Kb in [10]:
                b1 = fpool[(fpool.rk_score <= Kb) & fpool.A].sort_values(['buy_date', 'rk_score'], kind='mergesort')
                # B1 all rows & daily first
                r1 = b1.groupby('buy_date', sort=False).head(1)
                for rname, fn in [('none', RULES['none']), ('ret60<=20', RULES['ret60<=20']),
                                  ('ret60<=20&atr<=5&vr<=4', RULES['ret60<=20&atr<=5&vr<=4']),
                                  ('ret60<=20&vr<=3', RULES['ret60<=20&vr<=3'])]:
                    m = fn(b1).fillna(False).astype(bool).values
                    s = b1[m]
                    if len(s) == 0:
                        continue
                    for scope, ss in [('all', s), ('rk1', rk1_after(s))]:
                        r = dict(universe=label, K='B1_F_top10score', rule=rname, scope=scope)
                        r.update(metrics(ss))
                        rows.append(r)
        print('universe done', label, 'codes', n_codes, 'rows', len(sub), '%.1fs' % (time.time() - t0), flush=True)
    res = pd.DataFrame(rows)
    uni = pd.DataFrame(uni_rows)
    res.to_csv(os.path.join(OUT, 'live_universe.csv'), index=False, encoding='utf-8-sig')
    uni.to_csv(os.path.join(OUT, 'live_universe_summary.csv'), index=False, encoding='utf-8-sig')
    print('saved', res.shape, uni.shape)

    pd.set_option('display.width', 500); pd.set_option('display.max_rows', 500); pd.set_option('display.max_columns', 60)
    # 主表：K=10 rk1 scope
    m = res[(res.K.astype(str) == '10') & (res.scope == 'rk1')]
    piv = m.pivot_table(index='rule', columns='universe', values='mean').round(3)
    print('\n=== mean (K=10, protocol A rk1) ===')
    print(piv.to_string())
    pivn = m.pivot_table(index='rule', columns='universe', values='n')
    print('\n=== n ===')
    print(pivn.to_string())
    pivc = m.pivot_table(index='rule', columns='universe', values='cagr_full').round(2)
    print('\n=== CAGR full % ===')
    print(pivc.to_string())
    pivs = m.pivot_table(index='rule', columns='universe', values='sharpe_full').round(2)
    pivm = m.pivot_table(index='rule', columns='universe', values='mdd_full').round(2)
    print('\n=== Sharpe full ===')
    print(pivs.to_string())
    print('\n=== MDD full % ===')
    print(pivm.to_string())
    for u in ['U1_live_strict_current', 'U2_mv100_to0-100', 'U3_mv0_to0-100']:
        mm = m[m.universe == u][['rule', 'n', 'win', 'mean', 'pf', 't', 'mean_train', 'n_train',
                                 'mean_oos', 'n_oos', 'pf_oos', 'mean_1519', 'n_1519', 'mean_2426', 'n_2426',
                                 'cagr_full', 'mdd_full', 'sharpe_full', 'calmar_full',
                                 'cagr_oos_2022_2026', 'sharpe_oos_2022_2026']]
        print('\n###', u)
        print(mm.round(3).to_string(index=False))


if __name__ == '__main__':
    main()
