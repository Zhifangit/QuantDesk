# -*- coding: utf-8 -*-
"""用户口径：全票池 filter-first——先把所有公式可买档候选施加质量/竞价/量能过滤，
再从所有通过者中按（满仓优先, score 降序）取每日第1；不做 topN 事前截断。
联合网格（2021–2026）：vr×pos×atr×ret×amt = 8×5×4×9×18 = 25,920 组合；输出 filterfirst_grid_results.pkl。
对照：topN-before-filter（现有 D/H/B）。
"""
import os, sys, time, pickle
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl')); G = fg._G
vr = G['vol_ratio']; pos = G['pos_in_60d']; atr = G['atr_pct']; ret = G['ret60']; amt = G['amt_pct']; vb = G['verdict_buy']; bi = G['bi']
VRS = fg.VRV; POS = fg.POSV; ATR = fg.ATRV; RET = fg.RETV; AMTS = fg.AMOUNTS
rows = []; t0 = time.time()
for (a, b) in VRS:
    for p in POS:
        for at in ATR:
            for rt in RET:
                m = (vr >= a) & (vr <= b) & (pos <= p) & np.isfinite(ret) & (ret <= rt) & vb & np.isfinite(amt)
                if at > 0: m &= atr <= at
                idx = np.flatnonzero(m)
                if len(idx) == 0: continue
                d = bi[idx]; first = idx[np.r_[True, d[1:] != d[:-1]]]  # first passing per day in base order (满仓优先, score desc)
                for am in AMTS:
                    sel = first[amt[first] >= am]
                    if len(sel) < 5: continue
                    ev = fg._eval_sel(sel)
                    if ev is None: continue
                    rows.append(dict(amt_min=am, vr_min=a, vr_max=b, pos60_max=p, atr_max=at, ret60_max=rt,
                                     n=ev[0], win=ev[1], mean=ev[2], pf=ev[3], t=ev[4], taken=ev[5], final=ev[6], cagr=ev[7], mdd=ev[8], sharpe=ev[9], calmar=ev[10]))
    print('[ff] vr', a, b, 'rows', len(rows), 'elapsed %.1f' % (time.time()-t0), flush=True)
r = pd.DataFrame(rows); r.to_pickle(os.path.join(DATA, 'filterfirst_grid_results.pkl')); r.to_csv(os.path.join(DATA, 'filterfirst_grid_results.csv.gz'), index=False, encoding='utf-8-sig', compression='gzip')
print('[ff] rows', len(r), 'elapsed %.1f' % (time.time()-t0), flush=True)
q = r[(r.n >= 100) & (r.mdd >= -25)].copy(); print('eligible n>=100,mdd>=-25', len(q))
cols = ['amt_min','vr_min','vr_max','pos60_max','atr_max','ret60_max','n','win','mean','pf','t','cagr','mdd','sharpe','calmar']
for c in ['cagr','sharpe','calmar']:
    print('\nTOP by', c); print(q.sort_values(c, ascending=False).head(10)[cols].to_string(index=False))
# current D filter-first & baseline rows
for nm, am, vlo, vhi, p, at, rt in [('D_ff',50,1.8,3.0,.9,5.5,26),('H_ff',52,1.5,5.0,.9,0.0,26),('B_ff',50,1.8,5.0,.9,5.0,24),('old_ff',50,2.0,3.0,.9,0.0,20)]:
    z = r[(r.amt_min==am)&(r.vr_min==vlo)&(r.vr_max==vhi)&(r.pos60_max==p)&(r.atr_max==at)&(r.ret60_max==rt)]
    if len(z): print(nm, z.iloc[0][cols].to_dict())
