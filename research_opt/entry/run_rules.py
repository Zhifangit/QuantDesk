# -*- coding: utf-8 -*-
"""竞价/开盘规则 + 风险过滤：规则级评估（每日按 pick_rank 取第一只 / 全部信号）。

输出: rules_results.csv（每个 rule × universe 一行）、rules_finalists.json
运行: python -X utf8 run_rules.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import common as C

HERE = os.path.dirname(os.path.abspath(__file__))
T0 = time.time()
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


# ---- 基准
add('base_ap', '基准', '现规则：买区内 & gap>0 & zone_pos>=0.5', rule_now)
add('no_auction', '基准', '不做竞价确认（universe 内所有候选）', pd.Series(True, index=df.index))
add('inzone_any', '基准', '买区内（任意 gap / zone_pos）', inz)

# ---- A. 现规则框架内：gap 下限 / 上限收紧
for g in (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40):
    add('now_gapge_%g' % g, 'gap收紧', '现规则 & gap>=%g%%' % g, rule_now & (gap >= g))
for g in (0.25, 0.30, 0.35, 0.40, 0.45):
    add('now_gaple_%g' % g, 'gap收紧', '现规则 & gap<=%g%%' % g, rule_now & (gap <= g))

# ---- B. 现规则框架内：zone_pos 阈值
for z in (0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95):
    add('now_zpge_%g' % z, 'zp收紧', '现规则 & zone_pos>=%g' % z, rule_now & (zp >= z))
add('now_zp_50_80', 'zp收紧', '现规则 & zone_pos<0.80（只买 0.5~0.8）', rule_now & (zp < 0.80))
add('now_zp_50_70', 'zp收紧', '现规则 & zone_pos<0.70（只买 0.5~0.7）', rule_now & (zp < 0.70))
add('now_zp_70_90', 'zp收紧', '现规则 & 0.70<=zone_pos<0.90', rule_now & (zp >= 0.70) & (zp < 0.90))

# ---- C. 买区内 gap 下限 × zone_pos 下限 的二维网格（含基准格 g=0,z=0.5）
for g in (-1.0, -0.5, 0.0, 0.15, 0.25):
    for z in (0.5, 0.65, 0.8, 0.9):
        if g == 0.0 and z == 0.5:
            continue
        add('grid_g%g_z%g' % (g, z), '买区内网格',
            '买区内 & gap>%g%% & zone_pos>=%g' % (g, z), inz & (gap > g) & (zp >= z))
# 只接受低开（相对现规则是“新增”的部分，用于解释网格）
add('grid_lowonly_g-1_z50', '买区内网格', '买区内 & -1<gap<=0 & zone_pos>=0.5', inz & (gap > -1) & (gap <= 0) & (zp >= 0.5))
add('grid_lowonly_g-1_z80', '买区内网格', '买区内 & -1<gap<=0 & zone_pos>=0.8', inz & (gap > -1) & (gap <= 0) & (zp >= 0.8))
add('grid_lowonly_g-0.5_z80', '买区内网格', '买区内 & -0.5<gap<=0 & zone_pos>=0.8', inz & (gap > -0.5) & (gap <= 0) & (zp >= 0.8))
add('grid_highonly_g0', '买区内网格', '买区内 & gap>0（任意 zone_pos）', inz & (gap > 0))

# ---- D. 追强：开盘高于买区上沿（gap>0.5%，over_buy）
ob = bt & (gap > 0.5)
for a, b in ((0.5, 1.0), (0.5, 1.5), (0.5, 2.0), (0.5, 3.0), (1.0, 2.0), (1.0, 3.0), (2.0, 3.0), (1.0, 5.0)):
    add('ob_%g_%g' % (a, b), '追强over_buy', 'gap∈(%g%%,%g%%]（开盘高于买区上沿）' % (a, b),
        ob & (gap <= b) if a == 0.5 else bt & (gap > a) & (gap <= b))
add('ob_any', '追强over_buy', 'gap>0.5%（任意追强）', ob)
add('cur_plus_ob_le1', '追强over_buy', '现规则 OR gap∈(0.5,1]', rule_now | (bt & (gap > 0.5) & (gap <= 1.0)))
add('cur_plus_ob_le2', '追强over_buy', '现规则 OR gap∈(0.5,2]', rule_now | (bt & (gap > 0.5) & (gap <= 2.0)))
add('cur_plus_ob_le3', '追强over_buy', '现规则 OR gap∈(0.5,3]', rule_now | (bt & (gap > 0.5) & (gap <= 3.0)))
add('gap_pos_le1', '追强over_buy', 'gap∈(0,1]（现规则+追强到1%）', bt & (gap > 0) & (gap <= 1.0))
add('gap_pos_le2', '追强over_buy', 'gap∈(0,2]（现规则+追强到2%）', bt & (gap > 0) & (gap <= 2.0))
add('gap_pos_le3', '追强over_buy', 'gap∈(0,3]（现规则+追强到3%）', bt & (gap > 0) & (gap <= 3.0))
add('ob_le2_gapatr_le0.15', '追强over_buy', 'gap∈(0.5,2] & gap/ATR<=0.15', bt & (gap > 0.5) & (gap <= 2.0) & (df['gap_over_atr'] <= 0.15))
add('ob_le2_gapatr_le0.20', '追强over_buy', 'gap∈(0.5,2] & gap/ATR<=0.20', bt & (gap > 0.5) & (gap <= 2.0) & (df['gap_over_atr'] <= 0.20))

# ---- E. 风险/过滤条件（叠加在现规则上；全部为 T 日收盘已知或 9:25 开盘可见）
E = [
    ('score_ge_80', 'score>=80', score >= 80),
    ('score_ge_85', 'score>=85', score >= 85),
    ('score_ge_90', 'score>=90', score >= 90),
    ('ret20_10_20', 'ret20∈[10,20)%', (ret20 >= 10) & (ret20 < 20)),
    ('ret20_ge_10', 'ret20>=10%', ret20 >= 10),
    ('ret20_lt_20', 'ret20<20%', ret20 < 20),
    ('ret20_5_25', 'ret20∈[5,25)%', (ret20 >= 5) & (ret20 < 25)),
    ('ret5_le_10', 'ret5<=10%', ret5 <= 10),
    ('ret5_le_5', 'ret5<=5%', ret5 <= 5),
    ('ret5_le_15', 'ret5<=15%', ret5 <= 15),
    ('atr_le_4.5', 'atr<=4.5%', atr <= 4.5),
    ('atr_le_5', 'atr<=5%', atr <= 5),
    ('atr_le_4', 'atr<=4%', atr <= 4),
    ('atr_3_4.5', 'atr∈[3,4.5)%', (atr >= 3) & (atr <= 4.5)),
    ('atr_ge_3', 'atr>=3%', atr >= 3),
    ('pctchg_0_2', 'T日涨幅∈[0,2)%', (pct >= 0) & (pct < 2)),
    ('pctchg_lt_9.5', 'T日涨幅<9.5%', pct < 9.5),
    ('pctchg_ge_9.5', 'T日涨幅>=9.5%（涨停近似）', pct >= 9.5),
    ('pctchg_gt_0', 'T日涨幅>0', pct > 0),
    ('open_ma5_lt_10', '开盘/MA5<10%', df['open_ma5'] < 10),
    ('open_ma5_lt_8', '开盘/MA5<8%', df['open_ma5'] < 8),
    ('open_ma10_lt_10', '开盘/MA10<10%', df['open_ma10'] < 10),
    ('vol_lt_4', 'vol_ratio<4', vol < 4),
    ('vol_ge_2.5', 'vol_ratio>=2.5', vol >= 2.5),
    ('vol_lt_3.5', 'vol_ratio<3.5', vol < 3.5),
    ('pos60_le_0.85', 'pos_in_60d<=0.85', df['pos_in_60d'] <= 0.85),
    ('rr_now_lt_2', 'rr_now<2', df['rr_now'] < 2),
    ('risk_lt_8', 'risk_pct<8%', df['risk_pct'] < 8),
    ('temp_ge_50', 'temp>=50', df['temp'] >= 50),
    ('temp_ge_75', 'temp>=75', df['temp'] >= 75),
    ('temp_45_75', 'temp∈[45,75)', (df['temp'] >= 45) & (df['temp'] < 75)),
    ('hs_dret_lt_0', 'T日沪深300跌', df['hs_dret'] < 0),
    ('dayclose_0.6_0.8', 'T日收盘日内位置∈[0.6,0.8)', (df['day_close_pos'] >= 0.6) & (df['day_close_pos'] < 0.8)),
    ('amtpct_ge_70', 'amt_pct>=70', df['amt_pct'] >= 70),
    ('gapatr_le_0.12', 'gap/ATR<=0.12', df['gap_over_atr'] <= 0.12),
    ('open_t_high_ge_0', '开盘>=T日最高', df['open_t_high'] >= 0),
    ('open_t_high_lt_-3', '开盘低于T日最高3%以上', df['open_t_high'] < -3),
    ('level_full', '满仓猛干', full),
    ('rsi6_lt_70', 'rsi6<70', df['rsi6'] < 70),
]
for nm, desc, m in E:
    add('now_' + nm, '风险过滤', '现规则 & ' + desc, rule_now & m)

# ---- F. 组合候选：放宽/收紧 + 过滤（先给若干先验组合）
add('combo_ob_le2_score85', '组合', 'gap∈(0.5,2] & score>=85', bt & (gap > 0.5) & (gap <= 2.0) & (score >= 85))
add('combo_cur_ob_le2_ret20_10_20', '组合', '(现规则 OR gap∈(0.5,2]) & ret20∈[10,20)%',
    (rule_now | (bt & (gap > 0.5) & (gap <= 2.0))) & (ret20 >= 10) & (ret20 < 20))
add('combo_gap_0_2_score85', '组合', 'gap∈(0,2] & score>=85', bt & (gap > 0) & (gap <= 2.0) & (score >= 85))
add('combo_now_ret20_10_20_score85', '组合', '现规则 & ret20∈[10,20)% & score>=85', rule_now & (ret20 >= 10) & (ret20 < 20) & (score >= 85))
add('combo_now_ret20_10_20_ret5le10', '组合', '现规则 & ret20∈[10,20)% & ret5<=10', rule_now & (ret20 >= 10) & (ret20 < 20) & (ret5 <= 10))
add('combo_now_zpge80_ret20_10_20', '组合', '现规则 & zone_pos>=0.8 & ret20∈[10,20)%', rule_now & (zp >= 0.8) & (ret20 >= 10) & (ret20 < 20))
add('combo_now_temp75_ret20_10_20', '组合', '现规则 & temp>=75 & ret20∈[10,20)%', rule_now & (df['temp'] >= 75) & (ret20 >= 10) & (ret20 < 20))

UNIVS = {
    'U1_top10F': ('P1口径: in_top10 & 三道过滤', df['top'] & df['F']),
    'U2_F': ('P2口径: 全候选三道过滤', df['F']),
    'U0_all': ('全候选可买档（不筛）', pd.Series(True, index=df.index)),
}


def stat_cols(s, fee=C.FEE, prefix=''):
    a = pd.to_numeric(pd.Series(s), errors='coerce').dropna().to_numpy(float) - fee
    n = len(a)
    if n == 0:
        return {prefix + k: v for k, v in dict(n=0, win=np.nan, mean=np.nan, median=np.nan, pl=np.nan, pf=np.nan, t=np.nan).items()}
    w = a[a > 0]
    l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    return {
        prefix + 'n': n,
        prefix + 'win': round(float((a > 0).mean() * 100), 1),
        prefix + 'mean': round(float(a.mean()), 3),
        prefix + 'median': round(float(np.median(a)), 3),
        prefix + 'pl': round(float(w.mean() / abs(l.mean())), 2) if len(l) and len(w) and l.mean() != 0 else np.nan,
        prefix + 'pf': round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else np.nan,
        prefix + 't': round(float(a.mean() / (sd / np.sqrt(n))), 2) if n > 1 and sd > 0 else np.nan,
    }


def boot_ci(a, n_boot=1000, seed=42):
    a = pd.to_numeric(pd.Series(a), errors='coerce').dropna().to_numpy(float) - C.FEE
    n = len(a)
    if n < 2:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    m = a[idx].mean(axis=1)
    return (round(float(np.percentile(m, 2.5)), 3), round(float(np.percentile(m, 97.5)), 3))


rows = []
for ukey, (udesc, umask) in UNIVS.items():
    for r in RULES:
        sel = df[r['mask'] & umask]
        if len(sel) == 0:
            continue
        first = sel.groupby('buy_date', sort=False).head(1)
        rec = dict(rule=r['name'], family=r['family'], desc=r['desc'], universe=ukey, u_desc=udesc)
        rec.update(stat_cols(first['r3'], prefix='f_'))
        rec['f_r1_mean'] = round(float((first['r1'] - C.FEE).mean()), 3) if first['r1'].notna().any() else np.nan
        rec['f_r5_mean'] = round(float((first['r5'] - C.FEE).mean()), 3) if first['r5'].notna().any() else np.nan
        rec['f_r1_win'] = round(float((first['r1'] > C.FEE).mean() * 100), 1) if first['r1'].notna().any() else np.nan
        # all signals (no rank-1 restriction)
        rec.update(stat_cols(sel['r3'], prefix='a_'))
        # periods
        for p, pre in (('train_2015_2021', 'tr_'), ('oos_2022_2026', 'oos_'),
                       ('2015_2019', 'p1519_'), ('2020_2026', 'p2026_'), ('2024_2026', 'p2426_')):
            s, e = C.PERIODS[p]
            rec.update(stat_cols(first.loc[(first.sig_date >= s) & (first.sig_date <= e), 'r3'], prefix=pre))
        # bootstrap CI (full and OOS)
        rec['f_ci_lo'], rec['f_ci_hi'] = boot_ci(first['r3'])
        oo = first[first.sig_date >= '2022-01-01']
        rec['oos_ci_lo'], rec['oos_ci_hi'] = boot_ci(oo['r3'])
        # portfolio: full / train / oos
        pf = C.portfolio(first, ret_col='r3', h=3)
        rec.update({('port_full_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        rec['port_full_final'] = pf['final']
        for p, pre in (('train_2015_2021', 'port_tr_'), ('oos_2022_2026', 'port_oos_'),
                       ('2015_2019', 'port_1519_'), ('2020_2026', 'port_2026_'), ('2024_2026', 'port_2426_')):
            s, e = C.PERIODS[p]
            pp = C.portfolio(first, ret_col='r3', h=3, start=s, end=e)
            rec.update({(pre + k): v for k, v in pp.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        rows.append(rec)
    print('universe %s done: %d rules, %.1fs' % (ukey, len(RULES), time.time() - T0))

out = pd.DataFrame(rows)
out.to_csv(os.path.join(HERE, 'rules_results.csv'), index=False, encoding='utf-8')
print('saved rules_results.csv', out.shape, 'rules=%d' % len(RULES))
print('unique rule names:', out['rule'].nunique())
