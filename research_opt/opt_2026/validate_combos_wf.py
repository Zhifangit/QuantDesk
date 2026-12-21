# -*- coding: utf-8 -*-
"""Phase2/3 组合规则滚动验证：在 D/H/B 基线上叠加/替换多个有效函数或外部条件。
每折只用训练段分位阈值，测试下一年；同时 2021–25→2026 一次性留出。
输出 wf_combo_validation.csv。
"""
import os, sys, time
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl')); G = fg._G
alt = pd.read_pickle(os.path.join(DATA, 'alt_features_base_v2.pkl'))
emo = pd.read_csv(os.path.join(DATA, 'emo_features_2021_2026.csv')); emo['date'] = emo['date'].astype(str).str[:10]
for c in ['breadth', 'zt_dt', 'zt_ratio', 'zbr', 'maxboard', 'lb', 'lb4', 'yizi', 'amt', 'amt_pct250', 'jinji', 'med', 'hs_ret5', 'hs_ret20', 'hs_vol20']:
    emo[c + '_ma5'] = emo[c].rolling(5, min_periods=3).mean(); emo[c + '_chg5'] = emo[c] - emo[c].shift(5)
emo = emo.set_index('date')
assert len(alt) == len(G['code']) and (alt.code.values == G['code']).all() and (alt.sig_date.values == G['sig_date']).all()
for c in alt.columns:
    if c in ('code', 'sig_date') or not pd.api.types.is_numeric_dtype(alt[c]): continue
    if c in ('ret60', 'chg20'): continue
    G[c] = alt[c].values.astype(float)
G['ret60'] = G['ext_ret60'] if 'ext_ret60' in G else G['ret60']
# alt merge produced ret60_y? build_alt returned ret60_y for alt and ret60_x base; alt column ret60 was renamed; use base prepared ret60 for current
G['ret60'] = None  # reset below
# load prepared again to get original arrays after alt overwrote? We only skipped ret60/chg20 so fine; but G['ret60'] didn't exist? prepared has 'ret60'? prepared keys: ret60 yes? fullchain_grid prepared has ret60. We didn't overwrite because skipped. restore variable below.
# (do not use / delete G['ret60'] hack)
import pickle
with open(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl'), 'rb') as f: _p = pickle.load(f)
G['ret60'] = _p['ret60']; G['pos_in_60d'] = _p['pos_in_60d']; G['vol_ratio'] = _p['vol_ratio']; G['atr_pct'] = _p['atr_pct']; G['amt_pct'] = _p['amt_pct']; G['rank_all'] = _p['rank_all']; G['verdict_buy'] = _p['verdict_buy']; G['sig_date'] = _p['sig_date']; G['buy_date'] = _p['buy_date']; G['code'] = _p['code']; G['bi'] = _p['bi']; G['exit'] = _p['exit']; G['r2'] = _p['r2']; G['p0'] = _p['p0']; G['p1'] = _p['p1']; G['p2'] = _p['p2']; G['dates'] = _p['dates']; G['score'] = _p['score']; G['si'] = _p['si']; G['ei'] = _p['ei']
# aliases alt columns: alt prefixed? alt has ret5/chg5/rvol60/atr60/to_T etc clean
DATES = np.asarray(G['dates']); SIG = G['sig_date']; BI = G['bi']; EX = G['exit']; AMT = G['amt_pct']; RANK = G['rank_all']; VB = G['verdict_buy']
BASE = {'D': dict(top_n=15, amt_min=50, vr=(1.8, 3.0), pos=.9, ret=26, atr=5.5),
        'H': dict(top_n=20, amt_min=52, vr=(1.5, 5.0), pos=.9, ret=26, atr=None),
        'B': dict(top_n=10, amt_min=50, vr=(1.8, 5.0), pos=.9, ret=24, atr=5.0)}

def dlo(d): return int(next(i for i, x in enumerate(DATES) if x >= d))
def dhi(d): return int(max(i for i, x in enumerate(DATES) if x <= d))

def thresholds(overlays, lo, hi):
    thr = []
    tm = (SIG >= DATES[lo]) & (SIG <= DATES[hi])
    for o in overlays:
        if o['op'] in ('replace_atr', 'replace_ret', 'add_feature'):
            v = G[o['feature']]; x = v[tm & np.isfinite(v)]; thr.append(float(np.quantile(x, o['q'])))
        elif o['op'] == 'add_market':
            dts = [d for d in emo.index if DATES[lo] <= d <= DATES[hi]]; a = np.array([emo.at[d, o['feature']] if d in emo.index else np.nan for d in dts], float); a = a[np.isfinite(a)]; thr.append(float(np.quantile(a, o['q'])))
        elif o['op'] == 'add_turnover':
            v = G['to_T']; x = v[tm & np.isfinite(v)]; thr.append((float(np.quantile(x, o['qlo'])), float(np.quantile(x, o['qhi']))))
        else: thr.append(None)
    return thr

def mask_for(bk, overlays, thr):
    cfg = BASE[bk]; m = VB & np.isfinite(AMT)
    v = G['vol_ratio']; m &= (v >= cfg['vr'][0]) & (v <= cfg['vr'][1]); m &= G['pos_in_60d'] <= cfg['pos']
    reps = {o['op'] for o in overlays}
    if 'replace_ret' not in reps:
        r = G['ret60']; m &= np.isfinite(r) & (r <= cfg['ret'])
    if 'replace_atr' not in reps and cfg['atr'] is not None:
        m &= G['atr_pct'] <= cfg['atr']
    for o, t in zip(overlays, thr):
        if o['op'] in ('replace_atr', 'replace_ret', 'add_feature'):
            vv = G[o['feature']]; m &= np.isfinite(vv) & (vv <= t)
        elif o['op'] == 'add_market':
            vals = np.array([emo.at[d, o['feature']] if d in emo.index else np.nan for d in SIG], float); ok = np.isfinite(vals)
            m &= ok & ((vals >= t) if o['dir'] == 'ge' else (vals <= t))
        elif o['op'] == 'add_turnover':
            vv = G['to_T']; m &= np.isfinite(vv) & (vv >= t[0]) & (vv <= t[1])
    return m

def ev(bk, overlays, thr, lo, hi):
    cfg = BASE[bk]; m = mask_for(bk, overlays, thr); idx = np.flatnonzero(m & (RANK <= cfg['top_n']))
    if len(idx) == 0: return None
    d = BI[idx]; first = idx[np.r_[True, d[1:] != d[:-1]]]; sel = first[AMT[first] >= cfg['amt_min']]
    sel = sel[(BI[sel] >= lo) & (EX[sel] <= hi)]
    if len(sel) < 5: return None
    old = G['si'], G['ei']; G['si'] = lo; G['ei'] = hi
    try: return fg._eval_sel(sel)
    finally: G['si'], G['ei'] = old

COMBOS = [
 ('D_atr60', 'D', [dict(op='replace_atr', feature='atr60', q=.92)]),
 ('D_atr60_toT', 'D', [dict(op='replace_atr', feature='atr60', q=.92), dict(op='add_turnover', qlo=.10, qhi=.95)]),
 ('D_atr60_zbr', 'D', [dict(op='replace_atr', feature='atr60', q=.92), dict(op='add_market', feature='zbr_chg5', dir='ge', q=.20)]),
 ('D_atr60_hs1', 'D', [dict(op='replace_atr', feature='atr60', q=.92), dict(op='add_market', feature='hs_ret1', dir='le', q=.95)]),
 ('D_atr60_maxboard', 'D', [dict(op='replace_atr', feature='atr60', q=.92), dict(op='add_market', feature='maxboard', dir='le', q=.70)]),
 ('D_rvol60_toT', 'D', [dict(op='replace_atr', feature='rvol60', q=.85), dict(op='add_turnover', qlo=.10, qhi=.95)]),
 ('D_rvol60_zbr', 'D', [dict(op='replace_atr', feature='rvol60', q=.85), dict(op='add_market', feature='zbr_chg5', dir='ge', q=.20)]),
 ('D_toT_zbr', 'D', [dict(op='add_turnover', qlo=.10, qhi=.95), dict(op='add_market', feature='zbr_chg5', dir='ge', q=.20)]),
 ('H_rvol60', 'H', [dict(op='replace_atr', feature='rvol60', q=.85)]),
 ('H_rvol60_jinji', 'H', [dict(op='replace_atr', feature='rvol60', q=.85), dict(op='add_market', feature='jinji_ma5', dir='le', q=.90)]),
 ('H_rvol60_hs1', 'H', [dict(op='replace_atr', feature='rvol60', q=.85), dict(op='add_market', feature='hs_ret1', dir='le', q=.95)]),
 ('H_rvol60_zbr', 'H', [dict(op='replace_atr', feature='rvol60', q=.85), dict(op='add_market', feature='zbr_chg5', dir='ge', q=.20)]),
 ('H_rvol60_toT', 'H', [dict(op='replace_atr', feature='rvol60', q=.85), dict(op='add_turnover', qlo=.30, qhi=.98)]),
 ('H_atr60_hs1', 'H', [dict(op='replace_atr', feature='atr60', q=.75), dict(op='add_market', feature='hs_ret1', dir='le', q=.95)]),
 ('B_rvol60_hs1', 'B', [dict(op='replace_atr', feature='rvol60', q=.75), dict(op='add_market', feature='hs_ret1', dir='le', q=.95)]),
 ('B_rvol60_toT', 'B', [dict(op='replace_atr', feature='rvol60', q=.75), dict(op='add_turnover', qlo=.10, qhi=.98)]),
 ('B_hs1_toT', 'B', [dict(op='add_market', feature='hs_ret1', dir='le', q=.95), dict(op='add_turnover', qlo=.10, qhi=.98)]),
]
FOLDS = [('2021-01-04', '2022-12-31', '2023-01-01', '2023-12-31'), ('2021-01-04', '2023-12-31', '2024-01-01', '2024-12-31'),
         ('2021-01-04', '2024-12-31', '2025-01-01', '2025-12-31'), ('2021-01-04', '2025-12-31', '2026-01-01', '2026-12-18')]
rows = []
for fi, (trs, tre, tes, tee) in enumerate(FOLDS):
    ltr, htr = dlo(trs), dhi(tre); lte, hte = dlo(tes), dhi(tee)
    for bk in BASE:
        a = ev(bk, [], [], ltr, htr); b = ev(bk, [], [], lte, hte)
        rows.append(dict(fold=fi+1, name='BASE_'+bk, base=bk, n_tr=a[0] if a else 0, cagr_tr=a[7] if a else None, sharpe_tr=a[9] if a else None, mdd_tr=a[8] if a else None, n_te=b[0] if b else 0, cagr_te=b[7] if b else None, mdd_te=b[8] if b else None, sharpe_te=b[9] if b else None, calmar_te=b[10] if b else None))
    for nm, bk, ovs in COMBOS:
        th = thresholds(ovs, ltr, htr); a = ev(bk, ovs, th, ltr, htr); b = ev(bk, ovs, th, lte, hte)
        rows.append(dict(fold=fi+1, name=nm, base=bk, n_tr=a[0] if a else 0, cagr_tr=a[7] if a else None, sharpe_tr=a[9] if a else None, mdd_tr=a[8] if a else None, n_te=b[0] if b else 0, cagr_te=b[7] if b else None, mdd_te=b[8] if b else None, sharpe_te=b[9] if b else None, calmar_te=b[10] if b else None))
# also full-sample 2021-2026 with thresholds fit on 2021-25 (dev) and holdout 2026
r = pd.DataFrame(rows); r.to_csv(os.path.join(DATA, 'wf_combo_validation.csv'), index=False, encoding='utf-8-sig')
for bk in ['D','H','B']:
    b = r[r.name=='BASE_'+bk].set_index('fold'); print('\nBASE',bk,'fold CAGR',[round(b.loc[i,'cagr_te'],1) for i in [1,2,3,4]],'mean %.2f'%b.cagr_te.mean(),'Sharpe mean %.2f'%b.sharpe_te.mean())
    for nm, _, _ in [x for x in COMBOS if x[1]==bk]:
        x=r[r.name==nm].set_index('fold');
        if x.cagr_te.isna().any(): continue
        print('%-22s CAGR %s mean %.2f | Sharpe %s mean %.2f | MDD %s'%(nm,'/'.join('%.1f'%x.loc[i,'cagr_te'] for i in [1,2,3,4]),x.cagr_te.mean(),'/'.join('%.2f'%x.loc[i,'sharpe_te'] for i in [1,2,3,4]),x.sharpe_te.mean(),'/'.join('%.1f'%x.loc[i,'mdd_te'] for i in [1,2,3,4])))
