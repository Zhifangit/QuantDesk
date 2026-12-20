# -*- coding: utf-8 -*-
"""06_live_screen.py — 在 live 严格池（当前快照近似）上重跑风险过滤扫描，并与研究全池结果对齐。

live 池：当前 settings fmv_min=100, turnover 0.5–20, price 0-99999, abs(pct)<9.75, 名称剔除 ST/退；
在 live 池内重算 pick_rank（level→score→code），top10→A&F 得 329 行/277 个交易日（rk1=277）。
输出：live_risk_screen.csv, live_screen_summary.json, live_stability_top.csv
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, load, trade_stats, portfolio_periods
from live_lib import pool_codes, live_rank, base_flow
from rules_lib import build_rules

sys.stdout.reconfigure(encoding='utf-8')

PSTATS = ['full', 'train', 'oos', '1519', '2026', '2426']
BOUNDS = {
    'full': ('2015-01-01', '2026-12-31'),
    'train': ('2015-01-01', '2021-12-31'),
    'oos': ('2022-01-01', '2026-12-31'),
    '1519': ('2015-01-01', '2019-12-31'),
    '2026': ('2020-01-01', '2026-12-31'),
    '2426': ('2024-01-01', '2026-12-31'),
}


def pstats(sub):
    out = {}
    for k, (s, e) in BOUNDS.items():
        out[k] = trade_stats(sub.loc[(sub.sig_date >= s) & (sub.sig_date <= e), 'net3'])
    return out


def make_pool(df, **kw):
    codes = pool_codes(**kw)
    sub = live_rank(df, codes)
    base = base_flow(sub, K=10).sort_values(['buy_date', 'pr_live'], kind='mergesort').copy()
    base['rk'] = base.groupby('buy_date', sort=False).cumcount() + 1
    return base


def main():
    t0 = time.time()
    df = load()
    P = make_pool(df)  # strict live
    print('live strict pool rows', len(P), 'days', P.buy_date.nunique(), 'rk1', int((P.rk == 1).sum()))
    base_r1 = P[P.rk == 1]
    base_st = trade_stats(base_r1.net3)
    base_ps = pstats(base_r1)
    print('baseline', base_st, {k: (base_ps[k]['n'], base_ps[k]['mean']) for k in ['train', 'oos', '1519', '2426']})
    rules = build_rules()
    print('rules', len(rules))
    rows = []
    for rule in rules:
        m = rule['fn'](P).fillna(False).astype(bool).values
        s_all = P[m]
        if len(s_all) == 0:
            continue
        r1 = s_all.groupby('buy_date', sort=False).head(1)
        st = trade_stats(r1.net3); ps = pstats(r1)
        r = dict(family=rule['family'], rule=rule['name'], desc=rule['desc'],
                 n_all=len(s_all), mean_all=round(float(s_all.net3.mean()), 3),
                 n=st['n'], win=st['win'], mean=st['mean'], median=st['median'], pl=st['pl'],
                 pf=st['pf'], t=st['t'])
        for k in PSTATS:
            r['n_' + k] = ps[k]['n']; r['win_' + k] = ps[k]['win']; r['mean_' + k] = ps[k]['mean']
            r['pf_' + k] = ps[k]['pf']; r['t_' + k] = ps[k]['t']
        r['d_full'] = round(st['mean'] - base_st['mean'], 3) if st['mean'] is not None else None
        for k in ['train', 'oos', '1519', '2026', '2426']:
            r['d_' + k] = round((ps[k]['mean'] or 0) - base_ps[k]['mean'], 3) if ps[k]['n'] else None
        # protocol B: fixed original rk1
        sb = P[(P.rk == 1).values & m]
        stb = trade_stats(sb.net3); psb = pstats(sb)
        r.update(nB=stb['n'], winB=stb['win'], meanB=stb['mean'], pfB=stb['pf'], tB=stb['t'],
                 meanB_train=psb['train']['mean'], nB_train=psb['train']['n'],
                 meanB_oos=psb['oos']['mean'], nB_oos=psb['oos']['n'],
                 meanB_1519=psb['1519']['mean'], nB_1519=psb['1519']['n'],
                 meanB_2426=psb['2426']['mean'], nB_2426=psb['2426']['n'])
        rows.append(r)
    res = pd.DataFrame(rows)
    res['eligible'] = (res.n >= 80) & (res.n_oos >= 35)
    res['both_pos'] = (res.d_train > 0) & (res.d_oos > 0)
    res = res.sort_values('d_full', ascending=False)
    res.to_csv(os.path.join(OUT, 'live_risk_screen.csv'), index=False, encoding='utf-8-sig')
    bjson = dict(live_pool_rows=len(P), live_pool_days=int(P.buy_date.nunique()),
                 baseline_rank1=base_st, baseline_periods={k: base_ps[k] for k in PSTATS},
                 baseline_all=trade_stats(P.net3), n_rules_total=len(rules),
                 n_eligible=int(res.eligible.sum()),
                 n_eligible_both_pos=int((res.eligible & res.both_pos).sum()),
                 n_eligible_train_oos_1519_pos=int((res.eligible & (res.d_train > 0) & (res.d_oos > 0) & (res.d_1519 > 0)).sum()))
    json.dump(bjson, open(os.path.join(OUT, 'live_screen_summary.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('saved live_risk_screen.csv', res.shape, '%.1fs' % (time.time() - t0))
    pd.set_option('display.width', 500); pd.set_option('display.max_rows', 200); pd.set_option('display.max_columns', 70)
    cols = ['family', 'rule', 'n', 'win', 'mean', 'median', 'pl', 'pf', 't', 'd_full',
            'n_train', 'mean_train', 'd_train', 'n_oos', 'mean_oos', 'd_oos',
            'mean_1519', 'd_1519', 'mean_2426', 'd_2426', 'meanB', 'nB']
    print('\n=== TOP 40 all rules by d_full (live strict) ===')
    print(res[cols].head(40).to_string(index=False))
    print('\n=== eligible (n>=80,OOS>=35) + both train/OOS pos (live strict) ===')
    el = res[res.eligible & res.both_pos]
    print(el[cols].to_string(index=False))
    for fam, g in res.groupby('family'):
        ge = g[g.eligible]
        print('%-18s total=%3d eligible=%3d bothpos=%3d best_d_full=%s' % (
            fam, len(g), len(ge), int(ge.both_pos.sum()), round(float(ge.d_full.max()), 3) if len(ge) else None))


if __name__ == '__main__':
    main()
