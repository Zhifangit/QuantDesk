# -*- coding: utf-8 -*-
"""07_alt_order_level.py — 其他排序 / level 拆分 / 观望候选是否纳入。

1) 在 top10-buyable→A&F 池（357 行/305 日）上，把“每日第一只”的排序键从 pick_rank 换成
   各单因子或组合分数（只影响同日多只候选的日子）。
2) 在 F&A 全池（1645 行/848 日）上，用不同排序键取每日第一只（先过滤口径的另一种排序）。
3) 在 F 全池上“按 key 取每日 top10 → A → 每日首只/全部”（先过滤 live 口径的改排序）。
4) level 拆分：仅轻仓/仅满仓/去掉 level 优先级。
5) 观望候选：top10-buyable→F 中按 auction_verdict/tag 分组的收益，以及放宽竞价纳入观望的效果。
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, load, trade_stats, portfolio_periods

sys.stdout.reconfigure(encoding='utf-8')


def zs(s):
    s = pd.to_numeric(s, errors='coerce')
    return (s - s.mean()) / s.std()


def add_keys(df):
    d = df.copy()
    d['comp_quality'] = zs(d.score) - zs(d.ret60) - zs(d.atr_pct) - zs(d.vol_ratio)
    d['comp_trend'] = zs(d.score) - zs(d.ret60) + zs(d.ret20) + zs(d.pos_in_250d)
    d['comp_lowvol'] = -zs(d.atr_pct) - zs(d.vol_ratio) - zs(d.ret5)
    d['comp_score_ret60'] = zs(d.score) - zs(d.ret60)
    d['comp_score_atr'] = zs(d.score) - zs(d.atr_pct)
    d['comp_antichase'] = -zs(d.ret60) - zs(d.ret20) - zs(d.rsi6)
    d['comp_pos250_ret60'] = zs(d.pos_in_250d) - zs(d.ret60) - zs(d.atr_pct)
    return d


KEYS = [
    ('pick_rank(基准)', 'pick_rank', True),
    ('score_desc', 'score', False),
    ('ret60_asc', 'ret60', True),
    ('ret60_desc', 'ret60', False),
    ('pos250_desc', 'pos_in_250d', False),
    ('pos250_asc', 'pos_in_250d', True),
    ('vr_asc', 'vol_ratio', True),
    ('vr_desc', 'vol_ratio', False),
    ('atr_asc', 'atr_pct', True),
    ('atr_desc', 'atr_pct', False),
    ('rsi6_asc', 'rsi6', True),
    ('rsi6_desc', 'rsi6', False),
    ('day_close_pos_desc', 'day_close_pos', False),
    ('day_close_pos_asc', 'day_close_pos', True),
    ('amount_desc', 'amount', False),
    ('amount_asc', 'amount', True),
    ('rr_now_desc', 'rr_now', False),
    ('ret20_desc', 'ret20', False),
    ('ret20_asc', 'ret20', True),
    ('pct_chg_asc', 'pct_chg', True),
    ('pct_chg_desc', 'pct_chg', False),
    ('big_day_age_asc', 'big_day_age', True),
    ('big_day_age_desc', 'big_day_age', False),
    ('comp_quality', 'comp_quality', False),
    ('comp_trend', 'comp_trend', False),
    ('comp_lowvol', 'comp_lowvol', False),
    ('comp_score_ret60', 'comp_score_ret60', False),
    ('comp_score_atr', 'comp_score_atr', False),
    ('comp_antichase', 'comp_antichase', False),
    ('comp_pos250_ret60', 'comp_pos250_ret60', False),
]


def daily_first_by(df, key, asc):
    s = df.sort_values(['buy_date', key, 'pick_rank'], ascending=[True, asc, True], kind='mergesort')
    return s.groupby('buy_date', sort=False).head(1)


def stat_row(name, sub, base_mean=None):
    st = trade_stats(sub.net3)
    tr = sub[sub.sig_date <= '2021-12-31']; oos = sub[sub.sig_date >= '2022-01-01']
    y19 = sub[sub.sig_date <= '2019-12-31']; y24 = sub[sub.sig_date >= '2024-01-01']
    p = portfolio_periods(sub)
    return dict(key=name, n=st['n'], win=st['win'], mean=st['mean'], median=st['median'], pl=st['pl'],
                pf=st['pf'], t=st['t'], mean_train=trade_stats(tr.net3)['mean'], n_train=len(tr),
                mean_oos=trade_stats(oos.net3)['mean'], n_oos=len(oos), pf_oos=trade_stats(oos.net3)['pf'],
                mean_1519=trade_stats(y19.net3)['mean'], mean_2426=trade_stats(y24.net3)['mean'],
                cagr=p['full']['cagr'], mdd=p['full']['mdd'], sharpe=p['full']['sharpe'],
                calmar=p['full']['calmar'], cagr_oos=p['oos_2022_2026']['cagr'],
                sharpe_oos=p['oos_2022_2026']['sharpe'])


def main():
    df = add_keys(load())
    pd.set_option('display.width', 500); pd.set_option('display.max_rows', 300); pd.set_option('display.max_columns', 40)

    # ---------- 1) P pool alternative ordering
    P = df[df.F & df.A & df.in_top10].sort_values(['buy_date', 'pick_rank'], kind='mergesort').copy()
    P['rk'] = P.groupby('buy_date', sort=False).cumcount() + 1
    rows = []
    base_picks = set(P[P.rk == 1].index)
    for name, col, asc in KEYS:
        r1 = daily_first_by(P, col, asc)
        r = stat_row(name, r1)
        r['changed_days'] = int(len(set(r1.index) - base_picks))
        rows.append(r)
    altP = pd.DataFrame(rows)
    altP.to_csv(os.path.join(OUT, 'alt_order_pool.csv'), index=False, encoding='utf-8-sig')
    print('=== 1) top10-buyable→A&F 内改排序（每日第一只，n=305 日）===')
    print(altP[['key', 'changed_days', 'n', 'win', 'mean', 'median', 'pf', 't', 'mean_train', 'mean_oos',
                'mean_1519', 'mean_2426', 'cagr', 'mdd', 'sharpe', 'calmar']].round(3).to_string(index=False))

    # ---------- 2) F&A full pool daily first by key
    FA = df[df.F & df.A].copy()
    rows = []
    for name, col, asc in KEYS:
        if col == 'pick_rank':
            continue
        r1 = daily_first_by(FA, col, asc)
        r = stat_row(name, r1)
        rows.append(r)
    altFA = pd.DataFrame(rows)
    altFA.to_csv(os.path.join(OUT, 'alt_order_fullFA.csv'), index=False, encoding='utf-8-sig')
    print('\n=== 2) F&A 全池（1645 行/848 日）按不同键取每日第一只 ===')
    print(altFA[['key', 'n', 'win', 'mean', 'median', 'pf', 't', 'mean_train', 'mean_oos',
                 'mean_1519', 'mean_2426', 'cagr', 'mdd', 'sharpe', 'calmar']].round(3).to_string(index=False))

    # ---------- 3) F full pool → daily top10 by key → A → all / daily first
    F = df[df.F].copy()
    rows = []
    for name, col, asc in KEYS:
        if col == 'pick_rank':
            continue
        s = F.sort_values(['buy_date', col, 'pick_rank'], ascending=[True, asc, True], kind='mergesort')
        s = s.assign(rk=s.groupby('buy_date', sort=False).cumcount() + 1)
        s = s[(s.rk <= 10) & s.A]
        for scope, sub in [('all', s), ('rk1', s.groupby('buy_date', sort=False).head(1))]:
            r = stat_row(name, sub)
            r['scope'] = scope
            rows.append(r)
    altF = pd.DataFrame(rows)
    altF.to_csv(os.path.join(OUT, 'alt_order_B1.csv'), index=False, encoding='utf-8-sig')
    print('\n=== 3) F → 按 key 取每日 top10 → A：all / 每日首只 ===')
    print(altF[altF.scope == 'all'][['key', 'n', 'win', 'mean', 'pf', 'mean_oos', 'cagr', 'mdd', 'sharpe']].round(3).to_string(index=False))
    print('--- rk1 ---')
    print(altF[altF.scope == 'rk1'][['key', 'n', 'win', 'mean', 'pf', 'mean_oos', 'cagr', 'mdd', 'sharpe']].round(3).to_string(index=False))

    # ---------- 4) level split
    print('\n=== 4) level / 排序优先级 ===')
    rows = []
    sub = P[P.rk == 1]
    for lv, g in sub.groupby('level'):
        st = trade_stats(g.net3)
        rows.append(dict(strategy='top10→A&F rk1 内 %s' % lv, n=st['n'], win=st['win'], mean=st['mean'],
                         pf=st['pf'], t=st['t'],
                         mean_oos=trade_stats(g[g.sig_date >= '2022-01-01'].net3)['mean'],
                         n_oos=len(g[g.sig_date >= '2022-01-01']),
                         mean_1519=trade_stats(g[g.sig_date <= '2019-12-31'].net3)['mean']))
    for scope, g in [('全部357', P), ('rk1 305', P[P.rk == 1])]:
        for lv in ['轻仓尝试', '满仓猛干']:
            gg = g[g.level == lv]
            st = trade_stats(gg.net3)
            rows.append(dict(strategy='%s 仅%s（all rows口径）' % (scope, lv), n=st['n'], win=st['win'],
                             mean=st['mean'], pf=st['pf'], t=st['t'],
                             mean_oos=trade_stats(gg[gg.sig_date >= '2022-01-01'].net3)['mean'],
                             n_oos=len(gg[gg.sig_date >= '2022-01-01']),
                             mean_1519=trade_stats(gg[gg.sig_date <= '2019-12-31'].net3)['mean']))
    levdf = pd.DataFrame(rows)
    print(levdf.round(3).to_string(index=False))

    # full flow variants by level: only light / only full (F&A full pool, and topK)
    rows = []
    variants = [
        ('top10(全level pick)→A&F', 'base', None, None),
        ('仅轻仓: 轻仓内score top10 → A&F', 'lv', '轻仓尝试', 10),
        ('仅轻仓: 轻仓内score top8 → A&F', 'lv', '轻仓尝试', 8),
        ('仅轻仓: 轻仓内score top5 → A&F', 'lv', '轻仓尝试', 5),
        ('仅满仓: 满仓内score top10→A&F', 'lv', '满仓猛干', 10),
        ('全可买档纯score top10→A&F(无level优先)', 'score', None, None),
        ('top10→A&F 去掉满仓', 'base', None, None),
        ('top10→A&F 只留满仓', 'base', None, None),
    ]
    for label, kind, lv, K in variants:
        if kind == 'base':
            if '去掉满仓' in label:
                sub = P[(P.level == '轻仓尝试') & (P.rk == 1)]
            elif '只留满仓' in label:
                sub = P[(P.level == '满仓猛干') & (P.rk == 1)]
            else:
                sub = P[P.rk == 1]
        elif kind == 'lv':
            q = df[df.level == lv].copy()
            q['rk_lv'] = q.sort_values(['sig_date', 'score', 'code'], ascending=[True, False, True],
                                       kind='mergesort').groupby('sig_date', sort=False).cumcount() + 1
            sub = q[(q.rk_lv <= K) & q.A & q.F].sort_values(['buy_date', 'sig_date', 'rk_lv'], kind='mergesort')
            sub = sub.groupby('buy_date', sort=False).head(1)
        elif kind == 'score':
            q = df.sort_values(['sig_date', 'code'], kind='mergesort').sort_values(
                ['sig_date', 'score'], ascending=[True, False], kind='mergesort').copy()
            q['rk_s'] = q.groupby('sig_date', sort=False).cumcount() + 1
            sub = q[(q.rk_s <= 10) & q.A & q.F].sort_values(['buy_date', 'rk_s'], kind='mergesort')
            sub = sub.groupby('buy_date', sort=False).head(1)
        st = trade_stats(sub.net3)
        rows.append(dict(strategy=label, n=st['n'], win=st['win'], mean=st['mean'], median=st['median'],
                         pf=st['pf'], t=st['t'],
                         mean_train=trade_stats(sub[sub.sig_date <= '2021-12-31'].net3)['mean'],
                         mean_oos=trade_stats(sub[sub.sig_date >= '2022-01-01'].net3)['mean'],
                         n_oos=len(sub[sub.sig_date >= '2022-01-01']),
                         mean_1519=trade_stats(sub[sub.sig_date <= '2019-12-31'].net3)['mean'],
                         mean_2426=trade_stats(sub[sub.sig_date >= '2024-01-01'].net3)['mean']))
    levflow = pd.DataFrame(rows)
    levflow.to_csv(os.path.join(OUT, 'level_flows.csv'), index=False, encoding='utf-8-sig')
    print('\n=== 4b) level 作为候选定义/优先级 的流程对照（rk1）===')
    print(levflow.round(3).to_string(index=False))

    # ---------- 5) 观望候选
    print('\n=== 5) top10-buyable→F 内按竞价结果/tag 分组（未加 A 的池子） ===')
    T10F = df[(df.pick_rank <= 10) & df.F].copy()
    g = T10F.groupby(['auction_verdict', 'tag'], dropna=False).agg(
        n=('net3', 'size'), win=('net3', lambda x: round((x > 0).mean() * 100, 1)),
        mean=('net3', 'mean'), median=('net3', 'median'),
        oos_mean=('net3', lambda x: x[T10F.loc[x.index, 'sig_date'] >= '2022-01-01'].mean()),
        add_net3=('net3', 'sum')).round(3).reset_index()
    print(g.to_string(index=False))
    g.to_csv(os.path.join(OUT, 'auction_tags_top10F.csv'), index=False, encoding='utf-8-sig')
    # by verdict only
    print(T10F.groupby('auction_verdict').net3.agg(['count', 'mean', 'median']).round(3))
    # 纳入观望: 在 top10→F 中，竞价通过 或 观望且 rr_now/rr_zone 高
    rows = []
    for lab, m in [
        ('仅A（基准 top10→F→A）', T10F.A),
        ('A + 观望全部', T10F.A | T10F.auction_verdict.eq('观望')),
        ('A + 观望且rr_now>=1.8', T10F.A | (T10F.auction_verdict.eq('观望') & (T10F.rr_now >= 1.8))),
        ('A + 观望且rr_zone>=3.2', T10F.A | (T10F.auction_verdict.eq('观望') & (T10F.rr_zone >= 3.2))),
        ('A + 观望zone_weak', T10F.A | T10F.tag.eq('zone_weak')),
        ('A + 观望below_zone', T10F.A | T10F.tag.eq('below_zone')),
        ('A + 观望over_buy', T10F.A | T10F.tag.eq('over_buy')),
        ('A + 观望chase_abort', T10F.A | T10F.tag.eq('chase_abort')),
        ('仅观望', T10F.auction_verdict.eq('观望')),
    ]:
        s = T10F[m.values].sort_values(['buy_date', 'pick_rank'], kind='mergesort')
        r1 = s.groupby('buy_date', sort=False).head(1)
        st = trade_stats(r1.net3)
        rows.append(dict(rule=lab, n_days=st['n'], n_all=len(s), win=st['win'], mean=st['mean'],
                         pf=st['pf'], t=st['t'],
                         mean_train=trade_stats(r1[r1.sig_date <= '2021-12-31'].net3)['mean'],
                         mean_oos=trade_stats(r1[r1.sig_date >= '2022-01-01'].net3)['mean'],
                         n_oos=len(r1[r1.sig_date >= '2022-01-01'])))
    rel = pd.DataFrame(rows)
    rel.to_csv(os.path.join(OUT, 'auction_relax.csv'), index=False, encoding='utf-8-sig')
    print('\n=== 5b) 放宽竞价纳入观望（top10→F→每日首只）===')
    print(rel.round(3).to_string(index=False))


if __name__ == '__main__':
    main()
