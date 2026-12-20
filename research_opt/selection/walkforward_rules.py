# -*- coding: utf-8 -*-
"""滚动前推（walk-forward）流程测试：
每个 fold 只用训练期数据、在同一候选规则族里挑「训练期均值提升最大」的规则（n_train>=50），
然后原样应用到下一段未见区间。用来检验「按训练期挑规则」这一流程本身是否有 OOS 优势。
输出 walkforward_results.csv / .txt
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
from eval_lib import *
import screen_univariate as SU

t = load()
base = t[t.base].copy()
bk = base[base.rk_base == 1].copy()


def stock_selection(fn):
    cond = fn(base).fillna(False).astype(bool).values
    s = base[cond].copy()
    s['rk_new'] = s.groupby('buy_date').cumcount() + 1
    return s[s.rk_new == 1]


def market_selection(fn):
    cond = fn(bk).fillna(False).astype(bool).values
    return bk[cond]


FOLDS = [('2015-01-01', '2019-12-31', '2020-01-01', '2021-12-31'),
         ('2015-01-01', '2021-12-31', '2022-01-01', '2023-12-31'),
         ('2015-01-01', '2023-12-31', '2024-01-01', '2026-12-18'),
         ('2015-01-01', '2024-12-31', '2025-01-01', '2026-12-18')]

rows = []
for tr_s, tr_e, te_s, te_e in FOLDS:
    for family, R, sel in [('stock', SU.R, stock_selection), ('market', SU.M, market_selection)]:
        base_tr = bk[(bk.sig_date >= tr_s) & (bk.sig_date <= tr_e)]
        base_te = bk[(bk.sig_date >= te_s) & (bk.sig_date <= te_e)]
        bm_tr = base_tr.net_r3.mean(); bm_te = base_te.net_r3.mean()
        cand = []
        for fam, name, fn in R:
            s = sel(fn)
            tr = s[(s.sig_date >= tr_s) & (s.sig_date <= tr_e)]
            te = s[(s.sig_date >= te_s) & (s.sig_date <= te_e)]
            if len(tr) < 50:
                continue
            delta = tr.net_r3.mean() - bm_tr
            cand.append((delta, name, len(tr), tr.net_r3.mean(), len(te), te.net_r3.mean() if len(te) else np.nan))
        cand.sort(key=lambda x: -x[0])
        best = cand[0]
        rows.append(dict(family=family, train=f'{tr_s}~{tr_e}', test=f'{te_s}~{te_e}',
                         chosen_rule=best[1], train_n=best[2], train_mean=round(best[3], 3),
                         train_delta=round(best[0], 3), test_n=best[4], test_mean=round(best[5], 3),
                         test_delta=round(best[5] - bm_te, 3), base_test_n=len(base_te),
                         base_test_mean=round(bm_te, 3), base_train_mean=round(bm_tr, 3),
                         n_candidates=len(cand)))
        print(rows[-1])

df = pd.DataFrame(rows)
df.to_csv(os.path.join(HERE, 'walkforward_results.csv'), index=False, encoding='utf-8')

# 也跑一个「在全部 423 条里统一挑最优」的流程
rows2 = []
for tr_s, tr_e, te_s, te_e in FOLDS:
    base_tr = bk[(bk.sig_date >= tr_s) & (bk.sig_date <= tr_e)]
    base_te = bk[(bk.sig_date >= te_s) & (bk.sig_date <= te_e)]
    bm_tr = base_tr.net_r3.mean(); bm_te = base_te.net_r3.mean()
    cand = []
    for fam, name, fn in SU.R:
        s = stock_selection(fn)
        tr = s[(s.sig_date >= tr_s) & (s.sig_date <= tr_e)]; te = s[(s.sig_date >= te_s) & (s.sig_date <= te_e)]
        if len(tr) >= 50:
            cand.append((tr.net_r3.mean() - bm_tr, name, len(tr), tr.net_r3.mean(), len(te), te.net_r3.mean()))
    for fam, name, fn in SU.M:
        s = market_selection(fn)
        tr = s[(s.sig_date >= tr_s) & (s.sig_date <= tr_e)]; te = s[(s.sig_date >= te_s) & (s.sig_date <= te_e)]
        if len(tr) >= 50:
            cand.append((tr.net_r3.mean() - bm_tr, name, len(tr), tr.net_r3.mean(), len(te), te.net_r3.mean()))
    cand.sort(key=lambda x: -x[0]); best = cand[0]
    rows2.append(dict(family='all', train=f'{tr_s}~{tr_e}', test=f'{te_s}~{te_e}', chosen_rule=best[1],
                      train_n=best[2], train_mean=round(best[3], 3), train_delta=round(best[0], 3),
                      test_n=best[4], test_mean=round(best[5], 3), test_delta=round(best[5] - bm_te, 3),
                      base_test_n=len(base_te), base_test_mean=round(bm_te, 3), base_train_mean=round(bm_tr, 3),
                      n_candidates=len(cand)))
    print(rows2[-1])
df2 = pd.DataFrame(rows2)
df2.to_csv(os.path.join(HERE, 'walkforward_results_all.csv'), index=False, encoding='utf-8')
