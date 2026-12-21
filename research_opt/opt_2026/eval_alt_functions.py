# -*- coding: utf-8 -*-
"""Phase2 探索：用替代定义（窗口/成交额比/波动率/位置等）替换当前在用函数，
先在 2021–2026 全样本做 in-sample 筛选（之后再做滚动验证）。
输出 research_opt/opt_2026/data/alt_function_screen_2021_2026.csv
"""
import os, sys, time
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl'))
G = fg._G
alt = pd.read_pickle(os.path.join(DATA, 'alt_features_base.pkl'))
assert len(alt) == len(G['code']) and (alt.code.values == G['code']).all() and (alt.sig_date.values == G['sig_date']).all()
CFG = {
 'D': dict(top_n=15, amt_min=50, vr=(1.8, 3.0), pos=.9, ret=26, atr=5.5),
 'H': dict(top_n=20, amt_min=52, vr=(1.5, 5.0), pos=.9, ret=26, atr=None),
 'B': dict(top_n=10, amt_min=50, vr=(1.8, 5.0), pos=.9, ret=24, atr=5.0),
}
arr = {c: alt[c].values.astype(float) for c in alt.columns if c not in ('code', 'sig_date') and pd.api.types.is_numeric_dtype(alt[c])}
# baseline arrays from prepared
base_cur = dict(vr=G['vol_ratio'], pos=G['pos_in_60d'], ret=G['ret60'], atr=G['atr_pct'])
for c in ['vol_ratio', 'pos_in_60d', 'ret60', 'atr_pct', 'amt_pct', 'rank_all', 'verdict_buy']:
    pass
cur = dict(vr=G['vol_ratio'], pos=G['pos_in_60d'], ret=G['ret60'], atr=G['atr_pct'])


def make_sel(cfg, replace=None, bounds=None):
    # starts from core filters excluding the replaced one
    mask = G['verdict_buy'] & np.isfinite(G['amt_pct'])
    if replace != 'vr':
        v = cur['vr']; mask &= (v >= cfg['vr'][0]) & (v <= cfg['vr'][1])
    if replace != 'pos':
        mask &= cur['pos'] <= cfg['pos']
    if replace != 'ret':
        r = cur['ret']; mask &= np.isfinite(r) & (r <= cfg['ret'])
    if replace != 'atr':
        if cfg['atr'] is not None:
            mask &= cur['atr'] <= cfg['atr']
    if replace is not None:
        v = arr[replace]; lo, hi = bounds
        ok = np.isfinite(v)
        if lo is not None: ok &= (v >= lo)
        if hi is not None: ok &= (v <= hi)
        mask &= ok
    idx = np.flatnonzero(mask & (G['rank_all'] <= cfg['top_n']))
    if len(idx) == 0: return None
    d = G['bi'][idx]; first = idx[np.r_[True, d[1:] != d[:-1]]]
    return first[G['amt_pct'][first] >= cfg['amt_min']]


def ev(sel):
    if sel is None or len(sel) < 5: return None
    x = fg._eval_sel(sel)
    return x

rows = []
for k, cfg in CFG.items():
    b = ev(make_sel(cfg)); print('BASE', k, b, flush=True)
    rows.append(dict(base=k, family='baseline', feature='current', qlo=None, qhi=None, lo=None, hi=None,
                     n=b[0], win=b[1], mean=b[2], pf=b[3], t=b[4], final=b[6], cagr=b[7], mdd=b[8], sharpe=b[9], calmar=b[10]))
    t0 = time.time()
    # 1) vol/amount/vz windows: quantile pair search
    feats = ['vr3', 'vr5', 'vr10', 'vr20', 'ar5', 'ar10', 'ar20', 'vz5', 'vz10', 'vz20']
    qs = [0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95, 0.98]
    for f in feats:
        v = arr[f]; vv = v[np.isfinite(v)]; n = len(vv)
        qv = {q: float(np.quantile(vv, q)) for q in qs}
        for i, qlo in enumerate(qs):
            for qhi in qs[i + 1:]:
                if qlo > 0.8 or qhi < 0.2: continue
                sel = make_sel(cfg, f, (qv[qlo], qv[qhi])); x = ev(sel)
                if x is None or x[0] < 40: continue
                rows.append(dict(base=k, family='replace_vr', feature=f, qlo=qlo, qhi=qhi, lo=round(qv[qlo], 4), hi=round(qv[qhi], 4),
                                 n=x[0], win=x[1], mean=x[2], pf=x[3], t=x[4], final=x[6], cagr=x[7], mdd=x[8], sharpe=x[9], calmar=x[10]))
        print(' ', k, f, 'elapsed %.1fs rows %d' % (time.time() - t0, len(rows)), flush=True)
    # 2) pos/ret/atr: upper quantile replacement or addition
    for fam, feats2, qs2 in [
        ('replace_pos', ['pos20', 'pos60', 'pos120', 'pos250'], [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.92, 0.95, 0.97, 0.99, 1.0]),
        ('replace_ret', ['ret5', 'ret10', 'ret20', 'ret60_y', 'ret120'], [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.92, 0.95, 0.97, 0.99, 1.0]),
        ('replace_atr', ['atr14', 'atr20', 'atr60', 'rvol20', 'rvol60'], [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.92, 0.95, 0.97, 0.99, 1.0]),
        ('chg_ma_dev', ['chg5', 'chg20_y', 'chg60', 'ma5_dev', 'ma20_dev', 'ma60_dev'], [0.05, 0.10, 0.20, 0.80, 0.90, 0.95]),
    ]:
        for f in feats2:
            v = arr[f]; vv = v[np.isfinite(v)]
            for q in qs2:
                thr = float(np.quantile(vv, q))
                # upper bound (<= thr) for pos/ret/atr; for chg/ma_dev use both directions as bound (<= or >=)
                if fam == 'chg_ma_dev':
                    bounds_list = [(None, thr), (thr, None)]
                else:
                    bounds_list = [(None, thr)]
                for bounds in bounds_list:
                    sel = make_sel(cfg, f, bounds); x = ev(sel)
                    if x is None or x[0] < 40: continue
                    rows.append(dict(base=k, family=fam, feature=f, qlo=None, qhi=q, lo=bounds[0] if bounds[0] is not None else None, hi=bounds[1] if bounds[1] is not None else None,
                                     n=x[0], win=x[1], mean=x[2], pf=x[3], t=x[4], final=x[6], cagr=x[7], mdd=x[8], sharpe=x[9], calmar=x[10]))
    print('END', k, 'elapsed %.1fs rows %d' % (time.time() - t0, len(rows)), flush=True)

r = pd.DataFrame(rows)
r.to_csv(os.path.join(DATA, 'alt_function_screen_2021_2026.csv'), index=False, encoding='utf-8-sig')
for k in CFG:
    b = r[(r.base == k) & (r.family == 'baseline')].iloc[0]
    x = r[(r.base == k) & (r.family != 'baseline')].copy()
    x['dcagr'] = x.cagr - b.cagr; x['dsharpe'] = x.sharpe - b.sharpe; x['dcalmar'] = x.calmar - b.calmar
    print('\n===', k, 'base n=%d cagr=%.2f mdd=%.2f sharpe=%.2f calmar=%.2f ===' % (b.n, b.cagr, b.mdd, b.sharpe, b.calmar))
    cols = ['family', 'feature', 'qlo', 'qhi', 'lo', 'hi', 'n', 'win', 'mean', 'pf', 'cagr', 'mdd', 'sharpe', 'calmar', 'dcagr', 'dsharpe']
    print('top cagr:'); print(x.sort_values('dcagr', ascending=False).head(10)[cols].to_string(index=False))
    print('top calmar:'); print(x.sort_values('dcalmar', ascending=False).head(10)[cols].to_string(index=False))
