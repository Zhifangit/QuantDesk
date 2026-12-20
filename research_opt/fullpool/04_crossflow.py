# -*- coding: utf-8 -*-
"""04_crossflow.py — 关键风险过滤规则在不同候选顺序/截断下的稳健性。

证明结论不是只在 top10-buyable→A&F 这一种口径上成立（或暴露其依赖）。
输出 crossflow.csv。
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, load, trade_stats

sys.stdout.reconfigure(encoding='utf-8')

FILTERS = {
    'none': lambda P: pd.Series(True, index=P.index),
    'ret60<=20': lambda P: P.ret60 <= 20,
    'ret60<=18': lambda P: P.ret60 <= 18,
    'ret60<=22': lambda P: P.ret60 <= 22,
    'vr<=4': lambda P: P.vol_ratio <= 4,
    'vr<=3': lambda P: P.vol_ratio <= 3,
    'atr<=5': lambda P: P.atr_pct <= 5,
    'ret60<=20&vr<=4': lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 4),
    'ret60<=20&vr<=3': lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3),
    'ret60<=20&atr<=5': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5),
    'ret60<=20&atr<=5&vr<=4': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 4),
    'ret60<=20&atr<=5&vr<=3': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 3),
    'ret60<=20&pos250>=0.7': lambda P: (P.ret60 <= 20) & (P.pos_in_250d >= 0.7),
    'ret60<=20&atr<=5&pos250>=0.7': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.pos_in_250d >= 0.7),
    'ret60<=20&zbr>=30': lambda P: (P.ret60 <= 20) & (P.zbr >= 30),
    'ret60<=20&hs_vol20<=20': lambda P: (P.ret60 <= 20) & (P.hs_vol20 <= 20),
}


def ev(name, flow, sub):
    """sub 已为按 (buy_date, 排序键) 排好的候选；取每日第一只。"""
    r = sub.groupby('buy_date', sort=False).head(1) if len(sub) else sub
    st = trade_stats(r.net3)
    tr = r[r.sig_date <= '2021-12-31']
    oos = r[r.sig_date >= '2022-01-01']
    y19 = r[r.sig_date <= '2019-12-31']
    y24 = r[r.sig_date >= '2024-01-01']
    return dict(flow=flow, rule=name, n=st['n'], win=st['win'], mean=st['mean'], pf=st['pf'],
                t=st['t'], mean_train=trade_stats(tr.net3)['mean'], n_train=len(tr),
                mean_oos=trade_stats(oos.net3)['mean'], n_oos=len(oos), pf_oos=trade_stats(oos.net3)['pf'],
                mean_1519=trade_stats(y19.net3)['mean'], n_1519=len(y19),
                mean_2426=trade_stats(y24.net3)['mean'], n_2426=len(y24))


def main():
    df = load()
    df = df.sort_values(['sig_date', 'pick_rank'], kind='mergesort').reset_index(drop=True)
    rows = []
    # Flow A K grid
    for K in [3, 5, 6, 8, 10, 12, 15, 20]:
        base = df[(df.pick_rank <= K) & df.A & df.F].sort_values(['buy_date', 'pick_rank'], kind='mergesort')
        for fn, f in FILTERS.items():
            sub = base[f(base).fillna(False).astype(bool).values]
            rows.append(ev('A_top%d' % K, fn, sub))
    # Flow A all topK rows (not only daily first) for K=10: all signals
    base10 = df[(df.pick_rank <= 10) & df.A & df.F].sort_values(['buy_date', 'pick_rank'], kind='mergesort')
    for fn, f in FILTERS.items():
        sub = base10[f(base10).fillna(False).astype(bool).values]
        if len(sub):
            st = trade_stats(sub.net3)
            rows.append(dict(flow='A_top10_all', rule=fn, n=st['n'], win=st['win'], mean=st['mean'],
                             pf=st['pf'], t=st['t'],
                             mean_train=trade_stats(sub[sub.sig_date <= '2021-12-31'].net3)['mean'],
                             n_train=len(sub[sub.sig_date <= '2021-12-31']),
                             mean_oos=trade_stats(sub[sub.sig_date >= '2022-01-01'].net3)['mean'],
                             n_oos=len(sub[sub.sig_date >= '2022-01-01']),
                             pf_oos=trade_stats(sub[sub.sig_date >= '2022-01-01'].net3)['pf'],
                             mean_1519=trade_stats(sub[sub.sig_date <= '2019-12-31'].net3)['mean'],
                             n_1519=len(sub[sub.sig_date <= '2019-12-31']),
                             mean_2426=trade_stats(sub[sub.sig_date >= '2024-01-01'].net3)['mean'],
                             n_2426=len(sub[sub.sig_date >= '2024-01-01'])))
    # Flow B2: F&A → score topK
    for K in [1, 5, 10]:
        base = df[df.F & df.A].sort_values(['buy_date', 'code'], kind='mergesort').sort_values(
            ['buy_date', 'score'], ascending=[True, False], kind='mergesort')
        base = base.copy()
        base['rk_score'] = base.groupby('buy_date', sort=False).cumcount() + 1
        base = base[base.rk_score <= K].sort_values(['buy_date', 'rk_score'], kind='mergesort')
        for fn, f in FILTERS.items():
            sub = base[f(base).fillna(False).astype(bool).values]
            if len(sub) == 0:
                continue
            rows.append(ev('B2_F&A_score_top%d' % K, fn, sub))
    # Flow B1 live approx: F → score top10 → A
    fb = df[df.F].sort_values(['buy_date', 'code'], kind='mergesort').sort_values(
        ['buy_date', 'score'], ascending=[True, False], kind='mergesort').copy()
    fb['rk_score'] = fb.groupby('buy_date', sort=False).cumcount() + 1
    base = fb[(fb.rk_score <= 10) & fb.A].sort_values(['buy_date', 'rk_score'], kind='mergesort')
    for fn, f in FILTERS.items():
        sub = base[f(base).fillna(False).astype(bool).values]
        rows.append(ev('B1_live_F_top10score_A', fn, sub))
    # F&A all (no top10) score daily first
    base = df[df.F & df.A].sort_values(['buy_date', 'code'], kind='mergesort').sort_values(
        ['buy_date', 'score'], ascending=[True, False], kind='mergesort')
    for fn, f in FILTERS.items():
        sub = base[f(base).fillna(False).astype(bool).values]
        rows.append(ev('B2_F&A_nofilter_daily_score1', fn, sub))
    # F all -> topK by score -> A (B1) rank1 only-if-top1-through? skip
    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(OUT, 'crossflow.csv'), index=False, encoding='utf-8-sig')
    pd.set_option('display.width', 500); pd.set_option('display.max_rows', 400); pd.set_option('display.max_columns', 30)
    print(res[res.flow.isin(['A_top10', 'A_top10_all', 'A_top8', 'A_top12', 'A_top5', 'A_top15'])].pivot_table(
        index='rule', columns='flow', values='mean').round(3).to_string())
    print('\n=== OOS mean ===')
    print(res[res.flow.isin(['A_top10', 'A_top10_all', 'A_top8', 'A_top12', 'A_top5', 'A_top15'])].pivot_table(
        index='rule', columns='flow', values='mean_oos').round(3).to_string())
    print('\n=== K=10 mean / OOS / n for each rule ===')
    print(res[res.flow == 'A_top10'][['rule', 'n', 'win', 'mean', 'pf', 't', 'mean_train', 'n_train',
                                      'mean_oos', 'n_oos', 'pf_oos', 'mean_1519', 'n_1519', 'mean_2426', 'n_2426']].round(3).to_string(index=False))
    print('\n=== Other flows: n / mean / OOS mean ===')
    oth = res[~res.flow.str.startswith('A_top') | (res.flow == 'A_top10_all')]
    print(oth.pivot_table(index='rule', columns='flow', values='mean').round(3).to_string())
    print('\n=== B2 / B1 n ===')
    print(oth[oth.rule == 'none'][['flow', 'n', 'mean', 'mean_oos']].round(3).to_string(index=False))


if __name__ == '__main__':
    main()
