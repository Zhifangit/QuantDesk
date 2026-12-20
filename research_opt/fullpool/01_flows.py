# -*- coding: utf-8 -*-
"""01_flows.py — 全候选池：候选/排序/截断顺序的系统对照。

产出：
  flows_master.csv      每个流程 × 口径(all/rank1) 的逐笔全样本/子区间/组合指标
  flows_yearly.csv      每个流程的逐年逐笔（rank1 口径）
  flows_portfolio.csv   每个流程的组合逐年收益
  flows_summary.json    关键数字机读版
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (OUT, PERIODS, PORT_PERIODS, load, trade_stats, period_trade_stats,
                    yearly_trade_stats, portfolio_periods)

sys.stdout.reconfigure(encoding='utf-8')


def daily_first(sub, order_cols=('buy_date', 'ord')):
    """按给定排序后的每日第一只（要求 sub 已按 order_cols 排序）。"""
    if len(sub) == 0:
        return sub
    s = sub.sort_values(list(order_cols), kind='mergesort')
    s = s[s.groupby('buy_date', sort=False).cumcount() == 0]
    return s


def make(sub, sort_cols=('buy_date', 'ord')):
    """返回 (all, rank1)。"""
    s = sub.sort_values(list(sort_cols), kind='mergesort').copy()
    r1 = s[s.groupby('buy_date', sort=False).cumcount() == 0]
    return s, r1


def rec(family, name, all_df, rk1_df, note=''):
    """生成 all / rank1 两个 scope 的完整评估记录。"""
    rows = []
    for scope, sub in [('all', all_df), ('rk1', rk1_df)]:
        st = trade_stats(sub['net3'])
        pst = period_trade_stats(sub, 'net3')
        pf = portfolio_periods(sub)
        r = dict(family=family, name=name, scope=scope, note=note, n=st['n'], win=st['win'],
                 mean=st['mean'], median=st['median'], pl=st['pl'], pf=st['pf'], t=st['t'],
                 avgwin=st['avgwin'], avgloss=st['avgloss'])
        for p in ['train_2015_2021', 'oos_2022_2026', '2015_2019', '2020_2026', '2024_2026']:
            r['n_' + p] = pst[p]['n']
            r['win_' + p] = pst[p]['win']
            r['mean_' + p] = pst[p]['mean']
            r['pf_' + p] = pst[p]['pf']
            r['t_' + p] = pst[p]['t']
        for p in PORT_PERIODS:
            r['cagr_' + p] = pf[p]['cagr']
            r['mdd_' + p] = pf[p]['mdd']
            r['sharpe_' + p] = pf[p]['sharpe']
            r['calmar_' + p] = pf[p]['calmar']
            r['pn_' + p] = pf[p]['n']
        r['final_full'] = pf['full']['final']
        rows.append(r)
    return rows


def main():
    df = load()
    rows = []
    yr_rows = []
    pf_rows = []

    def add(family, name, all_df, rk1_df, note=''):
        rr = rec(family, name, all_df, rk1_df, note)
        rows.extend(rr)
        y = yearly_trade_stats(rk1_df, 'net3')
        y['family'] = family
        y['name'] = name
        y['scope'] = 'rk1'
        yr_rows.append(y)
        for scope, sub in [('all', all_df), ('rk1', rk1_df)]:
            pfs = portfolio_periods(sub)
            for p in PORT_PERIODS:
                d = dict(family=family, name=name, scope=scope, period=p)
                d.update({k: v for k, v in pfs[p].items() if k != 'yearly'})
                d['yearly'] = json.dumps(pfs[p]['yearly'], ensure_ascii=False)
                pf_rows.append(d)

    # ---------------- 基线：flow A 即 topK among all buyable → A & F → 每日第一 / 全部
    # ---------------- 0. 参考：全候选池不做任何截断/排序（F&A 全部）
    allfa = df[df.F & df.A].copy()
    a_all, a_r1 = make(allfa, ('buy_date', 'pick_rank'))   # pick 顺序的每日第一
    add('ref', 'F&A 全部（不截断，pick顺序）', a_all, a_r1, '全候选池通过三道过滤+竞价')
    s_all, s_r1 = make(allfa, ('buy_date', 'score'))
    # 用 score 排名（同分按 code）；先按 code 再稳定按 score 降序
    tmp = allfa.sort_values(['buy_date', 'code'], kind='mergesort').sort_values(
        ['buy_date', 'score'], ascending=[True, False], kind='mergesort')
    s_r1 = tmp.groupby('buy_date', sort=False).head(1)
    add('ref', 'F&A 全部（不截断，score顺序）', s_all, s_r1, '当前全候选池先过滤口径，不截断')

    # ---------------- Flow A: top-K among all buyable（pick 顺序）→ A & F → 每日第一 / 全部
    for K in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25, 30]:
        sub = df[(df.pick_rank <= K) & df.A & df.F].copy()
        sa, sr = make(sub, ('buy_date', 'pick_rank'))
        add('A_topK_pick', 'top%d→A&F' % K, sa, sr, '全市场可买档按(level,score,code)取topK→竞价通过&三道过滤')

    # A 变体：top-K→F（不过竞价）每日第一/全部（研究对照用）
    for K in [5, 10]:
        sub = df[(df.pick_rank <= K) & df.F].copy()
        sa, sr = make(sub, ('buy_date', 'pick_rank'))
        add('A_variant', 'top%d→F(无竞价)' % K, sa, sr, '不做竞价确认，仅用于对照')

    # A 变体：top-K→A（不过三道过滤）
    for K in [5, 10]:
        sub = df[(df.pick_rank <= K) & df.A].copy()
        sa, sr = make(sub, ('buy_date', 'pick_rank'))
        add('A_variant', 'top%d→A(无F)' % K, sa, sr, '竞价通过但不过三道过滤')

    # ---------------- Flow B1: 当前 live 近似 —— 先 F → 每日按 score 取 top-K → 其中 A 的候选
    fpool = df[df.F].sort_values(['buy_date', 'code'], kind='mergesort').sort_values(
        ['buy_date', 'score'], ascending=[True, False], kind='mergesort').copy()
    fpool['rk_score'] = fpool.groupby('buy_date', sort=False).cumcount() + 1
    for K in [1, 2, 3, 5, 10]:
        sub = fpool[(fpool.rk_score <= K) & fpool.A]
        sa = sub.sort_values(['buy_date', 'rk_score'], kind='mergesort').copy()
        sa['ord'] = sa['rk_score']
        sr = sa[sa.groupby('buy_date', sort=False).cumcount() == 0]
        add('B1_live', 'F→score top%d→A（全部/当日首只）' % K, sa, sr,
            '先三道过滤→每日按score取topK→其中竞价通过；当前live近似')
    # B1 变体：必须 rk_score==1 且竞价通过才买（“只买最高分那只”）
    top1 = fpool[(fpool.rk_score == 1) & fpool.A].copy()
    add('B1_live', 'F→score top1→A（仅最高分通过才买）', top1, top1,
        '每日先过滤后最高分者若竞价不通过则空仓')

    # ---------------- Flow B2: F&A → 按 score 取 top-K（先竞价再 score 截断）
    fa = df[df.F & df.A].sort_values(['buy_date', 'code'], kind='mergesort').sort_values(
        ['buy_date', 'score'], ascending=[True, False], kind='mergesort').copy()
    fa['rk_score'] = fa.groupby('buy_date', sort=False).cumcount() + 1
    for K in [1, 2, 3, 5, 8, 10, 15, 20]:
        sub = fa[fa.rk_score <= K]
        sa, sr = make(sub, ('buy_date', 'rk_score'))
        add('B2_filterfirst', 'F&A→score top%d' % K, sa, sr,
            '先三道过滤+竞价，再按score取每日topK')

    # ---------------- Flow C: 先过滤（F&A）再按 score 门槛
    for th in [60, 65, 70, 75, 80, 85, 90]:
        sub = fa[fa.score >= th]
        sa, sr = make(sub, ('buy_date', 'rk_score'))
        add('C_score_threshold', 'F&A & score>=%d' % th, sa, sr, '先过滤+竞价后按 score 门槛')

    # ---------------- 仅轻仓 / 仅满仓 / 去满仓后的 score 排序
    # 轻仓优先（score-only）topK 全可买档 → A&F；与 pick 顺序不同在于满仓是否被优先
    sc = df.sort_values(['sig_date', 'code'], kind='mergesort').sort_values(
        ['sig_date', 'score'], ascending=[True, False], kind='mergesort').copy()
    sc['rank_score_all'] = sc.groupby('sig_date', sort=False).cumcount() + 1
    for K in [5, 8, 10, 15]:
        sub = sc[(sc.rank_score_all <= K) & sc.A & sc.F]
        sa, sr = make(sub, ('buy_date', 'rank_score_all'))
        add('D_score_only_topK', '全可买档按score取top%d→A&F' % K, sa, sr,
            '忽略level优先级，纯score排序')
    for lv in ['轻仓尝试', '满仓猛干']:
        sub = df[(df.level == lv) & df.A & df.F]
        sa, sr = make(sub, ('buy_date', 'pick_rank'))
        add('E_level', '%s→A&F（不截断）' % lv, sa, sr, '按level拆分')
    # 仅轻仓的 pick_rank 需要重算：在轻仓内部按 score,code 排名
    q = df[df.level == '轻仓尝试'].sort_values(['sig_date', 'code'], kind='mergesort').sort_values(
        ['sig_date', 'score'], ascending=[True, False], kind='mergesort').copy()
    q['rank_light'] = q.groupby('sig_date', sort=False).cumcount() + 1
    for K in [5, 8, 10, 15]:
        sub = q[(q.rank_light <= K) & q.A & q.F]
        sa, sr = make(sub, ('buy_date', 'rank_light'))
        add('E_level', '轻仓内score top%d→A&F' % K, sa, sr, '仅轻仓尝试，按其内部score排名取topK')

    # ---------------- 输出
    m = pd.DataFrame(rows)
    m.to_csv(os.path.join(OUT, 'flows_master.csv'), index=False, encoding='utf-8-sig')
    yy = pd.concat(yr_rows, ignore_index=True)
    yy.to_csv(os.path.join(OUT, 'flows_yearly.csv'), index=False, encoding='utf-8-sig')
    pp = pd.DataFrame(pf_rows)
    pp.to_csv(os.path.join(OUT, 'flows_portfolio.csv'), index=False, encoding='utf-8-sig')
    print('flows_master', m.shape, 'flows_yearly', yy.shape, 'flows_portfolio', pp.shape)

    # 控制台关键表
    cols = ['family', 'name', 'scope', 'n', 'win', 'mean', 'median', 'pl', 'pf', 't',
            'mean_train_2015_2021', 'mean_oos_2022_2026', 'mean_2015_2019', 'mean_2024_2026',
            'cagr_full', 'mdd_full', 'sharpe_full', 'calmar_full']
    show = m[cols].copy()
    pd.set_option('display.width', 300)
    pd.set_option('display.max_rows', 200)
    pd.set_option('display.max_columns', 40)
    print(show.to_string(index=False))


if __name__ == '__main__':
    main()
