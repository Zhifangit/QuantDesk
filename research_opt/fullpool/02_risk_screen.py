# -*- coding: utf-8 -*-
"""02_risk_screen.py — 在 top10-buyable→A&F（357/305 基准池）上做单条件 + 组合风险过滤扫描。

协议 A（主）：在 357 池上应用规则后，按 pick_rank 重新取每日第一只（rk1）。
协议 B（辅）：固定基准原 rk1（305）再叠加规则（不补位）。
输出 risk_screen.csv / risk_screen_summary.json
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, load, trade_stats, yearly_trade_stats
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


def pstats(sub, col='net3'):
    out = {}
    for k, (s, e) in BOUNDS.items():
        m = (sub.sig_date >= s) & (sub.sig_date <= e)
        st = trade_stats(sub.loc[m, col])
        out[k] = st
    return out


def record(family, name, desc, sub_all, sub_r1, base_r1, base_all):
    r = dict(family=family, rule=name, desc=desc)
    # protocol A: rank1 recomputed
    st = trade_stats(sub_r1.net3)
    ps = pstats(sub_r1)
    r['n_all'] = len(sub_all)
    r['mean_all'] = round(float(sub_all.net3.mean()), 3) if len(sub_all) else None
    r['n'] = st['n']
    r['win'] = st['win']
    r['mean'] = st['mean']
    r['median'] = st['median']
    r['pl'] = st['pl']
    r['pf'] = st['pf']
    r['t'] = st['t']
    r['avgwin'] = st['avgwin']
    r['avgloss'] = st['avgloss']
    for k in PSTATS:
        r['n_' + k] = ps[k]['n']
        r['win_' + k] = ps[k]['win']
        r['mean_' + k] = ps[k]['mean']
        r['pf_' + k] = ps[k]['pf']
        r['t_' + k] = ps[k]['t']
    r['d_full'] = round(st['mean'] - base_r1['mean'], 3) if st['mean'] is not None else None
    r['d_train'] = round((ps['train']['mean'] or 0) - (base_r1['train']['mean'] or 0), 3) if ps['train']['n'] else None
    r['d_oos'] = round((ps['oos']['mean'] or 0) - (base_r1['oos']['mean'] or 0), 3) if ps['oos']['n'] else None
    r['d_1519'] = round((ps['1519']['mean'] or 0) - (base_r1['1519']['mean'] or 0), 3) if ps['1519']['n'] else None
    r['d_2026'] = round((ps['2026']['mean'] or 0) - (base_r1['2026']['mean'] or 0), 3) if ps['2026']['n'] else None
    r['d_2426'] = round((ps['2426']['mean'] or 0) - (base_r1['2426']['mean'] or 0), 3) if ps['2426']['n'] else None
    # drops
    r['dropped_all'] = len(base_all) - len(sub_all)
    r['days_kept'] = int(sub_r1.buy_date.nunique())
    # protocol B: fixed original rk1
    stb = trade_stats(sub_r1_b.net3) if False else None
    return r


def main():
    t0 = time.time()
    df = load()
    P = df[df.F & df.A & df.in_top10].sort_values(['buy_date', 'pick_rank'], kind='mergesort').copy()
    P['rk'] = P.groupby('buy_date', sort=False).cumcount() + 1
    base_all = P
    base_r1 = P[P.rk == 1]
    base_r1_all = P.groupby('buy_date', sort=False).head(1)  # same
    # baseline record using dummy rule
    def base_stats(sub):
        st = trade_stats(sub.net3)
        ps = pstats(sub)
        return dict(n=st['n'], win=st['win'], mean=st['mean'], pf=st['pf'], t=st['t'],
                    **{k: ps[k] for k in PSTATS})
    bA = base_stats(base_r1)
    bB = base_stats(base_r1)
    print('baseline rank1', bA['n'], bA['mean'], bA['pf'], bA['t'],
          {k: (bA[k]['n'], bA[k]['mean']) for k in ['train', 'oos', '1519', '2426']})
    print('baseline all  ', len(base_all), round(base_all.net3.mean(), 3), trade_stats(base_all.net3)['pf'])

    rules = build_rules()
    print('rules:', len(rules), pd.Series([r['family'] for r in rules]).value_counts().to_dict())
    rows = []
    for i, rule in enumerate(rules):
        m = rule['fn'](P).fillna(False).astype(bool).values
        sub_all = P[m]
        if len(sub_all) == 0:
            continue
        sub_r1 = sub_all.groupby('buy_date', sort=False).head(1)
        # protocol A
        r = dict(family=rule['family'], rule=rule['name'], desc=rule['desc'])
        st = trade_stats(sub_r1.net3)
        ps = pstats(sub_r1)
        r.update(n_all=len(sub_all), mean_all=round(float(sub_all.net3.mean()), 3))
        r.update(n=st['n'], win=st['win'], mean=st['mean'], median=st['median'], pl=st['pl'],
                 pf=st['pf'], t=st['t'], avgwin=st['avgwin'], avgloss=st['avgloss'])
        for k in PSTATS:
            r['n_' + k] = ps[k]['n']; r['win_' + k] = ps[k]['win']; r['mean_' + k] = ps[k]['mean']
            r['pf_' + k] = ps[k]['pf']; r['t_' + k] = ps[k]['t']
        r['d_full'] = round(st['mean'] - bA['mean'], 3) if st['mean'] is not None else None
        r['d_train'] = round((ps['train']['mean'] or 0) - bA['train']['mean'], 3) if ps['train']['n'] else None
        r['d_oos'] = round((ps['oos']['mean'] or 0) - bA['oos']['mean'], 3) if ps['oos']['n'] else None
        r['d_1519'] = round((ps['1519']['mean'] or 0) - bA['1519']['mean'], 3) if ps['1519']['n'] else None
        r['d_2026'] = round((ps['2026']['mean'] or 0) - bA['2026']['mean'], 3) if ps['2026']['n'] else None
        r['d_2426'] = round((ps['2426']['mean'] or 0) - bA['2426']['mean'], 3) if ps['2426']['n'] else None
        r['dropped_all'] = len(base_all) - len(sub_all)
        r['days_kept'] = int(sub_r1.buy_date.nunique())
        # protocol B
        mB = m & (P.rk == 1).values
        sb = P[mB]
        stb = trade_stats(sb.net3)
        psb = pstats(sb)
        r.update(nB=stb['n'], winB=stb['win'], meanB=stb['mean'], pfB=stb['pf'], tB=stb['t'],
                 meanB_train=psb['train']['mean'], nB_train=psb['train']['n'],
                 meanB_oos=psb['oos']['mean'], nB_oos=psb['oos']['n'],
                 pfB_oos=psb['oos']['pf'], meanB_1519=psb['1519']['mean'], nB_1519=psb['1519']['n'],
                 meanB_2426=psb['2426']['mean'], nB_2426=psb['2426']['n'])
        rows.append(r)
    res = pd.DataFrame(rows)
    res['eligible'] = (res.n >= 100) & (res.n_oos >= 40)
    res['both_pos'] = (res.d_train > 0) & (res.d_oos > 0)
    res = res.sort_values('d_full', ascending=False)
    res.to_csv(os.path.join(OUT, 'risk_screen.csv'), index=False, encoding='utf-8-sig')
    # baseline json
    bjson = dict(
        baseline_rank1=trade_stats(base_r1.net3),
        baseline_periods={k: bA[k] for k in PSTATS},
        baseline_all=trade_stats(base_all.net3),
        n_rules_total=len(rules),
        families=pd.Series([r['family'] for r in rules]).value_counts().to_dict(),
        n_eligible=int(res.eligible.sum()),
        n_eligible_both_pos=int((res.eligible & res.both_pos).sum()),
        n_eligible_train_oos_1519_pos=int((res.eligible & (res.d_train > 0) & (res.d_oos > 0) & (res.d_1519 > 0)).sum()),
    )
    json.dump(bjson, open(os.path.join(OUT, 'risk_screen_baseline.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('saved risk_screen.csv', res.shape, '%.1fs' % (time.time() - t0))
    pd.set_option('display.width', 400)
    pd.set_option('display.max_columns', 60)
    pd.set_option('display.max_rows', 300)
    show_cols = ['family', 'rule', 'n', 'win', 'mean', 'median', 'pl', 'pf', 't', 'd_full',
                 'n_train', 'mean_train', 'd_train', 'n_oos', 'mean_oos', 'd_oos', 'mean_1519',
                 'd_1519', 'mean_2426', 'd_2426', 'meanB', 'd_full']
    # protocol B delta full
    res['d_fullB'] = (res.meanB - 1.301).round(3)
    show_cols[-1] = 'd_fullB'
    print('\n=== TOP 45 by full delta (all rules) ===')
    print(res[show_cols].head(45).to_string(index=False))
    print('\n=== eligible (n>=100, OOS>=40) & both train/OOS positive; sorted by d_full ===')
    el = res[res.eligible & res.both_pos].sort_values('d_full', ascending=False)
    print(el[show_cols].to_string(index=False))
    print('\n=== by family: how many eligible, both_pos, mean d_full ===')
    for fam, g in res.groupby('family'):
        ge = g[g.eligible]
        print('%-20s total=%3d eligible=%3d both_pos=%3d best_d_full=%s' % (
            fam, len(g), len(ge), int((ge.both_pos).sum()),
            round(float(ge.d_full.max()), 3) if len(ge) else None))


if __name__ == '__main__':
    main()
