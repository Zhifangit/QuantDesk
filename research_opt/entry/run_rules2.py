# -*- coding: utf-8 -*-
"""精修规则评估：zone_pos 阈值曲线、与 ret20/score/temp 等组合、分年度/分区间、bootstrap。

输出: rules2_results.csv, rules2_yearly.csv
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import common as C

HERE = os.path.dirname(os.path.abspath(__file__))
df = C.load()
gap = df['gap_pct']
zp = df['zone_pos']
inz = df['inzone']
bt = df['bt']
rule_now = df['rule_now']
full = df['full']
ret20 = df['ret20']
ret5 = df['ret5']
atr = df['atr_pct']
pct = df['pct_chg']
vol = df['vol_ratio']
score = df['score']

RULES = []


def add(name, family, desc, mask):
    m = pd.Series(mask, index=df.index).fillna(False).astype(bool)
    RULES.append(dict(name=name, family=family, desc=desc, mask=m))


add('base_ap', '基准', '现规则 in_zone & gap>0 & zone_pos>=0.5', rule_now)
for z in (0.50, 0.55, 0.60, 0.65, 0.70, 0.72, 0.75, 0.78, 0.80, 0.82, 0.85, 0.88, 0.90, 0.92, 0.95):
    add('inz_zp_%g' % z, 'zone曲线', '买区内 & zone_pos>=%g（不限 gap 正负）' % z, inz & (zp >= z))
add('inz_zp_0.8_gaplo', 'zone曲线', '买区内 & zone_pos>=0.8 & gap<=0（低开部分）', inz & (zp >= 0.8) & (gap <= 0))
add('inz_zp_0.8_gaphi', 'zone曲线', '买区内 & zone_pos>=0.8 & gap>0（高开部分）', inz & (zp >= 0.8) & (gap > 0))
for lo, hi in ((-3, -1), (-1, -0.5), (-0.5, -0.25), (-0.25, 0), (0, 0.25), (0.25, 0.5)):
    add('inz_zp0.8_gap_%g_%g' % (lo, hi), 'zone曲线',
        '买区内 & zone_pos>=0.8 & gap∈(%g,%g]' % (lo, hi),
        inz & (zp >= 0.8) & (gap > lo) & (gap <= hi))

# 组合：zone>=0.8 规则 + 风险过滤
r08 = inz & (zp >= 0.8)
for nm, desc, m in [
    ('ret20_10_20', 'ret20∈[10,20)%', (ret20 >= 10) & (ret20 < 20)),
    ('ret20_ge10', 'ret20>=10%', ret20 >= 10),
    ('ret20_lt20', 'ret20<20%', ret20 < 20),
    ('ret5_le10', 'ret5<=10%', ret5 <= 10),
    ('ret5_le5', 'ret5<=5%', ret5 <= 5),
    ('score85', 'score>=85', score >= 85),
    ('score80', 'score>=80', score >= 80),
    ('temp75', 'temp>=75', df['temp'] >= 75),
    ('rr_now_lt2', 'rr_now<2', df['rr_now'] < 2),
    ('atr_le5', 'atr<=5%', atr <= 5),
    ('atr_3_4.5', 'atr∈[3,4.5]', (atr >= 3) & (atr <= 4.5)),
    ('pctchg_lt9.5', 'T日涨幅<9.5%', pct < 9.5),
    ('open_ma5_lt10', '开盘/MA5<10%', df['open_ma5'] < 10),
    ('vol_lt4', 'vol_ratio<4', vol < 4),
]:
    add('z08_' + nm, 'zone0.8+过滤', 'zone>=0.8 规则 & ' + desc, r08 & m)
add('z08_ret20_10_20_score85', 'zone0.8+过滤', 'zone>=0.8 & ret20∈[10,20) & score>=85',
    r08 & (ret20 >= 10) & (ret20 < 20) & (score >= 85))
add('z08_ret20_10_20_rr2', 'zone0.8+过滤', 'zone>=0.8 & ret20∈[10,20) & rr_now<2',
    r08 & (ret20 >= 10) & (ret20 < 20) & (df['rr_now'] < 2))
add('z08_ret5_le10', 'zone0.8+过滤', 'zone>=0.8 & ret5<=10%', r08 & (ret5 <= 10))

# 对照：现规则+过滤（已在 run_rules 里，有些保留于此便于同表）
add('now_ret20_10_20', '基准+过滤', '现规则 & ret20∈[10,20)%', rule_now & (ret20 >= 10) & (ret20 < 20))
add('now_ret20_10_20_score85', '基准+过滤', '现规则 & ret20∈[10,20)% & score>=85',
    rule_now & (ret20 >= 10) & (ret20 < 20) & (score >= 85))
add('now_score85', '基准+过滤', '现规则 & score>=85', rule_now & (score >= 85))
add('now_rr_now_lt2', '基准+过滤', '现规则 & rr_now<2', rule_now & (df['rr_now'] < 2))
add('now_atr_3_4.5', '基准+过滤', '现规则 & atr∈[3,4.5]', rule_now & (atr >= 3) & (atr <= 4.5))

UNIVS = {
    'U1_top10F': ('in_top10 & 三道过滤', df['top'] & df['F']),
    'U2_F': ('全候选三道过滤', df['F']),
    'U0_all': ('全候选（不筛）', pd.Series(True, index=df.index)),
}


def stat_cols(s, fee=C.FEE, prefix=''):
    a = pd.to_numeric(pd.Series(s), errors='coerce').dropna().to_numpy(float) - fee
    n = len(a)
    if n == 0:
        return {prefix + k: np.nan for k in ('n', 'win', 'mean', 'median', 'pl', 'pf', 't', 'avgwin', 'avgloss', 'std')}
    w = a[a > 0]
    l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    return {
        prefix + 'n': n,
        prefix + 'win': round(float((a > 0).mean() * 100), 1),
        prefix + 'mean': round(float(a.mean()), 3),
        prefix + 'median': round(float(np.median(a)), 3),
        prefix + 'avgwin': round(float(w.mean()), 3) if len(w) else np.nan,
        prefix + 'avgloss': round(float(l.mean()), 3) if len(l) else np.nan,
        prefix + 'pl': round(float(w.mean() / abs(l.mean())), 2) if len(l) and len(w) and l.mean() != 0 else np.nan,
        prefix + 'pf': round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else np.nan,
        prefix + 'std': round(float(sd), 3) if n > 1 else np.nan,
        prefix + 't': round(float(a.mean() / (sd / np.sqrt(n))), 2) if n > 1 and sd > 0 else np.nan,
    }


def boot_ci(a, n_boot=3000, seed=42):
    a = pd.to_numeric(pd.Series(a), errors='coerce').dropna().to_numpy(float) - C.FEE
    n = len(a)
    if n < 2:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    m = a[idx].mean(axis=1)
    return (round(float(np.percentile(m, 2.5)), 3), round(float(np.percentile(m, 97.5)), 3))


rows = []
yr_rows = []
for ukey, (udesc, umask) in UNIVS.items():
    for r in RULES:
        sel = df[r['mask'] & umask]
        if len(sel) == 0:
            continue
        first = sel.groupby('buy_date', sort=False).head(1)
        rec = dict(rule=r['name'], family=r['family'], desc=r['desc'], universe=ukey)
        rec.update(stat_cols(first['r3'], prefix='f_'))
        rec['f_r1_mean'] = round(float((first['r1'] - C.FEE).mean()), 3) if first['r1'].notna().any() else np.nan
        rec['f_r1_win'] = round(float((first['r1'] > C.FEE).mean() * 100), 1) if first['r1'].notna().any() else np.nan
        rec['f_r5_mean'] = round(float((first['r5'] - C.FEE).mean()), 3) if first['r5'].notna().any() else np.nan
        rec.update(stat_cols(sel['r3'], prefix='a_'))
        for p, pre in (('train_2015_2021', 'tr_'), ('oos_2022_2026', 'oos_'),
                       ('2015_2019', 'p1519_'), ('2020_2026', 'p2026_'), ('2024_2026', 'p2426_')):
            s, e = C.PERIODS[p]
            rec.update(stat_cols(first.loc[(first.sig_date >= s) & (first.sig_date <= e), 'r3'], prefix=pre))
        rec['f_ci_lo'], rec['f_ci_hi'] = boot_ci(first['r3'])
        oo = first[first.sig_date >= '2022-01-01']
        rec['oos_ci_lo'], rec['oos_ci_hi'] = boot_ci(oo['r3'])
        pf = C.portfolio(first, ret_col='r3', h=3)
        rec.update({('port_full_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo', 'final')})
        for p, pre in (('train_2015_2021', 'port_tr_'), ('oos_2022_2026', 'port_oos_'),
                       ('2015_2019', 'port_1519_'), ('2020_2026', 'port_2026_'), ('2024_2026', 'port_2426_')):
            s, e = C.PERIODS[p]
            pp = C.portfolio(first, ret_col='r3', h=3, start=s, end=e)
            rec.update({(pre + k): v for k, v in pp.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        rows.append(rec)
        # yearly (only for U1/U2)
        if ukey in ('U1_top10F', 'U2_F'):
            for y in range(2015, 2027):
                g = first[first.sig_date.str[:4] == str(y)]
                if len(g) == 0:
                    continue
                yr_rows.append(dict(rule=r['name'], universe=ukey, year=y, n=len(g),
                                    win=round(float((g.r3 > C.FEE).mean() * 100), 1),
                                    mean=round(float((g.r3 - C.FEE).mean()), 3),
                                    median=round(float((g.r3 - C.FEE).median()), 3)))

out = pd.DataFrame(rows)
out.to_csv(os.path.join(HERE, 'rules2_results.csv'), index=False, encoding='utf-8')
pd.DataFrame(yr_rows).to_csv(os.path.join(HERE, 'rules2_yearly.csv'), index=False, encoding='utf-8')
print('saved rules2_results.csv', out.shape, 'rules', len(RULES), 'yearly', len(yr_rows))
print('\n-- zone curve (inz & zp>=z) --')
cols = ['rule', 'f_n', 'f_win', 'f_mean', 'f_pf', 'f_t', 'tr_mean', 'oos_mean', 'oos_t',
        'port_full_cagr', 'port_full_mdd', 'port_full_sharpe', 'port_full_calmar',
        'port_oos_cagr', 'port_oos_sharpe']
for u in ('U1_top10F', 'U2_F', 'U0_all'):
    d = out[(out.universe == u) & (out.family == 'zone曲线')]
    print('\n', u)
    print(d[cols].to_string(index=False))
print('\n-- zone0.8+filter & base filters --')
for u in ('U1_top10F', 'U2_F'):
    d = out[(out.universe == u) & (out.family.isin(['zone0.8+过滤', '基准+过滤', '基准']))]
    print('\n', u)
    print(d[cols].to_string(index=False))
