# -*- coding: utf-8 -*-
"""10_report_tables.py — 生成 REPORT 所需的紧凑表格、分桶分析、推荐交易清单。"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, PERIODS, PORT_PERIODS, load, trade_stats, portfolio_periods
from live_lib import pool_codes, live_rank, base_flow, rk1_after

sys.stdout.reconfigure(encoding='utf-8')

STRATS = {
    'BASE': lambda P: pd.Series(True, index=P.index),
    'S1_ret60<=20': lambda P: P.ret60 <= 20,
    'S2_ret60<=20_vr<=3': lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3),
    'S4_ret60<=20_atr<=5_vr<=4': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 4),
    'S4b_ret60<=20_vr<=4': lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 4),
    'S4c_ret60<=20_atr<=5_vr<=3': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 3),
    'S3_ret60<=20_atr<=5': lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5),
    'S7_ret60<=20_pos250>=0.7': lambda P: (P.ret60 <= 20) & (P.pos_in_250d >= 0.7),
    'S7b_ret60<=20_vr<=3_pos250>=0.7': lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3) & (P.pos_in_250d >= 0.7),
    'Z_zbr>=30': lambda P: P.zbr >= 30,
}


def build_base(df, kw):
    if kw is None:
        sub = df.copy()
        sub['is_full_flag'] = sub['level'].eq('满仓猛干').astype(int)
        sub['pr_live'] = sub['pick_rank'].astype(int)
        sub['ord'] = sub['pr_live']
    else:
        codes = pool_codes(**kw)
        sub = live_rank(df, codes)
        sub['ord'] = sub['pr_live']
    base = base_flow(sub, K=10).sort_values(['buy_date', 'sig_date', 'pr_live'], kind='mergesort').copy()
    base['rk_live'] = base.groupby('buy_date', sort=False).cumcount() + 1
    return sub, base.reset_index(drop=True)


def main():
    df = load()
    _, base0 = build_base(df, None)
    _, base1 = build_base(df, dict(fmv_min=100, turnover_min=0.5, turnover_max=20))
    # ---------------- buckets
    rows = []
    for ulabel, base in [('U0_research_full', base0), ('U1_live_strict_current', base1)]:
        r = rk1_after(base).copy()

        def bucket(x, label, family):
            st = trade_stats(x.net3)
            rows.append(dict(universe=ulabel, family=family, bucket=label, n=st['n'], win=st['win'],
                             mean=st['mean'], median=st['median'], pf=st['pf'], t=st['t']))

        bucket(r, 'all', 'ret60')
        for lo, hi, lab in [(-999, 0, '(-inf,0]'), (0, 10, '(0,10]'), (10, 20, '(10,20]'),
                            (20, 30, '(20,30]'), (30, 50, '(30,50]'), (50, 999, '(50,inf)')]:
            bucket(r[(r.ret60 > lo) & (r.ret60 <= hi)], lab, 'ret60')
        r20 = r[r.ret60 <= 20]
        bucket(r20, 'all(ret60<=20)', 'vol_ratio|ret60<=20')
        for lo, hi, lab in [(2, 2.5, '[2,2.5]'), (2.5, 3, '(2.5,3]'), (3, 3.5, '(3,3.5]'),
                            (3.5, 4, '(3.5,4]'), (4, 5, '(4,5]'), (5, 99, '(5,inf)')]:
            m = (r20.vol_ratio <= hi) if lo == 2 else ((r20.vol_ratio > lo) & (r20.vol_ratio <= hi))
            bucket(r20[m], lab, 'vol_ratio|ret60<=20')
        bucket(r20, 'all(ret60<=20)', 'atr_pct|ret60<=20')
        for lo, hi, lab in [(0, 3.5, '<=3.5'), (3.5, 4, '(3.5,4]'), (4, 4.5, '(4,4.5]'),
                            (4.5, 5, '(4.5,5]'), (5, 5.5, '(5,5.5]'), (5.5, 6, '(5.5,6]'), (6, 99, '(6,inf)')]:
            m = (r20.atr_pct <= hi) if lo == 0 else ((r20.atr_pct > lo) & (r20.atr_pct <= hi))
            bucket(r20[m], lab, 'atr_pct|ret60<=20')
        bucket(r, 'all', 'pos250')
        for lo, hi, lab in [(-0.01, 0.3, '<0.3'), (0.3, 0.5, '[0.3,0.5)'), (0.5, 0.6, '[0.5,0.6)'),
                            (0.6, 0.7, '[0.6,0.7)'), (0.7, 0.8, '[0.7,0.8)'), (0.8, 0.9, '[0.8,0.9)'),
                            (0.9, 1.0, '[0.9,1.0]')]:
            m = (r.pos_in_250d <= hi) if lo < 0 else ((r.pos_in_250d > lo) & (r.pos_in_250d <= hi))
            bucket(r[m], lab, 'pos250')
        bucket(r, 'all', 'level')
        for lv in ['轻仓尝试', '满仓猛干']:
            bucket(r[r.level.eq(lv)], lv, 'level')
    bk = pd.DataFrame(rows)
    bk.to_csv(os.path.join(OUT, 'report_buckets.csv'), index=False, encoding='utf-8-sig')
    print('buckets saved', bk.shape)

    # ---------------- recommended trades export (research + live strict, S2)
    for ulabel, base in [('research_full', base0), ('live_strict', base1)]:
        m = STRATS['S2_ret60<=20_vr<=3'](base).fillna(False).astype(bool).values
        a = base[m].copy()
        a['rk'] = a.groupby('buy_date', sort=False).cumcount() + 1
        cols = ['sig_date', 'buy_date', 'code', 'level', 'score', 'pick_rank', 'pr_live', 'rk',
                'ret60', 'atr_pct', 'vol_ratio', 'pos_in_60d', 'pos_in_250d', 'amt_pct',
                'r1', 'r2', 'r3', 'r5', 'r10', 'net3']
        a[cols].to_csv(os.path.join(OUT, 'recommended_trades_%s_all.csv' % ulabel), index=False, encoding='utf-8-sig')
        a[a.rk == 1][cols].to_csv(os.path.join(OUT, 'recommended_trades_%s_rk1.csv' % ulabel), index=False, encoding='utf-8-sig')
        # S4 too
        m4 = STRATS['S4_ret60<=20_atr<=5_vr<=4'](base).fillna(False).astype(bool).values
        a4 = base[m4].copy(); a4['rk'] = a4.groupby('buy_date', sort=False).cumcount() + 1
        a4[a4.rk == 1][cols].to_csv(os.path.join(OUT, 'triple_trades_%s_rk1.csv' % ulabel), index=False, encoding='utf-8-sig')
    print('trades exported')

    # ---------------- report main tables
    tr = pd.read_csv(os.path.join(OUT, 'final_trade_stats.csv'), encoding='utf-8-sig')
    pf = pd.read_csv(os.path.join(OUT, 'final_portfolio.csv'), encoding='utf-8-sig')
    yr = pd.read_csv(os.path.join(OUT, 'final_yearly.csv'), encoding='utf-8-sig')
    pfy = pd.read_csv(os.path.join(OUT, 'final_portfolio_yearly.csv'), encoding='utf-8-sig')
    lines = []

    def wr(s=''):
        lines.append(s)

    names = list(STRATS.keys())
    for ulabel, title in [('U0_research_full', 'Research 全池（190,301 候选；top10→A&F→rk1）'),
                          ('U1_live_strict_current', 'Live 严格池（当前快照近似；fmv>=100, turnover 0.5–20）'),
                          ('U2_mv100_to0-100', 'Live 放宽 turnover（fmv>=100, turnover 0–100）'),
                          ('U3_mv0_to0-100', 'Live 放宽 turnover+fmv（fmv>=0, turnover 0–100）')]:
        wr('\n### %s\n' % title)
        wr('逐笔（rk1，净费0.127%）：\n')
        wr('| 策略 | n | 胜率% | 均值% | 中位% | 盈亏比 | PF | t | Train n/均值 | OOS n/均值/PF | 2015–19均值 | 2024–26均值 |')
        wr('|---|---|---|---|---|---|---|---|---|---|---|---|')
        for s in names:
            t = tr[(tr.universe == ulabel) & (tr.scope == 'rk1') & (tr.strategy == s)]
            f = t[t.period == 'full'].iloc[0]; tt = t[t.period == 'train_2015_2021'].iloc[0]
            oo = t[t.period == 'oos_2022_2026'].iloc[0]; y19 = t[t.period == '2015_2019'].iloc[0]
            y24 = t[t.period == '2024_2026'].iloc[0]
            wr('| %s | %d | %.1f | %+.3f | %+.3f | %.2f | %.2f | %.2f | %d / %.3f | %d / %.3f / %.2f | %+.3f | %+.3f |' % (
                s, f.n, f.win, f['mean'], f['median'], f.pl, f.pf, f.t, tt.n, tt['mean'], oo.n, oo['mean'], oo.pf,
                y19['mean'], y24['mean']))
        wr('\n组合（50/50、5槽、T+3、净费0.127%、先买后卖；rk1）：\n')
        wr('| 策略 | 期末权益(初始1) | CAGR% | MDD% | Sharpe | Calmar | 组合成交n | Train CAGR/MDD/Sharpe | OOS CAGR/MDD/Sharpe | 2015–19 CAGR | 2024–26 CAGR |')
        wr('|---|---|---|---|---|---|---|---|---|---|---|')
        for s in names:
            p = pf[(pf.universe == ulabel) & (pf.scope == 'rk1') & (pf.strategy == s)]
            f = p[p.period == 'full'].iloc[0]; tt = p[p.period == 'train_2015_2021'].iloc[0]
            oo = p[p.period == 'oos_2022_2026'].iloc[0]; y19 = p[p.period == '2015_2019'].iloc[0]; y24 = p[p.period == '2024_2026'].iloc[0]
            wr('| %s | %.1f | %.2f | %.2f | %.2f | %.2f | %d | %.2f / %.2f / %.2f | %.2f / %.2f / %.2f | %.2f | %.2f |' % (
                s, f.final, f.cagr, f.mdd, f.sharpe, f.calmar, f.n, tt.cagr, tt.mdd, tt.sharpe, oo.cagr, oo.mdd, oo.sharpe, y19.cagr, y24.cagr))
        wr('\n全信号口径（通过风险过滤的全部候选，组合仍 5 槽）：\n')
        wr('| 策略 | 逐笔n | 胜率% | 均值% | PF | 组合CAGR% | MDD% | Sharpe | OOS CAGR% | OOS MDD% | OOS Sharpe |')
        wr('|---|---|---|---|---|---|---|---|---|---|---|')
        for s in names:
            t = tr[(tr.universe == ulabel) & (tr.scope == 'all') & (tr.strategy == s) & (tr.period == 'full')].iloc[0]
            p = pf[(pf.universe == ulabel) & (pf.scope == 'all') & (pf.strategy == s)]
            f = p[p.period == 'full'].iloc[0]; oo = p[p.period == 'oos_2022_2026'].iloc[0]
            wr('| %s | %d | %.1f | %.3f | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f |' % (
                s, t.n, t.win, t['mean'], t.pf, f.cagr, f.mdd, f.sharpe, oo.cagr, oo.mdd, oo.sharpe))
    # yearly
    for ulabel, title in [('U0_research_full', 'Research 全池 rk1 逐年'), ('U1_live_strict_current', 'Live 严格池 rk1 逐年')]:
        wr('\n### %s：逐笔均值%% / 组合年度收益%%\n' % title)
        wr('| 年 | ' + ' | '.join(names) + ' |')
        wr('|---|' + '---|' * len(names))
        for year in sorted(yr.year.astype(str).unique()):
            cells = []
            for s in names:
                t = yr[(yr.universe == ulabel) & (yr.scope == 'rk1') & (yr.strategy == s) & (yr.year.astype(str) == year)]
                p = pfy[(pfy.universe == ulabel) & (pfy.scope == 'rk1') & (pfy.strategy == s) & (pfy.year.astype(str) == year)]
                if len(t):
                    cells.append('%d笔 %+.2f%% / %+.1f%%' % (int(t.iloc[0].n), t.iloc[0]['mean'], p.iloc[0].ret_pct if len(p) else np.nan))
                else:
                    cells.append('-')
            wr('| %s | ' % year + ' | '.join(cells) + ' |')
    open(os.path.join(OUT, 'report_tables.md'), 'w', encoding='utf-8').write('\n'.join(lines))
    print('report_tables.md written', len(lines), 'lines')


if __name__ == '__main__':
    main()
