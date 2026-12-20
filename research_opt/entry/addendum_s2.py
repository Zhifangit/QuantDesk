# -*- coding: utf-8 -*-
"""ADDENDUM_S2：在 lead 指定的 S2 / S4 两个 top10&F 额外过滤池上，比较竞价规则与混合执行。

S2 universe = in_top10 & 三道过滤 & ret60<=20 & 2<=vol_ratio<=3
S4 universe = in_top10 & 三道过滤 & ret60<=20 & atr_pct<=5 & vol_ratio<=4
两个池都是 top10-buyable -> F + 额外过滤后的全部候选（未按竞价过滤）；
规则级评估 = universe & rule -> 每个 buy_date 按 pick_rank 取第一只（与主报告 U1 同法）。

输出: addendum_s2_results.csv（长表：pool×rule×period×execution）
      addendum_s2_wide.csv（主表：pool×rule×period）
      addendum_s2_trades.csv（每个 pool×规则选中的逐笔，含 r3 / 混合执行收益）
运行: python -X utf8 addendum_s2.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import common as C

HERE = os.path.dirname(os.path.abspath(__file__))
FEE = C.FEE
df = C.load()

# ---- universes
u_all = df['top'] & df['F']
S2_U = u_all & (df['ret60'] <= 20) & (df['vol_ratio'] >= 2) & (df['vol_ratio'] <= 3)
S4_U = u_all & (df['ret60'] <= 20) & (df['atr_pct'] <= 5) & (df['vol_ratio'] <= 4)
UNIVS = {
    'S2': ('in_top10 & F & ret60<=20 & 2<=vol_ratio<=3', S2_U),
    'S4': ('in_top10 & F & ret60<=20 & atr_pct<=5 & vol_ratio<=4', S4_U),
}

# ---- rules (a..e)
inz = df['inzone']; zp = df['zone_pos']; gap = df['gap_pct']
RULES = {
    'a': ('a 现规则: in_zone & gap>0 & zone_pos>=0.5', df['rule_now']),
    'b': ('b in_zone & gap>0 & zone_pos>=0.8', inz & (gap > 0) & (zp >= 0.8)),
    'c': ('c R1: in_zone & zone_pos>=0.8 (任意 gap)', inz & (zp >= 0.8)),
    'd': ('d R1 & rr_now<2', inz & (zp >= 0.8) & (df['rr_now'] < 2)),
    'e': ('e R1 & rr_now<2 & ret20<20%', inz & (zp >= 0.8) & (df['rr_now'] < 2) & (df['ret20'] < 20)),
}
PERIODS = [('full', '2015-01-01', '2026-12-31'), ('train_2015_2021', '2015-01-01', '2021-12-31'),
           ('oos_2022_2026', '2022-01-01', '2026-12-31'), ('2015_2019', '2015-01-01', '2019-12-31'),
           ('2024_2026', '2024-01-01', '2026-12-31')]


def stats(a):
    a = pd.to_numeric(pd.Series(a), errors='coerce').dropna().to_numpy(float) - FEE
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


def ci(a, n_boot=2000, seed=11):
    a = pd.to_numeric(pd.Series(a), errors='coerce').dropna().to_numpy(float) - FEE
    if len(a) < 2:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    m = a[rng.integers(0, len(a), size=(n_boot, len(a)))].mean(axis=1)
    return (round(float(np.percentile(m, 2.5)), 3), round(float(np.percentile(m, 97.5)), 3))


rows = []
trades = []
for pool, (udesc, um) in UNIVS.items():
    for rk, (rdesc, rm) in RULES.items():
        sel_all = df[rm & um]
        first = sel_all.groupby('buy_date', sort=False).head(1).copy()
        # hybrid execution: limit open*0.99 during T+1; if unfilled buy at T+1 close; exit buy+3 close
        fill = first['lim1_fill'].fillna(False).astype(bool)
        first['hybret'] = np.where(fill, first['lim1_ret'], first['e_close3'])
        first['pool'] = pool; first['rule'] = rk
        trades.append(first[['pool', 'rule', 'sig_date', 'buy_date', 'code', 'level', 'score',
                             'gap_pct', 'zone_pos', 'rr_now', 'ret20', 'ret5', 'ret60', 'vol_ratio', 'atr_pct',
                             'r1', 'r3', 'r5', 'e_close3', 'lim1_ret', 'hybret']].assign(
                                 lim1_fill=fill.values))
        for period, ds, de in PERIODS:
            ss = first[(first.sig_date >= ds) & (first.sig_date <= de)]
            for exe, col in (('open', 'r3'), ('hybrid1', 'hybret')):
                st = stats(ss[col])
                pf = C.portfolio(ss, ret_col=col, h=3, start=ds, end=de) if len(ss) else {}
                lo, hi = ci(ss[col])
                rows.append(dict(pool=pool, rule=rk, rule_desc=rdesc, execution=exe, period=period,
                                 n=st.get('n', 0), win=st.get('win'), mean=st.get('mean'), median=st.get('median'),
                                 avgwin=st.get('avgwin'), avgloss=st.get('avgloss'), pl=st.get('pl'), pf=st.get('pf'),
                                 t=st.get('t'), mean_ci_lo=lo, mean_ci_hi=hi,
                                 cagr=pf.get('cagr'), mdd=pf.get('mdd'), sharpe=pf.get('sharpe'),
                                 calmar=pf.get('calmar'), avg_expo=pf.get('avg_expo'),
                                 fill_pct=round(float(ss['lim1_fill'].fillna(False).mean() * 100), 1) if exe == 'hybrid1' and len(ss) else np.nan))
res = pd.DataFrame(rows)
# add deltas vs pool's rule a (open) within same period
base = res[(res.rule == 'a') & (res.execution == 'open')][['pool', 'period', 'mean', 'win', 'pf', 'cagr', 'mdd', 'sharpe', 'calmar', 'n']]
base = base.rename(columns={c: 'base_' + c for c in ['mean', 'win', 'pf', 'cagr', 'mdd', 'sharpe', 'calmar', 'n']})
res = res.merge(base, on=['pool', 'period'], how='left')
for c in ['mean', 'win', 'pf', 'cagr', 'mdd', 'sharpe', 'calmar']:
    res['d_' + c] = (res[c] - res['base_' + c]).round(3)
res['d_n_pct'] = ((res['n'] / res['base_n'] - 1) * 100).round(1)

res.to_csv(os.path.join(HERE, 'addendum_s2_results.csv'), index=False, encoding='utf-8')
tr = pd.concat(trades, ignore_index=True)
tr.to_csv(os.path.join(HERE, 'addendum_s2_trades.csv'), index=False, encoding='utf-8')

wide = res[res.execution == 'open'].copy()
wide.to_csv(os.path.join(HERE, 'addendum_s2_wide.csv'), index=False, encoding='utf-8')

# ---- console summary
pd.set_option('display.width', 500); pd.set_option('display.max_columns', 60); pd.set_option('display.max_rows', 200)
cols = ['pool', 'rule', 'period', 'n', 'win', 'mean', 'median', 'pf', 't', 'cagr', 'mdd', 'sharpe', 'calmar',
        'd_mean', 'd_cagr', 'd_sharpe', 'd_mdd', 'd_calmar']
print('\n=== OPEN execution (a-e) ===')
print(wide[cols].round(2).to_string(index=False))
print('\n=== HYBRID execution (limit open*0.99, unfilled->close) ===')
hy = res[res.execution == 'hybrid1']
print(hy[['pool', 'rule', 'period', 'n', 'fill_pct', 'win', 'mean', 'pf', 't', 'cagr', 'mdd', 'sharpe', 'calmar',
          'd_mean', 'd_cagr', 'd_sharpe', 'd_calmar']].round(2).to_string(index=False))
print('\nUniverse rows:', {k: int(v[1].sum()) for k, v in UNIVS.items()},
      'valid rule-a first:', wide[(wide.period == 'full') & (wide.rule == 'a')][['pool', 'n', 'mean']].to_dict('records'))
