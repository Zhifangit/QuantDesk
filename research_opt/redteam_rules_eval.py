# -*- coding: utf-8 -*-
"""红队追加：同一批 fast 候选上比较 旧基准 / S1(ret60) / S2(+vr<=3) 在 two universes 的表现"""
import os, sys, json, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import numpy as np, pandas as pd
import backtest_fast as bf

CACHE = os.path.join(ROOT, 'research_opt', 'fast_candidates.pkl')
cdf = pd.read_pickle(CACHE)
print('cached candidates', len(cdf), flush=True)
u = None
try:
    u = {ln.strip() for ln in open(os.path.join(ROOT, 'v32_universe.txt'), encoding='utf-8') if ln.strip()}
except Exception:
    pass
windows = [('full', None, None), ('2015-2016', None, '2016-12-18'), ('train_2015_2021', None, '2021-12-31'),
           ('oos_2022_2026', '2022-01-01', None), ('2015_2019', None, '2019-12-31'),
           ('2020_2026', '2020-01-01', None), ('2024_2026', '2024-01-01', None)]
rules = {
    'base_F305 (三滤,无ret60/vr上限)': lambda t: (t.vol_ratio >= 2) & (t.pos_in_60d <= 0.9) & (t.amt_pct >= 50),
    'S1_ret60 (三滤+ret60<=20)': lambda t: (t.vol_ratio >= 2) & (t.pos_in_60d <= 0.9) & (t.amt_pct >= 50) & (t.ret60 <= 20),
    'S2 (三滤+ret60<=20+vr<=3)': lambda t: (t.vol_ratio >= 2) & (t.pos_in_60d <= 0.9) & (t.amt_pct >= 50) & (t.ret60 <= 20) & (t.vol_ratio <= 3),
}
summary = {}
for uname, uc in [('frozen_1073', u), ('all_3016', None)]:
    d = cdf if uc is None else cdf[cdf.code.isin(uc)]
    d = d.copy()
    d['_lv'] = np.where(d.level == '满仓猛干', 0, 1)
    d = d.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True])
    d['rk_all'] = d.groupby('sig_date').cumcount() + 1
    top = d[d.rk_all <= 10].copy()
    print('\n==========', uname, 'candidates top10=', len(top), '==========', flush=True)
    for rname, fn in rules.items():
        p = top[fn(top) & top.verdict.isin(['出手', '谨慎出手'])].copy()
        p['rk'] = p.groupby('buy_date').cumcount() + 1
        p = bf.attach_returns(p)
        rk1 = p[p.rk == 1].sort_values(['buy_date', 'sig_date'])
        print('\n--- %s / %s: rank1=%d all=%d ---' % (uname, rname, len(rk1), len(p)), flush=True)
        rec = {'rank1': len(rk1), 'all': len(p), 'periods': {}}
        for lab, lo, hi in windows:
            s = rk1
            if lo: s = s[s.sig_date >= lo]
            if hi: s = s[s.sig_date <= hi]
            pm = bf.portfolio_rk1(s, start=lo or '2015-01-05', end=hi) if len(s) else {}
            mt = bf._trade_stats(s)
            rec['periods'][lab] = {'trade': mt, 'portfolio': pm}
            print('%-16s n=%3d win=%5.1f mean=%+5.2f pf=%4.2f | CAGR=%5.2f MDD=%6.2f Sharpe=%.2f' % (
                lab, mt.get('n', 0), mt.get('win', 0) or 0, mt.get('mean', 0) or 0, mt.get('pf', 0) or 0,
                float(pm.get('cagr', 0) or 0), float(pm.get('mdd', 0) or 0), float(pm.get('sharpe', 0) or 0)), flush=True)
        summary.setdefault(uname, {})[rname] = rec
        p.to_csv(os.path.join(ROOT, 'research_opt', 'redteam_%s_%s.csv' % (uname, rname.split(' ')[0])), index=False, encoding='utf-8-sig')
with open(os.path.join(ROOT, 'research_opt', 'redteam_rules_summary.json'), 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
print('\nDONE', flush=True)
