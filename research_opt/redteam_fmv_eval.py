# -*- coding: utf-8 -*-
"""按用户口径：00/60 主板非ST + fmv>=100亿（不炒小炒差），去掉换手 0.5–20% 限制。
用 fast 候选缓存比较旧基准/S1/S2；当前快照 fmv 过滤历史的 lookahead 近似仍存在（与 fullpool live 池同法）。
"""
import os, sys, json, sqlite3
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import numpy as np, pandas as pd
import backtest_fast as bf

cdf = pd.read_pickle(os.path.join(ROOT, 'research_opt', 'fast_candidates.pkl'))
con = sqlite3.connect('file:' + os.path.join(ROOT, 'data', 'quant.db').replace('\\', '/') + '?mode=ro', uri=True)
rows = con.execute("select s.code,s.name,e.float_mv,e.turnover from spot s join ext_quote e on e.code=s.code "
                   "where (s.code like '00%' or s.code like '60%') and e.float_mv>=100 and e.float_mv<=99999").fetchall()
con.close()
fmv = {r[0] for r in rows if not any(k in (r[1] or '') for k in ('ST', '退'))}
uni1073 = {ln.strip() for ln in open(os.path.join(ROOT, 'v32_universe.txt'), encoding='utf-8') if ln.strip()}
print('fmv100 non-ST mainboard codes=%d (in1073=%d)' % (len(fmv), len(fmv & uni1073)), flush=True)
windows = [('full', None, None), ('2015-2016', None, '2016-12-18'), ('train_2015_2021', None, '2021-12-31'),
           ('oos_2022_2026', '2022-01-01', None), ('2015_2019', None, '2019-12-31'),
           ('2020_2026', '2020-01-01', None), ('2024_2026', '2024-01-01', None)]
rules = {
    'base_F305': lambda t: (t.vol_ratio >= 2) & (t.pos_in_60d <= 0.9) & (t.amt_pct >= 50),
    'S1_ret60': lambda t: (t.vol_ratio >= 2) & (t.pos_in_60d <= 0.9) & (t.amt_pct >= 50) & (t.ret60 <= 20),
    'S2': lambda t: (t.vol_ratio >= 2) & (t.pos_in_60d <= 0.9) & (t.amt_pct >= 50) & (t.ret60 <= 20) & (t.vol_ratio <= 3),
}
summary = {}
for uname, uc in [('fmv100', fmv), ('fmv100_in1073', fmv & uni1073)]:
    d = cdf[cdf.code.isin(uc)].copy()
    d['_lv'] = np.where(d.level == '满仓猛干', 0, 1)
    d = d.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True])
    d['rk_all'] = d.groupby('sig_date').cumcount() + 1
    top = d[d.rk_all <= 10].copy()
    print('\n==========', uname, 'codes=', len(uc), 'top10 rows=', len(top), '==========', flush=True)
    for rname, fn in rules.items():
        p = top[fn(top) & top.verdict.isin(['出手', '谨慎出手'])].copy()
        p['rk'] = p.groupby('buy_date').cumcount() + 1
        p = bf.attach_returns(p)
        rk1 = p[p.rk == 1].sort_values(['buy_date', 'sig_date'])
        rec = {'rank1': len(rk1), 'all': len(p), 'periods': {}}
        print('\n--- %s / %s: rank1=%d all=%d ---' % (uname, rname, len(rk1), len(p)))
        for lab, lo, hi in windows:
            s = rk1
            if lo: s = s[s.sig_date >= lo]
            if hi: s = s[s.sig_date <= hi]
            mt = bf._trade_stats(s)
            pm = bf.portfolio_rk1(s, start=lo or '2015-01-05', end=hi) if len(s) else {}
            rec['periods'][lab] = {'trade': mt, 'portfolio': pm}
            print('%-16s n=%3d win=%5.1f mean=%+5.2f pf=%4.2f | CAGR=%5.2f MDD=%6.2f Sharpe=%.2f' % (
                lab, mt.get('n', 0), mt.get('win', 0) or 0, mt.get('mean', 0) or 0, mt.get('pf', 0) or 0,
                float(pm.get('cagr', 0) or 0), float(pm.get('mdd', 0) or 0), float(pm.get('sharpe', 0) or 0)), flush=True)
        summary.setdefault(uname, {})[rname] = rec
        p.to_csv(os.path.join(ROOT, 'research_opt', 'redteam_%s_%s.csv' % (uname, rname)), index=False, encoding='utf-8-sig')
with open(os.path.join(ROOT, 'research_opt', 'redteam_fmv100_summary.json'), 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
print('\nDONE')
