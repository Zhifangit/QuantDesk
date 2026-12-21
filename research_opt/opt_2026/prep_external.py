# -*- coding: utf-8 -*-
"""Phase1：把本地 emo_daily（市场宽度/情绪/指数/基差）整理为 2021–2026 日度外部特征。
只读 quant.db；产出 research_opt/opt_2026/data/emo_features_2021_2026.csv。
"""
import os, sys, sqlite3
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026', 'data'); DB = os.path.join(ROOT, 'data', 'quant.db')
con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
e = pd.read_sql_query("select * from emo_daily where date>='2020-12-01' and date<='2026-12-18' order by date", con); con.close()
for c in e.columns:
    if c != 'date': e[c] = pd.to_numeric(e[c], errors='coerce')
e['breadth'] = e['red'] / (e['red'] + e['green']).replace(0, np.nan)
e['zt_dt'] = e['zt'] - e['dt']; e['zt_ratio'] = e['zt'] / (e['zt'] + e['dt']).replace(0, np.nan)
e['amt_pct250'] = e['amt'].rolling(250, min_periods=60).apply(lambda x: 100.0 * (x <= x.iloc[-1]).mean(), raw=False)
hs = e['hs300']
e['hs_ret1'] = hs.pct_change() * 100
e['hs_ret5'] = hs.pct_change(5) * 100
e['hs_ret20'] = hs.pct_change(20) * 100
e['hs_ma20'] = hs.rolling(20).mean(); e['hs_ma60'] = hs.rolling(60).mean()
e['hs_above20'] = (hs > e['hs_ma20']).astype(int); e['hs_above60'] = (hs > e['hs_ma60']).astype(int)
e['hs_vol20'] = hs.pct_change().rolling(20).std() * np.sqrt(252) * 100
# 基差/贴水：if_basis/im_basis 数据可能只覆盖后段（先记录覆盖率）
e['if_im_basis'] = e['if_basis'] - e['im_basis']
e.to_csv(os.path.join(OUT, 'emo_features_2021_2026.csv'), index=False, encoding='utf-8-sig')
print('[emo] rows', len(e), 'date', e.date.min(), e.date.max())
for c in ['if_basis', 'im_basis', 'maxboard', 'jinji', 'med', 'amt_pct250', 'breadth', 'zt_dt', 'zbr', 'hs_above20', 'hs_vol20']:
    x = pd.to_numeric(e[c], errors='coerce'); print(c, 'nonnull', int(x.notna().sum()), 'first', e.loc[x.notna(), 'date'].min() if x.notna().any() else None, 'last', e.loc[x.notna(), 'date'].max() if x.notna().any() else None)
print(e[e.date >= '2021-01-04'].tail(3).to_string(index=False))
