# -*- coding: utf-8 -*-
"""11_extra_tables.py — 生成 REPORT 的补充 Markdown 表（flows/single/combos/sensitivity/bootstrap/maxstat/universe/holding）。"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT

sys.stdout.reconfigure(encoding='utf-8')
L = []


def w(s=''):
    L.append(s)


fl = pd.read_csv(os.path.join(OUT, 'flows_master.csv'), encoding='utf-8-sig')
# ---- T1 Flow A K curve
w('### T1. Flow A：top-K among all buyable → A&F → 每日第一只（rk1）\n')
w('| K | n | 胜率% | 均值% | 中位% | 盈亏比 | PF | t | Train均值 | OOS均值 | 2015–19 | 2024–26 | CAGR% | MDD% | Sharpe | Calmar |')
w('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
a = fl[(fl.family == 'A_topK_pick') & (fl.scope == 'rk1')].copy()
a['K'] = a.name.str.extract(r'top(\d+)→').astype(int)
for _, r in a.sort_values('K').iterrows():
    w('| %d | %d | %.1f | %.3f | %.3f | %.2f | %.2f | %.2f | %.3f | %.3f | %+.3f | %.3f | %.2f | %.2f | %.2f | %.2f |' % (
        r.K, r.n, r.win, r['mean'], r['median'], r.pl, r.pf, r.t, r['mean_train_2015_2021'], r['mean_oos_2022_2026'],
        r['mean_2015_2019'], r['mean_2024_2026'], r['cagr_full'], r['mdd_full'], r['sharpe_full'], r['calmar_full']))
w('\n同口径全信号（top-K→A&F 的全部成交，不再每日取第一只）：\n')
w('| K | n_all | 胜率% | 均值% | PF | t | CAGR% | MDD% | Sharpe |')
w('|---|---|---|---|---|---|---|---|---|')
a2 = fl[(fl.family == 'A_topK_pick') & (fl.scope == 'all')].copy()
a2['K'] = a2.name.str.extract(r'top(\d+)→').astype(int)
for _, r in a2.sort_values('K').iterrows():
    w('| %d | %d | %.1f | %.3f | %.2f | %.2f | %.2f | %.2f | %.2f |' % (
        r.K, r.n, r.win, r['mean'], r.pf, r.t, r['cagr_full'], r['mdd_full'], r['sharpe_full']))

# ---- T2 other flows
w('\n### T2. 其他流程对照（rk1；组合口径 50/50、5槽、T+3）\n')
w('| 家族 | 流程 | n | 胜率% | 均值% | 中位% | PF | t | Train均值 | OOS均值 | 2015–19 | 2024–26 | CAGR% | MDD% | Sharpe | Calmar |')
w('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
sel = fl[(fl.scope == 'rk1') & (~fl.family.isin(['A_topK_pick'])) & (fl.family != 'combo')]
seen = set(); order_fam = ['ref', 'A_variant', 'B1_live', 'B2_filterfirst', 'C_score_threshold', 'D_score_only_topK', 'E_level']
for fam in order_fam:
    for _, r in sel[sel.family == fam].iterrows():
        if r['name'] in seen:
            continue
        seen.add(r['name'])
        w('| %s | %s | %d | %.1f | %.3f | %.3f | %.2f | %.2f | %.3f | %.3f | %+.3f | %.3f | %.2f | %.2f | %.2f | %.2f |' % (
            r.family, r['name'], r.n, r.win, r['mean'], r['median'], r.pf, r.t, r['mean_train_2015_2021'],
            r['mean_oos_2022_2026'], r['mean_2015_2019'], r['mean_2024_2026'], r['cagr_full'], r['mdd_full'],
            r['sharpe_full'], r['calmar_full']))
w('\n注：B1/B2 的 “rk1” 定义见正文；D 为纯 score 排序；E 为按 level 拆分。')

# ---- T3 single rules
rs = pd.read_csv(os.path.join(OUT, 'risk_screen.csv'), encoding='utf-8-sig')
pick = {
    'ret60': ['ret60<=15', 'ret60<=18', 'ret60<=20', 'ret60<=22', 'ret60<=25', 'ret60<=30', 'ret60>=30'],
    'atr_pct': ['atr_pct<=4.0', 'atr_pct<=4.5', 'atr_pct<=5.0', 'atr_pct<=5.5', 'atr_pct<=6.0', 'atr_pct in [3.5,5]', 'atr_pct>=5.0'],
    'vol_ratio': ['vol_ratio<=2.5', 'vol_ratio<=3.0', 'vol_ratio<=4.0', 'vol_ratio<=5.0', 'vol_ratio>=3.0', 'vol_ratio>=4.0'],
    'pos250': ['pos250>=0.70', 'pos250>=0.75', 'pos250>=0.80', 'pos250<=0.60', 'pos250 in [0.70,0.90]', 'pos250 in [0.70,0.85]'],
    'score': ['score>=80', 'score>=85', 'score>=88', 'score<=80'],
    'level': ['level==满仓猛干', 'level==轻仓尝试'],
    'rsi': ['rsi6<=70', 'rsi6<=75', 'rsi6<=78', 'rsi6>=70', 'rsi12<=70'],
    'day_close_pos': ['day_close_pos<=0.40', 'day_close_pos<=0.50', 'day_close_pos>=0.80', 'day_close_pos>=1.00'],
    'amount': ['amount<=2亿', 'amount<=5亿', 'amount<=15亿', 'amount>=10亿'],
    'hs_vol20': ['hs_vol20<=15', 'hs_vol20<=20', 'hs_vol20<=25', 'hs_vol20 in [10,20]', 'hs_vol20>=20'],
    'zbr': ['zbr>=28', 'zbr>=30', 'zbr>=35', 'zbr>=40', 'zbr in [28,35]'],
    'zbr_pct': ['zbr_pct>=40', 'zbr_pct>=60'],
    'market': ['hs_up_ma20==True', 'hs_up_ma20==False', 'hs_up_ma60==True', 'temp>=60', 'temp>=70', 'amt_pct<=60', 'mkt_adj<=0'],
    'ret5': ['ret5<=6', 'ret5<=2'],
    'pct_chg': ['pct_chg<=2', 'pct_chg<=4', 'pct_chg>=7'],
    'up_days_5': ['up_days_5<=2', 'up_days_5<=3'],
    'ret20': ['ret20>=10', 'ret20<=0'],
    'dist_ma20': ['dist_ma20<=6', 'dist_ma20>=8', 'dist_ma20>=10'],
    'kdj': ['kdj_j<=60', 'kdj_j<=80'],
    'vol_ratio_prev': ['vol_ratio_prev>=2.5', 'vol_ratio_prev>=3.0'],
    'boll_pos': ['boll_pos<=1.15', 'boll_pos<=1.10'],
    'rr_now': ['rr_now<=1.8'],
    'execution_after': ['n_missing_next3==0', 'not susp_after_buy'],
}
w('\n### T3. 单条件风险过滤（研究全池 357/305；协议 A：过滤后重新取每日第一只）\n')
w('| 家族 | 规则 | n | 胜率% | 均值% | 中位% | 盈亏比 | PF | t | Train均值 | OOS均值 | OOS PF | 2015–19 | 2024–26 | Δ全样本 | 协议B n/均值 |')
w('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
for fam, names in pick.items():
    g = rs[rs.family == fam]
    for nm in names:
        row = g[g.rule == nm]
        if len(row) == 0:
            continue
        r = row.iloc[0]
        w('| %s | %s | %d | %.1f | %.3f | %.3f | %s | %.2f | %.2f | %.3f | %.3f | %.2f | %+.3f | %.3f | %+.3f | %d / %.3f |' % (
            fam, nm, r.n, r.win, r['mean'], r['median'], ('%.2f' % r.pl) if pd.notna(r.pl) else '-', r.pf, r.t,
            r['mean_train'], r['mean_oos'], r['pf_oos'], r['mean_1519'], r['mean_2426'], r.d_full, r.nB, r.meanB))

# ---- T4 combos
w('\n### T4. 组合规则（研究全池；协议 A）\n')
w('| 组合 | n | 胜率% | 均值% | 中位% | PF | t | Train均值 | Train n | OOS均值 | OOS n | 2015–19 | 2024–26 | Δ全样本 |')
w('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
cb = rs[rs.family == 'combo'].sort_values('mean', ascending=False)
for _, r in cb.iterrows():
    w('| %s | %d | %.1f | %.3f | %.3f | %.2f | %.2f | %.3f | %d | %.3f | %d | %+.3f | %.3f | %+.3f |' % (
        r.rule, r.n, r.win, r['mean'], r['median'], r.pf, r.t, r['mean_train'], r.n_train, r['mean_oos'], r.n_oos,
        r['mean_1519'], r['mean_2426'], r.d_full))

# ---- T5 sensitivity selected
sn = pd.read_csv(os.path.join(OUT, 'final_sensitivity.csv'), encoding='utf-8-sig')
w('\n### T5. 阈值敏感性（rk1；研究全池 U0 与 live 严格池 U1）\n')
for fam in ['ret60_alone', 'vr_given_ret60<=20', 'atr_given_ret60<=20_vr<=4', 'atr_given_ret60<=20_vr<=3', 'ret60_given_vr<=3']:
    w('\n**%s**\n' % fam)
    w('| 阈值 | U0 n | U0 均值% | U0 PF | U0 Train | U0 OOS | U0 2015–19 | U1 n | U1 均值% | U1 PF | U1 Train | U1 OOS | U1 CAGR% | U1 MDD% | U1 Sharpe |')
    w('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for th in sn[sn.family == fam].threshold.unique():
        u0 = sn[(sn.family == fam) & (sn.threshold == th) & (sn.universe == 'U0_research_full')]
        u1 = sn[(sn.family == fam) & (sn.threshold == th) & (sn.universe == 'U1_live_strict_current')]
        if len(u0) == 0 or len(u1) == 0:
            continue
        a = u0.iloc[0]; b = u1.iloc[0]
        w('| %s | %d | %.3f | %.2f | %.3f | %.3f | %+.3f | %d | %.3f | %.2f | %.3f | %.3f | %.2f | %.2f | %.2f |' % (
            th, a.n, a['mean'], a.pf, a['mean_train'], a['mean_oos'], a['mean_1519'], b.n, b['mean'], b.pf,
            b['mean_train'], b['mean_oos'], b['cagr_full'], b['mdd_full'], b['sharpe_full']))
w('\npos250 区间敏感性（在 ret60<=20 & vr<=3 内）见 `final_sensitivity.csv` family=pos250_given_ret60<=20_vr<=3；正文给出摘要。')

# ---- T6 bootstrap
bt = pd.read_csv(os.path.join(OUT, 'final_bootstrap.csv'), encoding='utf-8-sig')
for u, title in [('U0_research_full', '研究全池'), ('U1_live_strict_current', 'live 严格池')]:
    w('\n### T6. Bootstrap 95%% CI 与置换检验（%s，相对同池 BASE rk1）\n' % title)
    w('| 策略 | 区间 | n | 均值% | BASE均值% | Δpp | Bootstrap 95% CI | 单侧bootstrap p | 双侧置换 p |')
    w('|---|---|---|---|---|---|---|---|---|')
    for _, r in bt[bt.universe == u].iterrows():
        w('| %s | %s | %d | %.3f | %.3f | %+.3f | [%+.3f, %+.3f] | %.4f | %.4f |' % (
            r.strategy, r.period, r.n, r['mean'], r.base_mean, r.delta_pp, r.boot_lo, r.boot_hi, r.boot_p_one, r.perm_p_two))

# ---- T7 maxstat
ms = json.load(open(os.path.join(OUT, 'final_maxstat.json'), encoding='utf-8'))
w('\n### T7. 多重比较 max-stat 置换检验（569/571 条非空规则；合格=全 n≥100 & OOS n≥40 & train n≥50）\n')
w('| 池 | 规则数 | 合格 | 区间 | 观测最大Δpp | 冠军规则 | 置换max均值 | 置换max P95 | p(max) |')
w('|---|---|---|---|---|---|---|---|---|')
for u in ['U0_research_full', 'U1_live_strict_current']:
    d = ms[u]
    for k in ['full', 'train', 'oos']:
        w('| %s | %d | %d | %s | %.3f | %s | %.3f | %.3f | %.4f |' % (
            u, d['n_rules'], d['n_eligible'], k, d[k]['obs_max_delta_pp'], d[k]['winner'],
            d[k]['perm_mean_max'], d[k]['perm_p95_max'], d[k]['p_max']))
for u in ['U0_research_full', 'U1_live_strict_current']:
    d = ms[u]
    w('\n- %s：train 冠军 `%s`（Δtrain %.3f / ΔOOS %.3f，n=%d，nOOS=%d）；OOS 冠军 `%s`（ΔOOS %.3f / Δtrain %.3f）；合格规则中 train>0 的有 %d 条，train&OOS 同正 %d 条，train&OOS&2015–19 同正 %d 条。' % (
        u, d['train_winner']['name'], d['train_winner']['train_delta'], d['train_winner']['oos_delta'],
        d['train_winner']['n'], d['train_winner']['n_oos'], d['oos_winner']['name'],
        d['oos_winner']['oos_delta'], d['oos_winner']['train_delta'],
        d['n_eligible_train_pos'], d['n_eligible_both_pos'], d['n_eligible_all3_pos']))

# ---- T8 universe decomposition
lu = pd.read_csv(os.path.join(OUT, 'live_universe.csv'), encoding='utf-8-sig')
us = pd.read_csv(os.path.join(OUT, 'live_universe_summary.csv'), encoding='utf-8-sig')
w('\n### T8. universe 设置敏感性（当前快照近似；K=10；rk1；协议 A）\n')
w('| universe | 说明 | 候选内股票数 | 行数 | 策略 | n | 胜率% | 均值% | PF | CAGR% | MDD% | Sharpe | OOS均值 | 2024–26 |')
w('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
labels = {
    'U0_research_full': ('研究全池（无 live SQL）', ''),
    'U1_live_strict_current': ('当前 live：fmv>=100,to 0.5–20', ''),
    'U2a_fmv100_to0-20': ('fmv>=100,to 0–20（只去掉to_min）', ''),
    'U2b_fmv100_to0.5-100': ('fmv>=100,to 0.5–100（只去掉to_max）', ''),
    'U2_mv100_to0-100': ('fmv>=100,to 0–100（去掉turnover）', ''),
    'U2g_fmv0_to0.5-20': ('fmv>=0,to 0.5–20（只去掉fmv_min）', ''),
    'U2e_mv50_to0-100': ('fmv>=50,to 0–100', ''),
    'U3_mv0_to0-100': ('fmv>=0,to 0–100（turnover+fmv都放开）', ''),
    'U4_mv0_to0-100_keepname_noprice': ('同U3，但快照 price/pct 也不过滤', ''),
}
for ulab in ['U0_research_full', 'U1_live_strict_current', 'U2a_fmv100_to0-20', 'U2b_fmv100_to0.5-100', 'U2_mv100_to0-100', 'U2g_fmv0_to0.5-20', 'U2e_mv50_to0-100', 'U3_mv0_to0-100', 'U4_mv0_to0-100_keepname_noprice']:
    desc = labels[ulab][0]
    ncode = int(us[us.universe == ulab].n_codes_in_candidates.iloc[0])
    nrow = int(us[us.universe == ulab].n_rows.iloc[0])
    for rule in ['none', 'ret60<=20', 'ret60<=20&vr<=3', 'ret60<=20&atr<=5&vr<=4', 'ret60<=20&atr<=5&vr<=3', 'ret60<=20&pos250>=0.7']:
        r = lu[(lu.universe == ulab) & (lu.K.astype(str) == '10') & (lu.scope == 'rk1') & (lu.rule == rule)]
        if len(r) == 0:
            continue
        r = r.iloc[0]
        w('| %s | %s | %d | %d | %s | %d | %.1f | %.3f | %.2f | %.2f | %.2f | %.2f | %.3f | %.3f |' % (
            ulab, desc, ncode, nrow, rule, r.n, r.win, r['mean'], r.pf, r.cagr_full, r.mdd_full, r.sharpe_full,
            r.mean_oos, r.mean_2426))
w('\n注：U2c/U2d/U2f/U3b/U5 与相邻设置结果相同或几乎相同，见 `live_universe.csv`。U2b 的 n=276 略低于 U1 的 277 是因为少数高换手票被 to_max=100 去掉的同时重排名变化，非单调细节。')

# ---- T9 holding robustness
hd = pd.read_csv(os.path.join(OUT, 'final_holding_robust.csv'), encoding='utf-8-sig')
w('\n### T9. 持有期稳健性（研究全池 rk1；T+1/T+2/T+3/T+5/T+10 收盘卖）\n')
w('| 策略 | h | n | 逐笔均值% | PF | 全样本 CAGR% | MDD% | Sharpe | OOS CAGR% | OOS MDD% | OOS Sharpe |')
w('|---|---|---|---|---|---|---|---|---|---|---|')
for st in ['BASE', 'S2_ret60<=20_vr<=3', 'S4_ret60<=20_atr<=5_vr<=4', 'S7_ret60<=20_pos250>=0.7']:
    for _, r in hd[(hd.universe == 'U0_research_full') & (hd.strategy == st)].sort_values('h').iterrows():
        w('| %s | T+%d | %d | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f |' % (
            st, r.h, r.n, r['mean'], r.pf, r.cagr_full, r.mdd_full, r.sharpe_full, r.cagr_oos, r.mdd_oos, r.sharpe_oos))

# ---- T10 alt order summary
ao = pd.read_csv(os.path.join(OUT, 'alt_order_pool.csv'), encoding='utf-8-sig')
w('\n### T10. 基准池内改排序（只影响同日多只候选的日子；n=305）\n')
w('| 排序键 | 改变天数 | 均值% | PF | OOS均值 | CAGR% | MDD% | Sharpe |')
w('|---|---|---|---|---|---|---|---|')
for _, r in ao.sort_values('mean', ascending=False).head(12).iterrows():
    w('| %s | %d | %.3f | %.2f | %.3f | %.2f | %.2f | %.2f |' % (r.key, r.changed_days, r['mean'], r.pf, r.mean_oos, r.cagr, r.mdd, r.sharpe))
w('\n注：基准 `pick_rank` 均值1.301、PF1.76、CAGR13.17%、MDD-29.12%、Sharpe1.39；最佳 `pct_chg_asc` 仅+0.08pp、仍不显著。完整 30 个键见 `alt_order_pool.csv`。')

open(os.path.join(OUT, 'report_tables_extra.md'), 'w', encoding='utf-8').write('\n'.join(L))
print('written report_tables_extra.md', len(L), 'lines')
