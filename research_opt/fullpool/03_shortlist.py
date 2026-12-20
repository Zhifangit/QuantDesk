# -*- coding: utf-8 -*-
"""03_shortlist.py — 基准池（top10-buyable→A&F）上重点候选的完整逐笔+组合评估。

对每个候选规则同时输出：
  - all : 基准池 357 中通过规则的全部行（每日可能多只，组合 5 槽自然限制）
  - rk1 : 通过规则后按 pick_rank 重新取每日第一只（主口径）
  - rk1_fixed : 固定基准原 rk1（305）后再叠加规则（协议 B，不补位；仅输出关键指标）
区间：full / train 2015-2021 / OOS 2022-2026 / 2015-2019 / 2020-2026 / 2024-2026 / 逐年。
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (OUT, PERIODS, PORT_PERIODS, load, trade_stats, period_trade_stats,
                    yearly_trade_stats, portfolio_periods)

sys.stdout.reconfigure(encoding='utf-8')


def candidates():
    C = []

    def add(name, fn, note=''):
        C.append(dict(name=name, fn=fn, note=note))

    add('BASE top10→A&F rk1', lambda P: pd.Series(True, index=P.index), '基准')
    add('ret60<=20', lambda P: P.ret60 <= 20, 'S1')
    add('ret60<=18', lambda P: P.ret60 <= 18)
    add('ret60<=22', lambda P: P.ret60 <= 22)
    add('ret60<=20 & vr<=3', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3))
    add('ret60<=20 & vr<=2.8', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 2.8))
    add('ret60<=20 & vr<=3.2', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3.2))
    add('ret60<=20 & vr<=3.5', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3.5))
    add('ret60<=20 & vr<=4', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 4))
    add('ret60<=20 & vr<=5', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 5))
    add('ret60<=20 & atr<=5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5))
    add('ret60<=20 & atr<=4.5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 4.5))
    add('ret60<=20 & atr<=5.5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5.5))
    add('ret60<=20 & atr<=5 & vr<=4', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 4))
    add('ret60<=20 & atr<=5 & vr<=3', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 3))
    add('ret60<=20 & atr<=5 & vr<=3.5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 3.5))
    add('ret60<=20 & hs_vol20<=20', lambda P: (P.ret60 <= 20) & (P.hs_vol20 <= 20))
    add('ret60<=20 & hs_vol20<=25', lambda P: (P.ret60 <= 20) & (P.hs_vol20 <= 25))
    add('ret60<=20 & zbr>=30', lambda P: (P.ret60 <= 20) & (P.zbr >= 30))
    add('ret60<=20 & atr<=5 & zbr>=30', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.zbr >= 30))
    add('ret60<=20 & vr<=3 & zbr>=30', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3) & (P.zbr >= 30))
    add('ret60<=20 & vr<=3 & hs_vol20<=20', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3) & (P.hs_vol20 <= 20))
    add('ret60<=20 & pos250>=0.7', lambda P: (P.ret60 <= 20) & (P.pos_in_250d >= 0.7), 'S7 激进')
    add('ret60<=20 & pos250 in [0.7,0.9]', lambda P: (P.ret60 <= 20) & P.pos_in_250d.between(0.7, 0.9))
    add('ret60<=20 & atr<=5 & pos250>=0.7', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.pos_in_250d >= 0.7), '激进+ATR')
    add('ret60<=20 & vr<=3 & pos250>=0.7', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3) & (P.pos_in_250d >= 0.7))
    add('ret60<=20 & atr<=5 & vr<=3 & pos250>=0.7', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 3) & (P.pos_in_250d >= 0.7))
    add('atr_pct<=5', lambda P: P.atr_pct <= 5)
    add('vr<=3', lambda P: P.vol_ratio <= 3)
    add('vr<=4', lambda P: P.vol_ratio <= 4)
    add('hs_vol20<=20', lambda P: P.hs_vol20 <= 20)
    add('zbr>=30', lambda P: P.zbr >= 30)
    add('ret5<=6', lambda P: P.ret5 <= 6)
    add('rsi6<=70', lambda P: P.rsi6 <= 70)
    add('score>=85', lambda P: P.score >= 85)
    add('pos250 in [0.7,0.9]', lambda P: P.pos_in_250d.between(0.7, 0.9))
    add('atr<=5 & pos250>=0.7', lambda P: (P.atr_pct <= 5) & (P.pos_in_250d >= 0.7))
    add('atr<=5 & vr<=4', lambda P: (P.atr_pct <= 5) & (P.vol_ratio <= 4))
    add('atr<=5 & vr<=3', lambda P: (P.atr_pct <= 5) & (P.vol_ratio <= 3))
    add('hs_up_ma20', lambda P: P.hs_up_ma20.astype(bool))
    add('ret60<=20 & hs_up_ma20', lambda P: (P.ret60 <= 20) & P.hs_up_ma20.astype(bool))
    add('ret60<=20 & atr<=5 & hs_up_ma20', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & P.hs_up_ma20.astype(bool))
    return C


def main():
    t0 = time.time()
    df = load()
    P = df[df.F & df.A & df.in_top10].sort_values(['buy_date', 'pick_rank'], kind='mergesort').copy()
    P['rk'] = P.groupby('buy_date', sort=False).cumcount() + 1
    C = candidates()
    rows = []
    pf_rows = []
    yr_rows = []
    for c in C:
        m = c['fn'](P).fillna(False).astype(bool).values
        sub_all = P[m]
        sub_r1 = sub_all.groupby('buy_date', sort=False).head(1)
        sub_fixed = P[m & (P.rk == 1).values]
        for scope, sub in [('all', sub_all), ('rk1', sub_r1), ('rk1_fixed', sub_fixed)]:
            st = trade_stats(sub.net3)
            ps = period_trade_stats(sub, 'net3')
            row = dict(name=c['name'], scope=scope, note=c['note'])
            row.update(n=st['n'], win=st['win'], mean=st['mean'], median=st['median'],
                       avgwin=st['avgwin'], avgloss=st['avgloss'], pl=st['pl'], pf=st['pf'], t=st['t'],
                       std=st['std'])
            for p in ['train_2015_2021', 'oos_2022_2026', '2015_2019', '2020_2026', '2024_2026']:
                row['n_' + p] = ps[p]['n']
                row['win_' + p] = ps[p]['win']
                row['mean_' + p] = ps[p]['mean']
                row['median_' + p] = ps[p]['median']
                row['pl_' + p] = ps[p]['pl']
                row['pf_' + p] = ps[p]['pf']
                row['t_' + p] = ps[p]['t']
            rows.append(row)
            if scope in ('all', 'rk1'):
                pfs = portfolio_periods(sub)
                for p in PORT_PERIODS:
                    d = dict(name=c['name'], scope=scope, period=p)
                    d.update({k: v for k, v in pfs[p].items() if k != 'yearly'})
                    d['yearly'] = json.dumps(pfs[p]['yearly'], ensure_ascii=False)
                    pf_rows.append(d)
                y = yearly_trade_stats(sub, 'net3')
                y['name'] = c['name']; y['scope'] = scope
                yr_rows.append(y)
        print('done', c['name'], '%.1fs' % (time.time() - t0), flush=True)
    tr = pd.DataFrame(rows)
    pf = pd.DataFrame(pf_rows)
    yr = pd.concat(yr_rows, ignore_index=True)
    tr.to_csv(os.path.join(OUT, 'shortlist_trade.csv'), index=False, encoding='utf-8-sig')
    pf.to_csv(os.path.join(OUT, 'shortlist_portfolio.csv'), index=False, encoding='utf-8-sig')
    yr.to_csv(os.path.join(OUT, 'shortlist_yearly.csv'), index=False, encoding='utf-8-sig')
    print('saved', tr.shape, pf.shape, yr.shape, '%.1fs' % (time.time() - t0))


if __name__ == '__main__':
    main()
