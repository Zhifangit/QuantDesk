# -*- coding: utf-8 -*-
"""终选规则分析：集合差异、固定名单过滤、逐年、费用/滑点敏感性、组合 block bootstrap、混合限价执行。

输出: finalists_summary.csv / finalists_yearly.csv / finalists_sensitivity.csv /
      finalists_setdiff.csv / finalists_hybrid.csv / finalists_bootstrap.csv / finalists_fixedname.csv
"""
import os
import sys
import math

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import common as C

HERE = os.path.dirname(os.path.abspath(__file__))
df = C.load()
gap = df['gap_pct']; zp = df['zone_pos']; inz = df['inzone']; ret20 = df['ret20']
ret5 = df['ret5']; atr = df['atr_pct']; score = df['score']; rr = df['rr_now']

R1 = inz & (zp >= 0.8)
FINAL = {
    'base': (df['rule_now'], '现规则: in_zone & gap>0 & zone_pos>=0.5'),
    'R1_zp08': (R1, '买区内 & zone_pos>=0.8（不限 gap 正负）'),
    'R1_rr2': (R1 & (rr < 2), 'R1 & rr_now<2'),
    'R1_ret5': (R1 & (ret5 <= 10), 'R1 & ret5<=10%'),
    'R1_ret20lt20': (R1 & (ret20 < 20), 'R1 & ret20<20%'),
    'R1_rr2_ret5': (R1 & (rr < 2) & (ret5 <= 10), 'R1 & rr_now<2 & ret5<=10%'),
    'R1_rr2_ret20lt20': (R1 & (rr < 2) & (ret20 < 20), 'R1 & rr_now<2 & ret20<20%'),
    'R1_score85': (R1 & (score >= 85), 'R1 & score>=85'),
    'R1_temp75': (R1 & (df['temp'] >= 75), 'R1 & temp>=75'),
    'base_rr2': (df['rule_now'] & (rr < 2), '现规则 & rr_now<2'),
    'base_ret5': (df['rule_now'] & (ret5 <= 10), '现规则 & ret5<=10%'),
    'base_ret20lt20': (df['rule_now'] & (ret20 < 20), '现规则 & ret20<20%'),
    'base_score85': (df['rule_now'] & (score >= 85), '现规则 & score>=85'),
}
UNIVS = {'U1_top10F': df['top'] & df['F'], 'U2_F': df['F']}


def stat(s, fee=C.FEE):
    a = pd.to_numeric(pd.Series(s), errors='coerce').dropna().to_numpy(float) - fee
    n = len(a)
    if n == 0:
        return dict(n=0)
    w = a[a > 0]; l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    return dict(n=int(n), win=round(float((a > 0).mean() * 100), 1), mean=round(float(a.mean()), 3),
                median=round(float(np.median(a)), 3),
                avgwin=round(float(w.mean()), 3) if len(w) else None,
                avgloss=round(float(l.mean()), 3) if len(l) else None,
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(w) and len(l) and l.mean() != 0 else None,
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
                t=round(float(a.mean() / (sd / np.sqrt(n))), 2) if n > 1 and sd > 0 else None)


def ci(a, n_boot=4000, seed=7):
    a = pd.to_numeric(pd.Series(a), errors='coerce').dropna().to_numpy(float) - C.FEE
    if len(a) < 2:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    m = a[rng.integers(0, len(a), size=(n_boot, len(a)))].mean(axis=1)
    return (round(float(np.percentile(m, 2.5)), 3), round(float(np.percentile(m, 97.5)), 3))


def selected(mask, umask):
    s = df[mask & umask]
    return s.groupby('buy_date', sort=False).head(1)


rows = []
year_rows = []
sel_sets = {}
for ukey, umask in UNIVS.items():
    for nm, (mask, desc) in FINAL.items():
        first = selected(mask, umask)
        sel_sets[(ukey, nm)] = first
        rec = dict(rule=nm, desc=desc, universe=ukey)
        rec.update({'f_' + k: v for k, v in stat(first['r3']).items()})
        rec['f_r1_mean'] = round(float((first['r1'] - C.FEE).mean()), 3)
        rec['f_r5_mean'] = round(float((first['r5'] - C.FEE).mean()), 3)
        lo, hi = ci(first['r3']); rec['f_ci_lo'], rec['f_ci_hi'] = lo, hi
        for p, pre in (('train_2015_2021', 'tr_'), ('oos_2022_2026', 'oos_'),
                       ('2015_2019', 'p1519_'), ('2020_2026', 'p2026_'), ('2024_2026', 'p2426_')):
            s, e = C.PERIODS[p]
            rec.update({pre + k: v for k, v in stat(first.loc[(first.sig_date >= s) & (first.sig_date <= e), 'r3']).items()})
        lo, hi = ci(first.loc[first.sig_date >= '2022-01-01', 'r3']); rec['oos_ci_lo'], rec['oos_ci_hi'] = lo, hi
        rec['a_n'] = int(mask[umask].sum())
        rec.update({'a_' + k: v for k, v in stat(df.loc[mask & umask, 'r3']).items()})
        pf = C.portfolio(first, ret_col='r3', h=3)
        rec.update({('port_full_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo', 'final', 'n', 'win', 'mean', 'pf')})
        for p, pre in (('train_2015_2021', 'port_tr_'), ('oos_2022_2026', 'port_oos_'),
                       ('2015_2019', 'port_1519_'), ('2020_2026', 'port_2026_'), ('2024_2026', 'port_2426_')):
            s, e = C.PERIODS[p]
            pp = C.portfolio(first, ret_col='r3', h=3, start=s, end=e)
            rec.update({(pre + k): v for k, v in pp.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        rows.append(rec)
        for y in range(2015, 2027):
            g = first[first.sig_date.str[:4] == str(y)]
            if len(g):
                year_rows.append(dict(rule=nm, universe=ukey, year=y, n=len(g),
                                      win=round(float((g.r3 > C.FEE).mean() * 100), 1),
                                      mean=round(float((g.r3 - C.FEE).mean()), 3)))
summ = pd.DataFrame(rows)
summ.to_csv(os.path.join(HERE, 'finalists_summary.csv'), index=False, encoding='utf-8')
pd.DataFrame(year_rows).to_csv(os.path.join(HERE, 'finalists_yearly.csv'), index=False, encoding='utf-8')
print('finalists_summary', summ.shape, 'yearly', len(year_rows))

# ---------------------------------------------------------------- set difference (base vs R1)
sd_rows = []
for ukey in UNIVS:
    b = sel_sets[(ukey, 'base')]; r = sel_sets[(ukey, 'R1_zp08')]
    bi = set(b.index); ri = set(r.index)
    for part, idx in [('overlap', sorted(bi & ri)), ('base_only', sorted(bi - ri)), ('R1_only', sorted(ri - bi))]:
        sub = df.loc[idx]
        rec = dict(universe=ukey, part=part)
        rec.update(stat(sub['r3']))
        rec['gap_mean'] = round(float(sub['gap_pct'].mean()), 3)
        rec['zp_mean'] = round(float(sub['zone_pos'].mean()), 3)
        sd_rows.append(rec)
    # R1-only 拆 gap 正负
    added = df.loc[sorted(ri - bi)]
    for part, m in [('R1_only_gap_le0', added['gap_pct'] <= 0), ('R1_only_gap_gt0', added['gap_pct'] > 0)]:
        rec = dict(universe=ukey, part=part); rec.update(stat(added.loc[m, 'r3']))
        rec['gap_mean'] = round(float(added.loc[m, 'gap_pct'].mean()), 3)
        rec['zp_mean'] = round(float(added.loc[m, 'zone_pos'].mean()), 3)
        sd_rows.append(rec)
setdiff = pd.DataFrame(sd_rows)
setdiff.to_csv(os.path.join(HERE, 'finalists_setdiff.csv'), index=False, encoding='utf-8')
print('\n== set difference base vs R1 ==')
print(setdiff.to_string(index=False))

# ---------------------------------------------------------------- excluded by rr_now<2
ex = df[(df['rule_now'] | (inz & (zp >= 0.8))) & (rr >= 2)]
ex_rows = []
for ukey, umask in UNIVS.items():
    for nm in ('base', 'R1_zp08'):
        # 规则选中的 first 中被 rr>=2 排除掉的
        first = sel_sets[(ukey, nm)]
        e = first[first['rr_now'] >= 2]
        if len(e):
            rec = dict(universe=ukey, rule=nm, n=len(e))
            rec.update(stat(e['r3']))
            rec['rr_med'] = round(float(e['rr_now'].median()), 2)
            rec['atr_med'] = round(float(e['atr_pct'].median()), 2)
            rec['risk_med'] = round(float(e['risk_pct'].median()), 2)
            ex_rows.append(rec)
exdf = pd.DataFrame(ex_rows)
exdf.to_csv(os.path.join(HERE, 'finalists_excluded_rr2.csv'), index=False, encoding='utf-8')
print('\n== trades excluded by rr_now>=2 ==')
print(exdf.to_string(index=False))

# ---------------------------------------------------------------- fixed-name filters on P1/P2
fixed_rows = []
POOLS = {'P1_305': sel_sets[('U1_top10F', 'base')], 'P2_848': sel_sets[('U2_F', 'base')]}
FRULES = {
    'rr_now<2': rr < 2, 'ret5<=10': ret5 <= 10, 'ret5<=5': ret5 <= 5, 'ret20<20': ret20 < 20,
    'ret20_10_20': (ret20 >= 10) & (ret20 < 20), 'score>=85': score >= 85, 'score>=80': score >= 80,
    'atr<=5': atr <= 5, 'atr<=4': atr <= 4, 'atr_3_4.5': (atr >= 3) & (atr <= 4.5),
    'temp>=75': df['temp'] >= 75, 'open_ma5<10': df['open_ma5'] < 10, 'vol<4': df['vol_ratio'] < 4,
    'pctchg<9.5': df['pct_chg'] < 9.5,
}
for pnm, sub in POOLS.items():
    for fnm, fm in FRULES.items():
        s2 = sub[fm.loc[sub.index].fillna(False).astype(bool)]
        rec = dict(pool=pnm, filter=fnm); rec.update(stat(s2['r3']))
        rec['n_train'] = int((s2.sig_date < '2022-01-01').sum())
        rec['mean_train'] = round(float((s2.loc[s2.sig_date < '2022-01-01', 'r3'] - C.FEE).mean()), 3)
        rec['n_oos'] = int((s2.sig_date >= '2022-01-01').sum())
        rec['mean_oos'] = round(float((s2.loc[s2.sig_date >= '2022-01-01', 'r3'] - C.FEE).mean()), 3)
        if len(s2) > 0:
            pf = C.portfolio(s2, ret_col='r3', h=3)
            rec.update({('port_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar')})
        fixed_rows.append(rec)
fixed = pd.DataFrame(fixed_rows)
fixed.to_csv(os.path.join(HERE, 'finalists_fixedname.csv'), index=False, encoding='utf-8')
print('\n== fixed-name filters P1 ==')
print(fixed[fixed.pool == 'P1_305'][['filter', 'n', 'win', 'mean', 'median', 'pf', 't', 'mean_train', 'mean_oos', 'port_cagr', 'port_mdd', 'port_sharpe']].to_string(index=False))
print('\n== fixed-name filters P2 ==')
print(fixed[fixed.pool == 'P2_848'][['filter', 'n', 'win', 'mean', 'median', 'pf', 't', 'mean_train', 'mean_oos', 'port_cagr', 'port_mdd', 'port_sharpe']].to_string(index=False))

# ---------------------------------------------------------------- fee/slippage sensitivity
sens_rows = []
SENS_RULES = ['base', 'R1_zp08', 'R1_rr2', 'R1_ret5', 'R1_ret20lt20', 'R1_rr2_ret5', 'R1_rr2_ret20lt20', 'base_rr2', 'base_ret5', 'base_ret20lt20']
for ukey in UNIVS:
    for nm in SENS_RULES:
        first = sel_sets[(ukey, nm)]
        for cost, tag in [(0.127, 'fee0.127'), (0.2, 'fee0.2'), (0.227, 'fee0.127+slip0.10'),
                          (0.327, 'fee0.127+slip0.20'), (0.427, 'fee0.127+slip0.30')]:
            st = stat(first['r3'], fee=cost)
            pf = C.portfolio(first, ret_col='r3', h=3, fee=cost)
            sens_rows.append(dict(universe=ukey, rule=nm, cost=tag, cost_pp=cost,
                                  n=st['n'], win=st['win'], mean=st['mean'], pf=st['pf'], t=st['t'],
                                  cagr=pf['cagr'], mdd=pf['mdd'], sharpe=pf['sharpe'], calmar=pf['calmar']))
sens = pd.DataFrame(sens_rows)
sens.to_csv(os.path.join(HERE, 'finalists_sensitivity.csv'), index=False, encoding='utf-8')
print('\n== sensitivity (U1) ==')
print(sens[sens.universe == 'U1_top10F'].pivot_table(index='rule', columns='cost', values=['mean', 'cagr', 'sharpe']).round(2).to_string())

# ---------------------------------------------------------------- hybrid limit-or-close on finalists
hyb_rows = []
for ukey in UNIVS:
    for nm in ['base', 'R1_zp08', 'R1_rr2', 'R1_rr2_ret5', 'R1_ret20lt20', 'R1_rr2_ret20lt20']:
        sub = sel_sets[(ukey, nm)].copy()
        for d, tag in ((0.5, '0p5'), (1.0, '1')):
            fill = sub['lim%s_fill' % tag].fillna(False).astype(bool)
            hyb = np.where(fill, sub['lim%s_ret' % tag], sub['e_close3'])
            sub['hybret'] = hyb
            rec = dict(universe=ukey, rule=nm, d=d)
            rec.update(stat(hyb))
            rec['fill_pct'] = round(float(fill.mean() * 100), 1)
            rec['base_mean'] = round(float((sub['r3'] - C.FEE).mean()), 3)
            for pre, (ds, de) in (('full', ('2015-01-01', '2026-12-31')), ('train', ('2015-01-01', '2021-12-31')), ('oos', ('2022-01-01', '2026-12-31'))):
                ss = sub[(sub.sig_date >= ds) & (sub.sig_date <= de)]
                if len(ss) == 0:
                    continue
                stt = stat(ss['hybret'])
                rec[pre + '_n'] = stt['n']; rec[pre + '_mean'] = stt['mean']; rec[pre + '_t'] = stt['t']; rec[pre + '_pf'] = stt['pf']
                pf = C.portfolio(ss, ret_col='hybret', h=3, start=ds, end=de)
                rec[pre + '_cagr'] = pf['cagr']; rec[pre + '_mdd'] = pf['mdd']; rec[pre + '_sharpe'] = pf['sharpe']
            # baseline portfolio metrics on same period for reference
            pf0 = C.portfolio(sub, ret_col='r3', h=3)
            rec['base_cagr'] = pf0['cagr']; rec['base_mdd'] = pf0['mdd']; rec['base_sharpe'] = pf0['sharpe']
            hyb_rows.append(rec)
        # strict fill sensitivity for d=1: require low <= L - 0.01 (one tick) -> proxy: low < L
        L = sub['b_open'] * 0.99
        strict_fill = (sub['b_low'] < L) & sub['bt']
        hyb_s = np.where(strict_fill, sub['lim1_ret'], sub['e_close3'])
        rec = dict(universe=ukey, rule=nm, d='1_strict_low<limit')
        rec.update(stat(hyb_s)); rec['fill_pct'] = round(float(strict_fill.mean() * 100), 1)
        rec['base_mean'] = round(float((sub['r3'] - C.FEE).mean()), 3)
        hyb_rows.append(rec)
hyb = pd.DataFrame(hyb_rows)
hyb.to_csv(os.path.join(HERE, 'finalists_hybrid.csv'), index=False, encoding='utf-8')
print('\n== hybrid limit(-1%)-or-close ==')
print(hyb[hyb.d.astype(str) == '1.0'][['universe', 'rule', 'n', 'fill_pct', 'mean', 't', 'pf', 'base_mean', 'train_mean', 'oos_mean', 'full_cagr', 'full_mdd', 'full_sharpe', 'base_cagr', 'base_mdd', 'base_sharpe', 'train_cagr', 'oos_cagr', 'oos_sharpe']].round(2).to_string(index=False))
print('\n== hybrid d=0.5 ==')
print(hyb[hyb.d.astype(str) == '0.5'][['universe', 'rule', 'n', 'fill_pct', 'mean', 't', 'pf', 'base_mean', 'full_cagr', 'full_mdd', 'full_sharpe', 'base_cagr', 'base_sharpe']].round(2).to_string(index=False))

# ---------------------------------------------------------------- block bootstrap of portfolio metrics
def eq_series(sub, ret_col='r3', h=3, fee=C.FEE, start='2015-01-01', end='2026-12-31', slots=5, wf=50.0, wl=50.0):
    dates, pos = C._cal()
    tr = sub.dropna(subset=[ret_col, 'bi']).copy()
    tr['bi'] = tr['bi'].astype(int)
    tr = tr.sort_values(['bi', 'ord'])
    si = pos[start] if start in pos else int(np.searchsorted(dates, start))
    ei = pos[end] if end in pos else int(np.searchsorted(dates, end, side='right') - 1)
    ev = {}
    for row in tr.itertuples(index=False):
        b = int(row.bi)
        if b < si or b > ei:
            continue
        ev.setdefault(b, []).append((row.level == '满仓猛干', float(getattr(row, ret_col)) - fee))
    a = wf / 100.0; b_ = wl / 100.0
    cash = 1.0; eqv = 1.0; posl = []; eqs = np.empty(ei - si + 2); eqs[0] = 1.0
    for j in range(si, ei + 1):
        for isf, ret in ev.get(j, ()):
            if len(posl) >= slots:
                break
            alloc = min(eqv * (a if isf else b_), cash)
            if alloc <= 1e-9:
                continue
            posl.append((j + h, alloc, ret)); cash -= alloc
        k = 0
        while k < len(posl):
            if posl[k][0] <= j:
                cash += posl[k][1] * (1 + posl[k][2] / 100.0); posl.pop(k)
            else:
                k += 1
        mv = sum(al * (1 + ret / 100.0 * min(1.0, (j - (ex - h) + 0.5) / h)) for ex, al, ret in posl)
        eqv = cash + mv
        eqs[j - si + 1] = eqv
    eq = eqs / eqs[0]
    r = np.diff(eq) / eq[:-1]
    return r


def metrics_from_returns(r, ann=252.0):
    eq = np.cumprod(1.0 + r)
    n = len(r)
    cagr = eq[-1] ** (ann / n) - 1 if n > 0 else np.nan
    sd = r.std(ddof=1)
    sharpe = r.mean() / sd * math.sqrt(ann) if sd > 0 else np.nan
    pk = np.maximum.accumulate(eq)
    mdd = float(np.min(eq / pk - 1.0)) if n else np.nan
    return cagr * 100, sharpe, mdd * 100


BOOT_RULES = ['R1_zp08', 'R1_rr2', 'R1_ret5', 'R1_ret20lt20', 'R1_rr2_ret5', 'R1_rr2_ret20lt20', 'base_rr2', 'base_ret5']
boot_rows = []
rng = np.random.default_rng(20261220)
for ukey in UNIVS:
    rb = eq_series(sel_sets[(ukey, 'base')])
    mb = metrics_from_returns(rb)
    n = len(rb)
    blk = 20
    nblocks = int(math.ceil(n / blk))
    starts_pool = np.arange(n)  # circular
    for nm in BOOT_RULES:
        rr_ = eq_series(sel_sets[(ukey, nm)])
        m = metrics_from_returns(rr_)
        # paired circular block bootstrap of return difference
        idx = rng.integers(0, n, size=(2000, nblocks))
        offs = np.arange(blk)
        boot_idx = (idx[:, :, None] + offs[None, None, :]).reshape(2000, -1)[:, :n] % n
        rb_b = rb[boot_idx]; rr_b = rr_[boot_idx]
        out = []
        for arrb, arrr in ((rb_b, rr_b),):
            pass
        # vectorized metrics per rep
        def vm(arr):
            eq = np.cumprod(1.0 + arr, axis=1)
            cagr = eq[:, -1] ** (252.0 / arr.shape[1]) - 1
            sd = arr.std(axis=1, ddof=1)
            sharpe = arr.mean(axis=1) / sd * math.sqrt(252.0)
            pk = np.maximum.accumulate(eq, axis=1)
            mdd = (eq / pk - 1.0).min(axis=1)
            return cagr * 100, sharpe, mdd * 100
        cb, sb, db = vm(rb_b); cr, sr, dr = vm(rr_b)
        rec = dict(universe=ukey, rule=nm,
                   base_cagr=round(mb[0], 2), rule_cagr=round(m[0], 2),
                   base_sharpe=round(mb[1], 2), rule_sharpe=round(m[1], 2),
                   base_mdd=round(mb[2], 2), rule_mdd=round(m[2], 2),
                   d_cagr=round(m[0] - mb[0], 2), d_sharpe=round(m[1] - mb[1], 2), d_mdd=round(m[2] - mb[2], 2),
                   d_cagr_lo=round(float(np.percentile(cr - cb, 5)), 2), d_cagr_hi=round(float(np.percentile(cr - cb, 95)), 2),
                   d_sharpe_lo=round(float(np.percentile(sr - sb, 5)), 2), d_sharpe_hi=round(float(np.percentile(sr - sb, 95)), 2),
                   d_mdd_lo=round(float(np.percentile(dr - db, 5)), 2), d_mdd_hi=round(float(np.percentile(dr - db, 95)), 2),
                   p_cagr_pos=round(float((cr > cb).mean()), 3), p_sharpe_pos=round(float((sr > sb).mean()), 3),
                   p_mdd_better=round(float((dr > db).mean()), 3))
        boot_rows.append(rec)
boot = pd.DataFrame(boot_rows)
boot.to_csv(os.path.join(HERE, 'finalists_bootstrap.csv'), index=False, encoding='utf-8')
print('\n== block bootstrap (20d circular blocks, 2000 reps) vs base ==')
print(boot.to_string(index=False))

print('\nDONE')
