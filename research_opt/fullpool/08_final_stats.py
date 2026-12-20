# -*- coding: utf-8 -*-
"""08_final_stats.py — 最终候选策略的完整指标、组合、逐年、持有期稳健、敏感性、
bootstrap/置换显著性与多重比较（max-stat）。

候选（均在同一流程 top10-buyable → A → 原三道过滤 之上叠加）：
  BASE  无额外过滤
  S1    ret60<=20
  S2    ret60<=20 & vol_ratio<=3                 （本文推荐主策略）
  S4    ret60<=20 & atr_pct<=5 & vol_ratio<=4    （lead 初筛 triple / 当前工作区 v3.2 默认）
  S4b   ret60<=20 & vol_ratio<=4
  S4c   ret60<=20 & atr_pct<=5 & vol_ratio<=3
  S3    ret60<=20 & atr_pct<=5
  S7    ret60<=20 & pos250>=0.7                  （更激进小样本层，仅观察）
  S7b   ret60<=20 & vol_ratio<=3 & pos250>=0.7   （激进备选）
  Z     zbr>=30                                  （市场闸门观察）
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (OUT, PERIODS, PORT_PERIODS, load, trade_stats, period_trade_stats,
                    yearly_trade_stats, portfolio_periods, portfolio, calendar)
from live_lib import pool_codes, live_rank, base_flow, rk1_after
from rules_lib import build_rules

sys.stdout.reconfigure(encoding='utf-8')
FEE = 0.127

STRATS = {
    'BASE': (lambda P: pd.Series(True, index=P.index), 'top10→A&F→rk1 基准'),
    'S1_ret60<=20': (lambda P: P.ret60 <= 20, 'ret60<=20'),
    'S2_ret60<=20_vr<=3': (lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3), '主策略：ret60<=20 & 2<=vol_ratio<=3'),
    'S4_ret60<=20_atr<=5_vr<=4': (lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 4), 'triple（lead初筛/当前v3.2默认）'),
    'S4b_ret60<=20_vr<=4': (lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 4), 'ret60<=20 & vr<=4'),
    'S4c_ret60<=20_atr<=5_vr<=3': (lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 3), 'ret60<=20 & atr<=5 & vr<=3'),
    'S3_ret60<=20_atr<=5': (lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5), 'ret60<=20 & atr<=5'),
    'S7_ret60<=20_pos250>=0.7': (lambda P: (P.ret60 <= 20) & (P.pos_in_250d >= 0.7), '激进层：ret60<=20 & pos250>=0.7'),
    'S7b_ret60<=20_vr<=3_pos250>=0.7': (lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 3) & (P.pos_in_250d >= 0.7), '激进备选'),
    'Z_zbr>=30': (lambda P: P.zbr >= 30, '市场闸门 zbr>=30'),
}

UNIVERSES = [
    ('U0_research_full', None),
    ('U1_live_strict_current', dict(fmv_min=100, turnover_min=0.5, turnover_max=20)),
    ('U2_mv100_to0-100', dict(fmv_min=100, turnover_min=0, turnover_max=100)),
    ('U3_mv0_to0-100', dict(fmv_min=0, turnover_min=0, turnover_max=100)),
]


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
    base = base.reset_index(drop=True)
    return sub, base


def main():
    t0 = time.time()
    df = load()
    all_rows = []
    pf_rows = []
    yr_rows = []
    pfy_rows = []
    tr_rows = []
    bases = {}
    for ulabel, kw in UNIVERSES:
        subU, base = build_base(df, kw)
        bases[ulabel] = (subU, base)
        print('universe', ulabel, 'base rows', len(base), 'days', base.buy_date.nunique(), '%.1fs' % (time.time() - t0), flush=True)
        for sname, (fn, note) in STRATS.items():
            m = fn(base).fillna(False).astype(bool).values
            all_df = base[m].copy()
            rk1 = rk1_after(all_df).copy()
            for scope, s in [('rk1', rk1), ('all', all_df)]:
                if len(s) == 0:
                    continue
                st = trade_stats(s.net3)
                ps = period_trade_stats(s, 'net3')
                for p in ['full'] + [(k) for k in ['train_2015_2021', 'oos_2022_2026', '2015_2019', '2020_2026', '2024_2026']]:
                    d = ps[p]
                    all_rows.append(dict(universe=ulabel, strategy=sname, note=note, scope=scope,
                                         period=p, **{k: d[k] for k in ['n', 'win', 'mean', 'median',
                                                                       'avgwin', 'avgloss', 'pl', 'pf', 't', 'std', 'sum']}))
                pfs = portfolio_periods(s)
                for p in PORT_PERIODS:
                    q = pfs[p]
                    pf_rows.append(dict(universe=ulabel, strategy=sname, scope=scope, period=p, **{k: v for k, v in q.items() if k != 'yearly'}))
                    for yy, vv in q['yearly'].items():
                        pfy_rows.append(dict(universe=ulabel, strategy=sname, scope=scope, year=yy, ret_pct=vv))
                y = yearly_trade_stats(s, 'net3')
                y['universe'] = ulabel; y['strategy'] = sname; y['scope'] = scope
                yr_rows.append(y)
                if scope == 'rk1':
                    tr_rows.append(s[['sig_date', 'buy_date', 'code', 'level', 'score', 'pick_rank', 'pr_live',
                                      'ret60', 'atr_pct', 'vol_ratio', 'pos_in_60d', 'pos_in_250d', 'amt_pct',
                                      'r1', 'r2', 'r3', 'r5', 'r10', 'net3']].assign(
                        universe=ulabel, strategy=sname))
    tr = pd.DataFrame(all_rows)
    pf = pd.DataFrame(pf_rows)
    yr = pd.concat(yr_rows, ignore_index=True)
    pfy = pd.DataFrame(pfy_rows)
    trades = pd.concat(tr_rows, ignore_index=True)
    tr.to_csv(os.path.join(OUT, 'final_trade_stats.csv'), index=False, encoding='utf-8-sig')
    pf.to_csv(os.path.join(OUT, 'final_portfolio.csv'), index=False, encoding='utf-8-sig')
    yr.to_csv(os.path.join(OUT, 'final_yearly.csv'), index=False, encoding='utf-8-sig')
    pfy.to_csv(os.path.join(OUT, 'final_portfolio_yearly.csv'), index=False, encoding='utf-8-sig')
    # recommended trades detail: research S2 rk1 and all
    trades.to_csv(os.path.join(OUT, 'final_trades_detail.csv'), index=False, encoding='utf-8-sig')
    print('saved final trade/portfolio/yearly', tr.shape, pf.shape, yr.shape, pfy.shape, trades.shape, '%.1fs' % (time.time() - t0), flush=True)

    pd.set_option('display.width', 500); pd.set_option('display.max_rows', 500); pd.set_option('display.max_columns', 60)
    # print research & live strict rk1 trade stats + portfolio
    for ulabel in ['U0_research_full', 'U1_live_strict_current', 'U2_mv100_to0-100', 'U3_mv0_to0-100']:
        print('\n############', ulabel, 'rk1')
        tt = tr[(tr.universe == ulabel) & (tr.scope == 'rk1')]
        piv = tt.pivot_table(index='strategy', columns='period', values=['n', 'win', 'mean', 'pf', 't'])
        cols = [('n', 'full'), ('win', 'full'), ('mean', 'full'), ('pf', 'full'), ('t', 'full'),
                ('n', 'train_2015_2021'), ('mean', 'train_2015_2021'), ('n', 'oos_2022_2026'), ('mean', 'oos_2022_2026'), ('pf', 'oos_2022_2026'),
                ('mean', '2015_2019'), ('mean', '2020_2026'), ('mean', '2024_2026')]
        print(piv[cols].round(3).to_string())
        pp = pf[(pf.universe == ulabel) & (pf.scope == 'rk1')]
        pv = pp.pivot_table(index='strategy', columns='period', values=['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'n'])
        pc = [('final', 'full'), ('cagr', 'full'), ('mdd', 'full'), ('sharpe', 'full'), ('calmar', 'full'), ('n', 'full'),
              ('cagr', 'train_2015_2021'), ('cagr', 'oos_2022_2026'), ('mdd', 'oos_2022_2026'), ('sharpe', 'oos_2022_2026'),
              ('cagr', '2015_2019'), ('cagr', '2020_2026'), ('cagr', '2024_2026'), ('mdd', '2024_2026')]
        print(pv[pc].round(2).to_string())

    # ---------------- holding-period robustness (rk1) for research & live strict
    hrows = []
    dates, pos = calendar()
    for ulabel in ['U0_research_full', 'U1_live_strict_current']:
        subU, base = bases[ulabel]
        for sname, (fn, note) in STRATS.items():
            m = fn(base).fillna(False).astype(bool).values
            r1 = rk1_after(base[m])
            for h in [1, 2, 3, 5, 10]:
                col = 'net_r%d' % h
                r1h = r1.copy(); r1h[col] = r1h['r%d' % h] - FEE
                st = trade_stats(r1h[col])
                out = dict(universe=ulabel, strategy=sname, h=h, n=st['n'], win=st['win'], mean=st['mean'], pf=st['pf'], t=st['t'])
                for lab, s0, e0 in [('full', '2015-01-01', '2026-12-31'), ('oos', '2022-01-01', '2026-12-31'),
                                    ('train', '2015-01-01', '2021-12-31')]:
                    part = r1h[(r1h.sig_date >= s0) & (r1h.sig_date <= e0)]
                    q = portfolio(part, start=dates[int(np.searchsorted(dates, s0))],
                                  end=dates[int(np.searchsorted(dates, e0, side='right') - 1)], h=h)
                    out['cagr_' + lab] = q['cagr']; out['mdd_' + lab] = q['mdd']; out['sharpe_' + lab] = q['sharpe']
                hrows.append(out)
    hold = pd.DataFrame(hrows)
    hold.to_csv(os.path.join(OUT, 'final_holding_robust.csv'), index=False, encoding='utf-8-sig')
    print('\nHolding robustness saved', hold.shape)

    # ---------------- sensitivity grids on research & live strict
    sens_rows = []

    def sens_eval(ulabel, family, label, mask_fn):
        subU, base = bases[ulabel]
        m = mask_fn(base).fillna(False).astype(bool).values
        a = base[m]
        r1 = rk1_after(a)
        st = trade_stats(r1.net3)
        row = dict(universe=ulabel, family=family, threshold=label, n=st['n'], win=st['win'], mean=st['mean'],
                   pf=st['pf'], t=st['t'], n_all=len(a))
        for lab, s0, e0 in [('train', '2015-01-01', '2021-12-31'), ('oos', '2022-01-01', '2026-12-31'),
                            ('1519', '2015-01-01', '2019-12-31'), ('2426', '2024-01-01', '2026-12-31')]:
            z = trade_stats(r1[(r1.sig_date >= s0) & (r1.sig_date <= e0)].net3)
            row['n_' + lab] = z['n']; row['mean_' + lab] = z['mean']; row['pf_' + lab] = z['pf']
        p = portfolio_periods(r1)
        row['cagr_full'] = p['full']['cagr']; row['mdd_full'] = p['full']['mdd']; row['sharpe_full'] = p['full']['sharpe']
        row['cagr_oos'] = p['oos_2022_2026']['cagr']; row['sharpe_oos'] = p['oos_2022_2026']['sharpe']
        sens_rows.append(row)

    for ulabel in ['U0_research_full', 'U1_live_strict_current']:
        # ret60 thresholds (no other risk filter)
        for th in [0, 5, 10, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 28, 30, 35, 40, 999]:
            sens_eval(ulabel, 'ret60_alone', 'ret60<=%g' % th if th < 999 else 'none', lambda P, t=th: P.ret60 <= t)
        # vr thresholds within ret60<=20
        for th in [2.1, 2.2, 2.5, 2.8, 3.0, 3.2, 3.5, 3.8, 4.0, 4.5, 5.0, 5.5, 6.0, 99]:
            sens_eval(ulabel, 'vr_given_ret60<=20', 'vr<=%g' % th if th < 99 else 'vr none',
                      lambda P, t=th: (P.ret60 <= 20) & (P.vol_ratio <= t))
        # atr thresholds within ret60<=20 & vr<=4 (triple's atr sensitivity)
        for th in [3.5, 4.0, 4.5, 4.8, 5.0, 5.2, 5.5, 6.0, 6.5, 7.0, 99]:
            sens_eval(ulabel, 'atr_given_ret60<=20_vr<=4', 'atr<=%g' % th if th < 99 else 'atr none',
                      lambda P, t=th: (P.ret60 <= 20) & (P.vol_ratio <= 4) & (P.atr_pct <= t))
        # atr thresholds within ret60<=20 & vr<=3
        for th in [3.5, 4.0, 4.5, 4.8, 5.0, 5.2, 5.5, 6.0, 99]:
            sens_eval(ulabel, 'atr_given_ret60<=20_vr<=3', 'atr<=%g' % th if th < 99 else 'atr none',
                      lambda P, t=th: (P.ret60 <= 20) & (P.vol_ratio <= 3) & (P.atr_pct <= t))
        # pos250 bands within ret60<=20 & vr<=3
        for lo, hi in [(0.0, 1.0), (0.5, 1.0), (0.6, 1.0), (0.65, 1.0), (0.7, 1.0), (0.75, 1.0), (0.8, 1.0),
                       (0.6, 0.9), (0.65, 0.9), (0.7, 0.9), (0.75, 0.9), (0.7, 0.85), (0.7, 0.95)]:
            sens_eval(ulabel, 'pos250_given_ret60<=20_vr<=3', 'pos250[%.2f,%.2f]' % (lo, hi),
                      lambda P, l=lo, h=hi: (P.ret60 <= 20) & (P.vol_ratio <= 3) & P.pos_in_250d.between(l, h))
        # ret60 thresholds with vr<=3
        for th in [12, 15, 16, 18, 20, 22, 25, 30, 999]:
            sens_eval(ulabel, 'ret60_given_vr<=3', 'ret60<=%g' % th if th < 999 else 'ret60 none',
                      lambda P, t=th: (P.vol_ratio <= 3) & (P.ret60 <= t))
    sens = pd.DataFrame(sens_rows)
    sens.to_csv(os.path.join(OUT, 'final_sensitivity.csv'), index=False, encoding='utf-8-sig')
    print('sensitivity saved', sens.shape)

    # ---------------- bootstrap & permutation tests for key strategies (research + live strict)
    brows = []

    def boot_test(ulabel, sname, period):
        subU, base = bases[ulabel]
        a = base[STRATS[sname][0](base).fillna(False).astype(bool).values]
        a = rk1_after(a)
        b = rk1_after(base)
        s0, e0 = PERIODS[period]
        xa = a[(a.sig_date >= s0) & (a.sig_date <= e0)].net3.values
        xb = b[(b.sig_date >= s0) & (b.sig_date <= e0)].net3.values
        rng = np.random.default_rng(20261220)
        reps = 5000
        da = rng.choice(xa, size=(reps, len(xa)), replace=True).mean(axis=1)
        db = rng.choice(xb, size=(reps, len(xb)), replace=True).mean(axis=1)
        diff = da - db
        obs = xa.mean() - xb.mean()
        # permutation test
        pool = np.concatenate([xa, xb]); na = len(xa); nb = len(xb)
        perm = rng.permutation(pool)[:reps] if False else None
        perms = np.array([rng.choice(pool, size=pool.size, replace=False) for _ in range(2000)])
        pdiff = perms[:, :na].mean(axis=1) - perms[:, na:].mean(axis=1)
        p_two = float((np.abs(pdiff) >= abs(obs) - 1e-12).mean())
        return dict(universe=ulabel, strategy=sname, period=period, n=len(xa), base_n=len(xb),
                    mean=round(float(xa.mean()), 3), base_mean=round(float(xb.mean()), 3),
                    delta_pp=round(float(obs), 3),
                    boot_lo=round(float(np.percentile(diff, 2.5)), 3),
                    boot_hi=round(float(np.percentile(diff, 97.5)), 3),
                    boot_p_one=round(float((diff <= 0).mean()), 4),
                    perm_p_two=round(float(p_two), 4))

    for ulabel in ['U0_research_full', 'U1_live_strict_current']:
        for sname in ['S1_ret60<=20', 'S2_ret60<=20_vr<=3', 'S4_ret60<=20_atr<=5_vr<=4', 'S4b_ret60<=20_vr<=4',
                      'S7_ret60<=20_pos250>=0.7', 'Z_zbr>=30']:
            for period in ['full', 'train_2015_2021', 'oos_2022_2026', '2015_2019']:
                brows.append(boot_test(ulabel, sname, period))
    boot = pd.DataFrame(brows)
    boot.to_csv(os.path.join(OUT, 'final_bootstrap.csv'), index=False, encoding='utf-8-sig')
    print('\nBootstrap/permutation:')
    print(boot[boot.universe == 'U0_research_full'].pivot_table(index='strategy', columns='period',
          values=['mean', 'base_mean', 'delta_pp', 'perm_p_two']).round(3).to_string())
    print(boot[boot.universe == 'U1_live_strict_current'].pivot_table(index='strategy', columns='period',
          values=['mean', 'base_mean', 'delta_pp', 'perm_p_two']).round(3).to_string())

    # ---------------- max-stat permutation (research full pool + live strict pool)
    def maxstat(ulabel, reps=1000, seed=7):
        subU, base = bases[ulabel]
        base = base.reset_index(drop=True)
        P = base
        net = P.net3.values.astype(float)
        sig = P.sig_date.values
        rules = build_rules()
        idx_list = []; names = []; fams = []
        # baseline rk1 index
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
        M = np.zeros((R, len(P)), dtype=np.float32)
        for i, idx in enumerate(idx_list):
            M[i, idx] = 1.0
        bvec = np.zeros(len(P), dtype=np.float32); bvec[bidx] = 1.0
        n = M.sum(axis=1); nb = bvec.sum()
        is_train = (sig <= '2021-12-31')
        is_oos = (sig >= '2022-01-01')
        eligible = (n >= 100) & (M[:, is_oos].sum(axis=1) >= 40) & (M[:, is_train].sum(axis=1) >= 50)
        out = dict(universe=ulabel, n_rules=R, n_eligible=int(eligible.sum()), reps=reps)
        rng = np.random.default_rng(seed)
        perms_max = {k: [] for k in ['full', 'train', 'oos']}
        for r in range(reps):
            v = net[rng.permutation(len(net))]
            for k, pm in [('full', np.ones(len(P), bool)), ('train', is_train), ('oos', is_oos)]:
                vv = v * pm
                mu = (M @ vv) / np.maximum(n, 1)
                bmu = (bvec * pm) @ vv / max(1, (bvec * pm).sum())
                d = mu - bmu
                perms_max[k].append(float(np.max(d[eligible])))
        for k, pm in [('full', np.ones(len(P), bool)), ('train', is_train), ('oos', is_oos)]:
            vv = net * pm
            mu = (M @ vv) / np.maximum(n, 1)
            bmu = (bvec * pm) @ net / max(1, (bvec * pm).sum())
            d = mu - bmu
            d[~eligible] = -np.inf
            imax = int(np.argmax(d))
            obs_max = float(d[imax])
            arr = np.array(perms_max[k])
            out[k] = dict(obs_max_delta_pp=round(obs_max, 3), winner=names[imax], family=fams[imax],
                          p_max=round(float((arr >= obs_max - 1e-12).mean()), 4),
                          perm_mean_max=round(float(arr.mean()), 3),
                          perm_p95_max=round(float(np.percentile(arr, 95)), 3))
            # top-train winner OOS delta
        # train-winner OOS
        vv = net * is_train
        dtr = ((M @ vv) / np.maximum(n, 1)) - ((bvec * is_train) @ net / max(1, (bvec * is_train).sum()))
        dtr[~eligible] = -np.inf
        imax = int(np.argmax(dtr))
        vv = net * is_oos
        doos = ((M @ vv) / np.maximum(n, 1)) - ((bvec * is_oos) @ net / max(1, (bvec * is_oos).sum()))
        out['train_winner'] = dict(name=names[imax], family=fams[imax], train_delta=round(float(dtr[imax]), 3),
                                   oos_delta=round(float(doos[imax]), 3),
                                   oos_mean=round(float(((M[imax] * is_oos) @ net) / max(1, M[imax, is_oos].sum())), 3),
                                   n=int(n[imax]), n_oos=int(M[imax, is_oos].sum()))
        # how many eligible have both train/OOS delta>0
        vv = net * is_train
        dtr2 = ((M @ vv) / np.maximum(n, 1)) - ((bvec * is_train) @ net / max(1, (bvec * is_train).sum()))
        vv = net * is_oos
        doos2 = ((M @ vv) / np.maximum(n, 1)) - ((bvec * is_oos) @ net / max(1, (bvec * is_oos).sum()))
        out['n_eligible_train_pos'] = int((eligible & (dtr2 > 0)).sum())
        out['n_eligible_both_pos'] = int((eligible & (dtr2 > 0) & (doos2 > 0)).sum())
        out['n_eligible_all3_pos'] = int((eligible & (dtr2 > 0) & (doos2 > 0) &
                                          (((M @ (net * (sig <= '2019-12-31'))) / np.maximum(M[:, sig <= '2019-12-31'].sum(axis=1), 1)) >
                                           ((bvec * (sig <= '2019-12-31')) @ net / max(1, (bvec * (sig <= '2019-12-31')).sum())))).sum())
        # observed max full / train / oos already in out
        return out

    ms = {}
    for ulabel, reps in [('U0_research_full', 1000), ('U1_live_strict_current', 600)]:
        ms[ulabel] = maxstat(ulabel, reps=reps)
        print('\nMAXSTAT', ulabel, json.dumps(ms[ulabel], ensure_ascii=False))
    json.dump(ms, open(os.path.join(OUT, 'final_maxstat.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    # ---------------- universe decomposition / membership check
    subU, base_res = bases['U0_research_full']
    codes_strict = pool_codes(fmv_min=100, turnover_min=0.5, turnover_max=20)
    codes_mv100_to = pool_codes(fmv_min=100, turnover_min=0, turnover_max=100)
    codes_all = pool_codes(fmv_min=0, turnover_min=0, turnover_max=100)
    P = base_res
    mem = dict(
        research_all_rows=len(P), research_days=int(P.buy_date.nunique()),
        research_all_rows_in_strict_live=int(P.code.isin(codes_strict).sum()),
        research_all_rows_in_strict_live_pct=round(float(P.code.isin(codes_strict).mean() * 100), 1),
        research_rk1_n=int(P.rk_live.eq(1).sum()),
        research_rk1_in_strict_live=int(P[P.rk_live.eq(1)].code.isin(codes_strict).sum()),
        research_rk1_in_strict_live_pct=round(float(P[P.rk_live.eq(1)].code.isin(codes_strict).mean() * 100), 1),
        snapshot_rows=len(pool_codes(fmv_min=-1, turnover_min=-1e9, turnover_max=1e18, use_price_pct=False, use_name=False)),
        strict_live_codes=len(codes_strict), mv100_to_codes=len(codes_mv100_to), all_codes=len(codes_all),
    )
    json.dump(mem, open(os.path.join(OUT, 'final_membership.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\nmembership', json.dumps(mem, ensure_ascii=False))
    print('total time %.1fs' % (time.time() - t0))


if __name__ == '__main__':
    main()
