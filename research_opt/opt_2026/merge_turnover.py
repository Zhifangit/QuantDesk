# -*- coding: utf-8 -*-
"""把抓到的 Sina 历史日线（含换手率、流通股本）并入 alt_features_base：
  to_T（%）、to_ma5/to_ma10/to_ma20（此前 5/10/20 日均换手，不含当日）、
  to_ratio5/10/20 = 当日换手 / 前均换手、to_z20、float_mv_hist（亿元，按历史流通股本）。
输出 alt_features_base_v2.pkl。
"""
import os, glob, time
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, 'research_opt', 'opt_2026', 'data'); RAW = os.path.join(DATA, 'turnover_raw')
base = pd.read_pickle(os.path.join(DATA, 'alt_features_base.pkl'))
need = {c: set(g.sig_date.values) for c, g in base.groupby('code')}
t0 = time.time(); chunks = []
files = sorted(glob.glob(os.path.join(RAW, '*.csv.gz')))
print('[merge] files', len(files), flush=True)
for i, p in enumerate(files):
    code = os.path.basename(p).split('.')[0]
    if code not in need: continue
    d = pd.read_csv(p)
    if 'date' not in d.columns or len(d) == 0: continue
    d['date'] = d['date'].astype(str).str[:10]
    for c in ['turnover', 'outstanding_share', 'close']:
        if c in d.columns: d[c] = pd.to_numeric(d[c], errors='coerce')
    d = d.sort_values('date').reset_index(drop=True)
    to = d['turnover'] * 100.0
    out = pd.DataFrame({'date': d['date'], 'to_T': to})
    for w in (5, 10, 20):
        prev = to.shift(1).rolling(w).mean()
        out[f'to_ma{w}'] = prev; out[f'to_ratio{w}'] = to / prev
    out['to_z20'] = (to - to.rolling(20).mean()) / to.rolling(20).std()
    if 'outstanding_share' in d.columns:
        out['float_mv_hist'] = d['close'] * d['outstanding_share'] / 1e8
    out = out[out.date.isin(need[code])]
    out['code'] = code
    chunks.append(out)
    if (i + 1) % 200 == 0: print('[merge] %d files rows=%d elapsed=%.1fs' % (i + 1, sum(len(x) for x in chunks), time.time() - t0), flush=True)
to = pd.concat(chunks, ignore_index=True)
print('[merge] rows', len(to), 'unique codes', to.code.nunique(), flush=True)
base2 = base.merge(to, left_on=['code', 'sig_date'], right_on=['code', 'date'], how='left').drop(columns=['date'])
print('[merge] after', len(base2), 'missing to_T', int(base2.to_T.isna().sum()), 'missing float_mv_hist', int(base2.float_mv_hist.isna().sum()), flush=True)
print(base2[['to_T','to_ma5','to_ratio5','to_z20','float_mv_hist']].describe().to_string(), flush=True)
base2.to_pickle(os.path.join(DATA, 'alt_features_base_v2.pkl'))
print('[merge] saved elapsed %.1fs' % (time.time() - t0), flush=True)
