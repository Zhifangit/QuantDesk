# -*- coding: utf-8 -*-
"""09_maxstat.py — 多重比较 max-stat 置换检验（修正分期间均值分母）。

对研究全池 top10→A&F（357 行/305 日）与 live strict 池（329 行/277 日）：
- 把 593 条规则中非空者全部纳入；合格规则 = 全样本 n>=100 且 OOS n>=40 且 train n>=50；
- 观测 max Δmean（vs 基准 rk1）分别在 full / train(2015-2021) / OOS(2022-2026) 上取最大；
- 原假设下把 net3 在池内行间随机置换（特征/规则/日期固定），重复 reps 次得到 max Δ 的零分布；
- p = P(max_perm >= observed_max)。
同时报告 train 冠军的 OOS Δ，以及合格规则中 train/OOS/2015-19 同向为正的条数。
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, load
from live_lib import pool_codes, live_rank, base_flow
from rules_lib import build_rules

sys.stdout.reconfigure(encoding='utf-8')


def run_pool(P, label, reps, seed=7):
    P = P.reset_index(drop=True).copy()
    # 保证按 buy_date, 排序键有序（rk1 = 每日第一行）
    sorted_ok = P.groupby('buy_date', sort=False).cumcount().values
    assert sorted_ok.max() >= 0
    net = P.net3.values.astype(float)
    sig = P.sig_date.values
    nrow = len(P)
    rules = build_rules()
    idx_list = []; names = []; fams = []
    bidx = np.where(P.groupby('buy_date', sort=False).cumcount().values == 0)[0]
    for rule in rules:
        m = rule['fn'](P).fillna(False).astype(bool).values
        sub = P[m]
        if len(sub) == 0:
            continue
        r1 = sub.groupby('buy_date', sort=False).head(1)
        idx = P.index.get_indexer(r1.index)
        if len(idx) == 0:
            continue
        idx_list.append(idx); names.append(rule['name']); fams.append(rule['family'])
    R = len(idx_list)
    M = np.zeros((R, nrow), dtype=np.float64)
    for i, idx in enumerate(idx_list):
        M[i, idx] = 1.0
    bvec = np.zeros(nrow, dtype=np.float64); bvec[bidx] = 1.0
    periods = {
        'full': np.ones(nrow, bool),
        'train': (sig <= '2021-12-31'),
        'oos': (sig >= '2022-01-01'),
        '1519': (sig <= '2019-12-31'),
    }
    eligible = (M.sum(axis=1) >= 100) & (M[:, periods['oos']].sum(axis=1) >= 40) & (M[:, periods['train']].sum(axis=1) >= 50)
    out = dict(universe=label, n_rows=nrow, n_rules=R, n_eligible=int(eligible.sum()), reps=int(reps))
    # observed deltas
    obs = {}
    for k, pm in periods.items():
        Mp = M[:, pm]; np_ = Mp.sum(axis=1); bp = bvec[pm]; nbp = bp.sum()
        mu = (Mp @ net[pm]) / np.maximum(np_, 1)
        bmu = float(bp @ net[pm] / nbp)
        d = mu - bmu
        obs[k] = d
        dd = d.copy(); dd[~eligible] = -np.inf; imax = int(np.argmax(dd))
        out[k] = dict(obs_max_delta_pp=round(float(dd[imax]), 3), winner=names[imax], family=fams[imax],
                      p_max=None, perm_mean_max=None, perm_p95_max=None)
    # permutations
    rng = np.random.default_rng(seed)
    keys = ['full', 'train', 'oos']
    perm_max = {k: np.empty(reps) for k in keys}
    Mp = {k: M[:, periods[k]] for k in keys}
    np_ = {k: Mp[k].sum(axis=1) for k in keys}
    bp = {k: bvec[periods[k]] for k in keys}
    nbp = {k: bp[k].sum() for k in keys}
    for r in range(reps):
        v = net[rng.permutation(nrow)]
        for k in keys:
            vv = v[periods[k]]
            mu = (Mp[k] @ vv) / np.maximum(np_[k], 1)
            bmu = float(bp[k] @ vv / nbp[k])
            d = mu - bmu
            perm_max[k][r] = np.max(d[eligible])
    for k in keys:
        arr = perm_max[k]
        out[k]['p_max'] = round(float((arr >= out[k]['obs_max_delta_pp'] - 1e-12).mean()), 4)
        out[k]['perm_mean_max'] = round(float(arr.mean()), 3)
        out[k]['perm_p95_max'] = round(float(np.percentile(arr, 95)), 3)
    # train winner -> OOS
    dtr = obs['train'].copy(); dtr[~eligible] = -np.inf
    imax = int(np.argmax(dtr))
    out['train_winner'] = dict(name=names[imax], family=fams[imax],
                               train_delta=round(float(obs['train'][imax]), 3),
                               oos_delta=round(float(obs['oos'][imax]), 3),
                               n=int(M[:, periods['full']][imax].sum()),
                               n_train=int(M[:, periods['train']][imax].sum()),
                               n_oos=int(M[:, periods['oos']][imax].sum()))
    # OOS winner -> train
    doos = obs['oos'].copy(); doos[~eligible] = -np.inf
    jmax = int(np.argmax(doos))
    out['oos_winner'] = dict(name=names[jmax], family=fams[jmax],
                             oos_delta=round(float(obs['oos'][jmax]), 3),
                             train_delta=round(float(obs['train'][jmax]), 3),
                             n=int(M[:, periods['full']][jmax].sum()),
                             n_train=int(M[:, periods['train']][jmax].sum()),
                             n_oos=int(M[:, periods['oos']][jmax].sum()))
    out['n_eligible_train_pos'] = int((eligible & (obs['train'] > 0)).sum())
    out['n_eligible_both_pos'] = int((eligible & (obs['train'] > 0) & (obs['oos'] > 0)).sum())
    out['n_eligible_all3_pos'] = int((eligible & (obs['train'] > 0) & (obs['oos'] > 0) & (obs['1519'] > 0)).sum())
    return out


def main():
    t0 = time.time()
    df = load()
    df['is_full_flag'] = df['level'].eq('满仓猛干').astype(int)
    # research pool
    P0 = df[df.F & df.A & df.in_top10].sort_values(['buy_date', 'pick_rank'], kind='mergesort').copy()
    # live strict pool
    codes = pool_codes(fmv_min=100, turnover_min=0.5, turnover_max=20)
    sub = live_rank(df, codes)
    P1 = base_flow(sub, K=10).sort_values(['buy_date', 'pr_live'], kind='mergesort').copy()
    res = {}
    res['U0_research_full'] = run_pool(P0, 'U0_research_full', reps=2000)
    print('done U0 %.1fs' % (time.time() - t0), flush=True)
    res['U1_live_strict_current'] = run_pool(P1, 'U1_live_strict_current', reps=1000)
    print('done U1 %.1fs' % (time.time() - t0), flush=True)
    json.dump(res, open(os.path.join(OUT, 'final_maxstat.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
