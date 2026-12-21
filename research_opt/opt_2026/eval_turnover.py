# -*- coding: utf-8 -*-
"""Phase2/3 探索：历史换手率（Sina 2021–2026）+ 历史流通市值
  - 替换量比：to_ratio5/10/20、to_z20
  - 叠加日换手率过滤：to_T（如 0.5%–20% 或分位区间）
  - 历史 float_mv 门槛（point-in-time 检验）
仅在 2021–2026 做 in-sample 初筛，之后需滚动/2026 留出确认。
"""
import os, sys, time
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl')); G = fg._G
alt = pd.read_pickle(os.path.join(DATA, 'alt_features_base_v2.pkl'))
assert len(alt) == len(G['code']) and (alt.code.values == G['code']).all() and (alt.sig_date.values == G['sig_date']).all()
CFG = {'D': dict(top_n=15, amt_min=50, vr=(1.8, 3.0), pos=.9, ret=26, atr=5.5),
       'H': dict(top_n=20, amt_min=52, vr=(1.5, 5.0), pos=.9, ret=26, atr=None),
       'B': dict(top_n=10, amt_min=50, vr=(1.8, 5.0), pos=.9, ret=24, atr=5.0)}
arr = {c: alt[c].values.astype(float) for c in alt.columns if c not in ('code', 'sig_date') and pd.api.types.is_numeric_dtype(alt[c])}
cur = dict(vr=G['vol_ratio'], pos=G['pos_in_60d'], ret=G['ret60'], atr=G['atr_pct'])

def make_sel(cfg, replace=None, bounds=None, extra=None, extra_bounds=None):
    mask = G['verdict_buy'] & np.isfinite(G['amt_pct'])
    if replace != 'vr':
        v = cur['vr']; mask &= (v >= cfg['vr'][0]) & (v <= cfg['vr'][1])
    mask &= cur['pos'] <= cfg['pos']
    r = cur['ret']; mask &= np.isfinite(r) & (r <= cfg['ret'])
    if cfg['atr'] is not None: mask &= cur['atr'] <= cfg['atr']
    if replace is not None:
        v = arr[replace]; lo, hi = bounds; ok = np.isfinite(v)
        if lo is not None: ok &= v >= lo
        if hi is not None: ok &= v <= hi
        mask &= ok
    if extra is not None:
        v = arr[extra]; lo, hi = extra_bounds; ok = np.isfinite(v)
        if lo is not None: ok &= v >= lo
        if hi is not None: ok &= v <= hi
        mask &= ok
    idx = np.flatnonzero(mask & (G['rank_all'] <= cfg['top_n']))
    if len(idx) == 0: return None
    d = G['bi'][idx]; first = idx[np.r_[True, d[1:] != d[:-1]]]
    return first[G['amt_pct'][first] >= cfg['amt_min']]

def ev(s):
    if s is None or len(s) < 5: return None
    return fg._eval_sel(s)

rows = []
for k, cfg in CFG.items():
    b = ev(make_sel(cfg)); print('BASE', k, b, flush=True)
    rows.append(dict(base=k, family='baseline', feature='current', qlo=None, qhi=None, lo=None, hi=None, n=b[0], win=b[1], mean=b[2], pf=b[3], t=b[4], final=b[6], cagr=b[7], mdd=b[8], sharpe=b[9], calmar=b[10]))
    # A) replace vr with turnover ratio metrics (quantile pairs)
    for f in ['to_ratio5', 'to_ratio10', 'to_ratio20', 'to_z20', 'to_T']:
        v = arr[f]; vv = v[np.isfinite(v)]
        qs = [0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95]
        qv = {q: float(np.quantile(vv, q)) for q in qs}
        for i, qlo in enumerate(qs):
            for qhi in qs[i + 1:]:
                if qlo > 0.8 or qhi < 0.2: continue
                x = ev(make_sel(cfg, f, (qv[qlo], qv[qhi])))
                if x is None or x[0] < 40: continue
                rows.append(dict(base=k, family='replace_vr_turnover', feature=f, qlo=qlo, qhi=qhi, lo=round(qv[qlo], 4), hi=round(qv[qhi], 4), n=x[0], win=x[1], mean=x[2], pf=x[3], t=x[4], final=x[6], cagr=x[7], mdd=x[8], sharpe=x[9], calmar=x[10]))
    # B) add turnover filter to base; include classic 0.5–20 and quantile pairs
    f = 'to_T'; v = arr[f]; vv = v[np.isfinite(v)]; qs = [0.02, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.98]
    qv = {q: float(np.quantile(vv, q)) for q in qs}
    for lo, hi, tag in [(0.5, 20.0, 'old_0.5_20'), (0.5, 100.0, 'old_lo_0.5'), (0.0, 20.0, 'old_hi_20')]:
        x = ev(make_sel(cfg, None, None, f, (lo, hi)))
        if x and x[0] >= 40: rows.append(dict(base=k, family='add_turnover', feature=f, qlo=None, qhi=None, lo=lo, hi=hi, n=x[0], win=x[1], mean=x[2], pf=x[3], t=x[4], final=x[6], cagr=x[7], mdd=x[8], sharpe=x[9], calmar=x[10]))
    for i, qlo in enumerate(qs):
        for qhi in qs[i + 1:]:
            if qlo > 0.8 or qhi < 0.2: continue
            x = ev(make_sel(cfg, None, None, f, (qv[qlo], qv[qhi])))
            if x is None or x[0] < 40: continue
            rows.append(dict(base=k, family='add_turnover', feature=f, qlo=qlo, qhi=qhi, lo=round(qv[qlo], 4), hi=round(qv[qhi], 4), n=x[0], win=x[1], mean=x[2], pf=x[3], t=x[4], final=x[6], cagr=x[7], mdd=x[8], sharpe=x[9], calmar=x[10]))
    # C) add point-in-time historical float_mv threshold
    f = 'float_mv_hist'; v = arr[f]; vv = v[np.isfinite(v)]
    for q in [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]:
        thr = float(np.quantile(vv, q))
        x = ev(make_sel(cfg, None, None, f, (thr, None)))
        if x is not None and x[0] >= 40:
            rows.append(dict(base=k, family='add_hist_fmv', feature=f, qlo=None, qhi=q, lo=round(thr, 2), hi=None, n=x[0], win=x[1], mean=x[2], pf=x[3], t=x[4], final=x[6], cagr=x[7], mdd=x[8], sharpe=x[9], calmar=x[10]))
    print('END', k, 'rows', len(rows), flush=True)

r = pd.DataFrame(rows); r.to_csv(os.path.join(DATA, 'turnover_screen_2021_2026.csv'), index=False, encoding='utf-8-sig')
for k in CFG:
    b = r[(r.base == k) & (r.family == 'baseline')].iloc[0]
    x = r[(r.base == k) & (r.family != 'baseline')].copy(); x['dcagr'] = x.cagr - b.cagr; x['dsharpe'] = x.sharpe - b.sharpe; x['dcalmar'] = x.calmar - b.calmar
    print('\n===', k, 'base n=%d cagr=%.2f mdd=%.2f sharpe=%.2f calmar=%.2f ===' % (b.n, b.cagr, b.mdd, b.sharpe, b.calmar))
    cols = ['family', 'feature', 'qlo', 'qhi', 'lo', 'hi', 'n', 'win', 'mean', 'pf', 'cagr', 'mdd', 'sharpe', 'calmar', 'dcagr', 'dsharpe']
    print('top cagr:'); print(x.sort_values('dcagr', ascending=False).head(12)[cols].to_string(index=False))
    print('top calmar:'); print(x.sort_values('dcalmar', ascending=False).head(10)[cols].to_string(index=False))
    for fam in ['add_turnover', 'add_hist_fmv']:
        z = x[x.family == fam]
        if len(z): print(fam, 'best:', z.sort_values('dcagr', ascending=False).head(3)[cols].to_dict('records'))
