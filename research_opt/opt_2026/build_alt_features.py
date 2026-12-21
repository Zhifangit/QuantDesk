# -*- coding: utf-8 -*-
"""Phase2：为 2021–2026 当前 base 候选（95,397 行）构建“替换函数”所需的替代特征：
vol_ratio_{3,5,10,20}、amount_ratio_{5,10,20}、ret_{5,10,20,60,120}、pos_{20,60,120,250}、
atr_pct_{14,20,60}、rvol_{20,60}、volume_z20、turnover_{T,ma5,ratio}（换手数据稍后 merge）。
只读 DB；产出 research_opt/opt_2026/data/alt_features.pkl。
"""
import os, sys, sqlite3, time
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026', 'data'); DB = os.path.join(ROOT, 'data', 'quant.db')
panel = pd.read_pickle(os.path.join(ROOT, 'research_opt', 'validate_2021', 'panel.pkl'))
base = panel[panel.level.isin(['满仓猛干', '轻仓尝试'])].copy()
base['_lv'] = np.where(base.level == '满仓猛干', 0, 1)
base = base.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True]).reset_index(drop=True)
print('[alt] base', len(base), flush=True)
# verify against prepared ordering
import pickle
with open(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl'), 'rb') as f: prep = pickle.load(f)
assert len(prep['code']) == len(base) and (prep['sig_date'] == base.sig_date.values).all(), 'order mismatch'
need = {c: set(g.sig_date.values) for c, g in base.groupby('code')}
con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
codes = sorted(need); t0 = time.time(); chunks = []
for ci, code in enumerate(codes):
    rows = con.execute('select date,open,high,low,close,volume,amount from kline where code=? and date>=? and date<=? order by date', (code, '2019-01-01', '2026-12-18')).fetchall()
    if not rows: continue
    df = pd.DataFrame(rows, columns=['date', 'open', 'high', 'low', 'close', 'volume', 'amount'])
    df['date'] = df['date'].astype(str).str[:10]
    for c in ['open', 'high', 'low', 'close', 'volume', 'amount']: df[c] = pd.to_numeric(df[c], errors='coerce')
    df = df.dropna(subset=['open', 'high', 'low', 'close']).reset_index(drop=True)
    c = df['close']; v = df['volume']; a = df['amount']; h = df['high']; l = df['low']
    feats = {}
    for w in (3, 5, 10, 20):
        feats[f'vr{w}'] = v / v.shift(1).rolling(w).mean()
    for w in (5, 10, 20):
        feats[f'ar{w}'] = a / a.shift(1).rolling(w).mean()
        feats[f'vz{w}'] = (v - v.rolling(w).mean()) / v.rolling(w).std()
    for w in (5, 10, 20, 60, 120):
        feats[f'ret{w}'] = (c / c.shift(w) - 1) * 100
    for w in (20, 60, 120, 250):
        hi = h.rolling(w).max(); lo = l.rolling(w).min()
        feats[f'pos{w}'] = ((c - lo) / (hi - lo).replace(0, np.nan)).clip(0, 1)
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    for w in (14, 20, 60):
        feats[f'atr{w}'] = tr.rolling(w).mean() / c * 100
    dr = c.pct_change()
    for w in (20, 60):
        feats[f'rvol{w}'] = dr.rolling(w).std() * np.sqrt(252) * 100
    for w in (5, 20, 60):
        feats[f'chg{w}'] = (c / c.shift(w) - 1) * 100
        feats[f'ma{w}_dev'] = (c / c.rolling(w).mean() - 1) * 100
    fd = pd.DataFrame(feats); fd['date'] = df['date']
    fd = fd[fd.date.isin(need[code])]
    fd['code'] = code
    chunks.append(fd)
    if (ci + 1) % 200 == 0: print('[alt] %d/%d rows=%d elapsed=%.1fs' % (ci + 1, len(codes), sum(len(x) for x in chunks), time.time() - t0), flush=True)
con.close()
alt = pd.concat(chunks, ignore_index=True)
print('[alt] merged rows', len(alt), 'cols', len(alt.columns), flush=True)
base2 = base.merge(alt, left_on=['code', 'sig_date'], right_on=['code', 'date'], how='left')
print('[alt] after merge', len(base2), 'missing vr5', base2.vr5.isna().sum(), 'missing pos60', base2.pos60.isna().sum(), 'missing ret120', base2.ret120.isna().sum(), flush=True)
base2.drop(columns=['date'], inplace=True)
base2.to_pickle(os.path.join(OUT, 'alt_features_base.pkl'))
print('[alt] saved; elapsed %.1fs' % (time.time() - t0), flush=True)
