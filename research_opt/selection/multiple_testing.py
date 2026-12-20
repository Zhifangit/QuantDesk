# -*- coding: utf-8 -*-
"""多重比较与显著性：
1) 训练期 max-statistic 置换检验（原假设：特征/规则与净收益无关；保留全部规则搜索）
2) 训练期 top-N 规则在 OOS 的表现（诚实展示「只按训练期挑」会怎样）
3) 最终候选的 bootstrap 均值置信区间与 OOS 差值置信区间
输出 multiple_testing.json / multiple_testing.txt
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
from eval_lib import *
import screen_univariate as SU

rng = np.random.default_rng(20261220)
t = load()
base = t[t.base].copy()
bk = base[base.rk_base == 1].copy()
y_all = base.net_r3.values.astype(float)
tr_mask = (base.sig_date <= '2021-12-31').values
bk_tr_mask = ((base.rk_base == 1) & (base.sig_date <= '2021-12-31')).values
y_tr = y_all[tr_mask]
bk_tr_y = y_all[bk_tr_mask]
print('base', len(base), 'train base', tr_mask.sum(), 'train rk1', bk_tr_mask.sum())
B = 2000


def build_selection(R):
    """返回 (names, S matrix over base rows, eligibility)."""
    names, rows = [], []
    for fam, name, fn in R:
        cond = fn(base).fillna(False).astype(bool).values
        # filter_then_rk1: 在通过条件的 base 票里按原顺序取每日第一只
        s = base[cond].copy()
        s['rk_new'] = s.groupby('buy_date').cumcount() + 1
        sel = s.index[s.rk_new == 1]
        mask = base.index.isin(sel)
        names.append(name)
        rows.append(mask)
    S = np.vstack(rows).astype(float)
    return names, S


def screen_family(R, family, n_tr_min=50):
    names, S = build_selection(R)
    full_n = S.sum(1)
    tr_n = (S[:, tr_mask]).sum(1)
    oos_mask = (base.sig_date >= '2022-01-01').values
    oos_n = (S[:, oos_mask]).sum(1)
    elig = (full_n >= 100) & (oos_n >= 40) & (tr_n >= n_tr_min)
    S_tr = S[:, tr_mask][elig]
    n_i = S_tr.sum(1)
    obs_mean = (S_tr @ y_tr) / n_i
    base_tr_mean = y_tr[np.where(bk_tr_mask[tr_mask])[0]].mean()
    obs_delta = obs_mean - base_tr_mean
    max_obs = float(obs_delta.max())
    # permutations
    maxes = np.empty(B)
    bk_pos = np.where(bk_tr_mask[tr_mask])[0]
    for b in range(B):
        yp = y_tr[rng.permutation(len(y_tr))]
        # baseline rk1 mean under same permutation
        bm = yp[bk_pos].mean()
        means = (S_tr @ yp) / n_i
        maxes[b] = (means - bm).max()
    p_max = float((1 + (maxes >= max_obs).sum()) / (B + 1))
    # OOS: same rule's delta, plus permutation p for the observed max-train rule's OOS delta
    y_oos = y_all[oos_mask]
    bk_oos_mask = ((base.rk_base == 1) & (base.sig_date >= '2022-01-01')).values
    S_oos = S[:, oos_mask][elig]
    oos_n2 = S_oos.sum(1)
    oos_mean = (S_oos @ y_oos) / oos_n2
    base_oos_mean = y_oos[np.where(bk_oos_mask[oos_mask])[0]].mean()
    oos_delta = oos_mean - base_oos_mean
    # OOS permutation p for each rule's mean vs baseline OOS mean (two-sided not needed; one-sided >)
    max_oos_obs = float(oos_delta.max())
    maxes_o = np.empty(B)
    bk_oos_pos = np.where(bk_oos_mask[oos_mask])[0]
    for b in range(B):
        yp = y_oos[rng.permutation(len(y_oos))]
        bm = yp[bk_oos_pos].mean()
        means = (S_oos @ yp) / oos_n2
        maxes_o[b] = (means - bm).max()
    p_oos_max = float((1 + (maxes_o >= max_oos_obs).sum()) / (B + 1))
    order = np.argsort(-obs_delta)
    top = []
    for i in order[:12]:
        top.append(dict(rule=names[np.where(elig)[0][i]], train_n=int(n_i[i]),
                        train_mean=round(float(obs_mean[i]), 3), train_delta=round(float(obs_delta[i]), 3),
                        oos_n=int(oos_n2[i]), oos_mean=round(float(oos_mean[i]), 3),
                        oos_delta=round(float(oos_delta[i]), 3)))
    return dict(family=family, n_rules_total=len(R), n_eligible=int(elig.sum()),
                observed_max_train_delta=round(max_obs, 3),
                permutation_p_max=round(p_max, 4),
                share_train_delta_positive=round(float((obs_delta > 0).mean()), 3),
                share_train_and_oos_positive=round(float(((obs_delta > 0) & (oos_delta > 0)).mean()), 3),
                share_oos_positive_given_train_positive=round(float((oos_delta[obs_delta > 0] > 0).mean()), 3),
                observed_max_oos_delta=round(max_oos_obs, 3), permutation_p_oos_max=round(p_oos_max, 4),
                top_train_rules=top)


res_stock = screen_family(SU.R, 'stock_filter_then_rk1')
res_market = screen_family(SU.M, 'market_gate')
print('stock:', {k: v for k, v in res_stock.items() if k != 'top_train_rules'})
print('market:', {k: v for k, v in res_market.items() if k != 'top_train_rules'})
print('stock top train -> OOS:')
for r in res_stock['top_train_rules']:
    print('  ', r)
print('market top train -> OOS:')
for r in res_market['top_train_rules']:
    print('  ', r)

# ---- 最终候选 bootstrap ----
with open(os.path.join(HERE, 'final_candidates.json'), 'r', encoding='utf-8') as f:
    FC = json.load(f)
# 重建最终候选选择（与 final_candidates.py 一致）
import final_candidates as FCmod  # 会重跑并覆盖结果文件（幂等）；使用其 C 定义
# 重新定义候选（避免依赖 import 副作用：直接复用 C 与 pick）
C = FCmod.C
base_orig = t[t.base].copy()
bk_orig = base_orig[base_orig.rk_base == 1]


def pick(name, fn, kind, protocol='filter_then_rk1'):
    if protocol == 'filter_then_rk1':
        cond = fn(base_orig).fillna(False).astype(bool)
        s = base_orig[cond.values].copy()
        s['rk_pick'] = s.groupby('buy_date').cumcount() + 1
        return s[s.rk_pick == 1]
    cond = fn(bk_orig).fillna(False).astype(bool)
    return bk_orig[cond.values]


boot = {}
for name in ['baseline', 'S1_ret60<=20', 'S2_ret60_-10_20', 'S3_ret60_5_20', 'S4_ret60_5_25',
             'S5_pos250_0.7_0.9', 'S7_ret60<=20&pos250>=0.7', 'M2_hs_up_ma20&mkt_temp>=50',
             'M3_zbr>=30', 'M4_hs_up_ma20&zbr>=30', 'M7_hs_vol20<=20']:
    fn, kind = C[name]
    s = pick(name, fn, kind)
    b = {}
    for p in ['full', 'train_2015_2021', 'oos_2022_2026']:
        m = in_period(s, p)
        a = s.loc[m, 'net_r3'].dropna().values.astype(float)
        if len(a) == 0:
            continue
        bs = np.array([a[rng.integers(0, len(a), len(a))].mean() for _ in range(3000)])
        b[p] = dict(n=len(a), mean=round(float(a.mean()), 3),
                    ci95=[round(float(np.percentile(bs, 2.5)), 3), round(float(np.percentile(bs, 97.5)), 3)],
                    p_mean_le_0=round(float((bs <= 0).mean()), 4))
        # difference vs baseline (independent bootstrap)
        mb = in_period(bk_orig, p)
        ab = bk_orig.loc[mb, 'net_r3'].dropna().values.astype(float)
        if name != 'baseline' and len(ab):
            b1 = np.array([a[rng.integers(0, len(a), len(a))].mean() for _ in range(3000)])
            b2 = np.array([ab[rng.integers(0, len(ab), len(ab))].mean() for _ in range(3000)])
            diff = b1 - b2
            b[p]['delta_vs_base'] = round(float(a.mean() - ab.mean()), 3)
            b[p]['delta_ci95'] = [round(float(np.percentile(diff, 2.5)), 3), round(float(np.percentile(diff, 97.5)), 3)]
            b[p]['p_delta_le_0'] = round(float((diff <= 0).mean()), 4)
    boot[name] = b

out = dict(stock=res_stock, market=res_market, bootstrap=boot,
           total_conditions=len(SU.R) + len(SU.M), B=B)
with open(os.path.join(HERE, 'multiple_testing.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print('\nbootstrap:')
for k, v in boot.items():
    print(k, {p: (x['n'], x['mean'], x['ci95'], x.get('delta_vs_base'), x.get('delta_ci95'), x.get('p_delta_le_0')) for p, x in v.items()})
