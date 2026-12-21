# -*- coding: utf-8 -*-
"""Phase3a（探索）：2021–2026 市场外部因子（本地 emo_daily：宽度/涨停情绪/连板/成交额/沪深300/基差）
在三条基线（D / 收益最高 H / 最佳平衡 B）上做日级额外过滤的增量初筛。
注意：这里先用全 2021–26 找最佳阈值，是探索性 in-sample；Phase3 正式部分会做滚动/2026 留出确认。
"""
import os, sys, json, pickle
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
PREP = os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl')
fg.init_worker(PREP); G = fg._G
BASE = {
 'D': dict(amt_min=50, top_n=15, vr_min=1.8, vr_max=3.0, pos60_max=.9, atr_max=5.5, ret60_max=26),
 'H': dict(amt_min=52, top_n=20, vr_min=1.5, vr_max=5.0, pos60_max=.9, atr_max=0.0, ret60_max=26),
 'B': dict(amt_min=50, top_n=10, vr_min=1.8, vr_max=5.0, pos60_max=.9, atr_max=5.0, ret60_max=24),
 'old': dict(amt_min=50, top_n=10, vr_min=2.0, vr_max=3.0, pos60_max=.9, atr_max=0.0, ret60_max=20),
}

def sel_for(p):
    vr=G['vol_ratio']; po=G['pos_in_60d']; atr=G['atr_pct']; ret=G['ret60']; rank=G['rank_all']; vb=G['verdict_buy']; amt=G['amt_pct']; bi=G['bi']
    m=(vr>=p['vr_min'])&(vr<=p['vr_max'])&(po<=p['pos60_max'])&np.isfinite(ret)&(ret<=p['ret60_max'])&vb&np.isfinite(amt)
    if p['atr_max']>0: m&=atr<=p['atr_max']
    idx=np.flatnonzero(m&(rank<=p['top_n'])); d=bi[idx]; first=idx[np.r_[True,d[1:]!=d[:-1]]]; return first[amt[first]>=p['amt_min']]

emo = pd.read_csv(os.path.join(DATA, 'emo_features_2021_2026.csv'))
emo['date'] = emo['date'].astype(str).str[:10]
# 派生平滑/变化因子（市场级）
for c in ['breadth', 'zt_dt', 'zt_ratio', 'zbr', 'maxboard', 'lb', 'lb4', 'yizi', 'amt', 'amt_pct250', 'jinji', 'med', 'hs_ret5', 'hs_ret20', 'hs_vol20']:
    emo[c + '_ma5'] = emo[c].rolling(5, min_periods=3).mean()
    emo[c + '_chg5'] = emo[c] - emo[c].shift(5)
emo = emo[emo.date >= '2021-01-04'].reset_index(drop=True)
FACTORS = ['breadth','zt_dt','zt_ratio','zbr','maxboard','lb','lb4','yizi','amt','amt_pct250','jinji','med','hs_ret1','hs_ret5','hs_ret20','hs_above20','hs_above60','hs_vol20','if_basis','im_basis']
for c in list(FACTORS):
    if c + '_ma5' in emo.columns: FACTORS.append(c + '_ma5')
    if c + '_chg5' in emo.columns: FACTORS.append(c + '_chg5')
FACTORS = sorted(set(FACTORS))
# dates: trading dates from prepared; thresholds on all 2021-26 dates in emo
sel = {k: sel_for(p) for k, p in BASE.items()}
for k, s in sel.items():
    ev = fg._eval_sel(s); print('BASE', k, 'n=%d cagr=%.2f mdd=%.2f sharpe=%.2f calmar=%.2f' % (ev[0], ev[7], ev[8], ev[9], ev[10]), flush=True)

rows = []
q_levels = [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95]
for k, s in sel.items():
    ds = G['sig_date'][s]
    for fac in FACTORS:
        if fac not in emo.columns: continue
        mp = emo.set_index('date')[fac]
        vals = mp.reindex(ds).values
        valid = np.isfinite(vals)
        if valid.sum() < 20: continue
        basevals = emo[fac].dropna().values; nuniq = len(np.unique(basevals))
        if nuniq <= 2: qs = [0.5]
        else: qs = q_levels
        for q in qs:
            thr = float(np.quantile(basevals, q))
            for direc in ('ge', 'le'):
                m = valid & ((vals >= thr) if direc == 'ge' else (vals <= thr))
                if m.sum() < 30: continue
                ss = s[m]; ev = fg._eval_sel(ss)
                if ev is None: continue
                rows.append(dict(base=k, factor=fac, direction=direc, q=q, threshold=round(thr, 4), n=ev[0], win=ev[1], mean=ev[2], pf=ev[3], t=ev[4], final=ev[6], cagr=ev[7], mdd=ev[8], sharpe=ev[9], calmar=ev[10]))
        print('done', k, fac, 'rows', len(rows), flush=True)
r = pd.DataFrame(rows)
r.to_csv(os.path.join(DATA, 'emo_factor_screen_2021_2026.csv'), index=False, encoding='utf-8-sig')
# summarize best improvements vs base
for k in BASE:
    b = fg._eval_sel(sel[k]); bm = dict(cagr=b[7], mdd=b[8], sharpe=b[9], calmar=b[10], n=b[0])
    x = r[r.base == k].copy()
    x['dcagr'] = x.cagr - bm['cagr']; x['dsharpe'] = x.sharpe - bm['sharpe']; x['dcalmar'] = x.calmar - bm['calmar']
    print('\n===', k, 'base', bm, '===')
    print('top by cagr delta (n>=60):'); print(x[x.n>=60].sort_values('dcagr', ascending=False).head(10)[['factor','direction','q','threshold','n','win','mean','cagr','mdd','sharpe','calmar','dcagr','dsharpe']].to_string(index=False))
    print('top by calmar (n>=60):'); print(x[x.n>=60].sort_values('dcalmar', ascending=False).head(10)[['factor','direction','q','threshold','n','win','mean','cagr','mdd','sharpe','calmar','dcagr','dcalmar']].to_string(index=False))
