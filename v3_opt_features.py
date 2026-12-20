# -*- coding: utf-8 -*-
"""为 v3 竞价确认成交（2307 笔）计算信号日可得的特征（K线 + 大盘），用于寻找 v3 的入场过滤改造。"""
import sqlite3, numpy as np, pandas as pd

DB = '/workspace/QuantDeskV3/data/quant.db'
db = sqlite3.connect(DB)
t = pd.read_csv('/workspace/QuantDeskV3/v3_t1_t10_trades.csv', dtype={'code': str})
t['code'] = t['code'].str.zfill(6)
t['sig_date'] = t['sig_date'].astype(str).str[:10]

codes = sorted(t.code.unique())
q = ','.join('?' * len(codes))
raw = pd.read_sql_query(
    f"select code,date,open,high,low,close,volume,amount from kline where code in ({q}) and date>='2018-01-01' order by code,date",
    db, params=codes)
raw['date'] = raw['date'].astype(str).str[:10]
for c in ('open', 'high', 'low', 'close', 'volume', 'amount'):
    raw[c] = pd.to_numeric(raw[c], errors='coerce')

feat_rows = []
for code, g in raw.groupby('code', sort=False):
    g = g.dropna(subset=['open', 'high', 'low', 'close']).reset_index(drop=True)
    c, o, h, l, v = g.close, g.open, g.high, g.low, g.volume
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr20 = tr.rolling(20).mean()
    ma5, ma10, ma20, ma60 = [c.rolling(n).mean() for n in (5, 10, 20, 60)]
    diff = c.diff()
    up = diff.clip(lower=0).ewm(alpha=1 / 6, adjust=False).mean()
    dn = (-diff.clip(upper=0)).ewm(alpha=1 / 6, adjust=False).mean()
    rsi6 = 100 - 100 / (1 + up / dn.replace(0, 1e-9))
    up12 = diff.clip(lower=0).ewm(alpha=1 / 12, adjust=False).mean()
    dn12 = (-diff.clip(upper=0)).ewm(alpha=1 / 12, adjust=False).mean()
    rsi12 = 100 - 100 / (1 + up12 / dn12.replace(0, 1e-9))
    hi60 = h.rolling(60).max(); lo60 = l.rolling(60).min()
    pos60 = ((c - lo60) / (hi60 - lo60).replace(0, 1e-9)).clip(0, 1)
    hi20 = h.rolling(20).max()
    vr = (v / v.shift(1).rolling(5).mean()).replace([np.inf, -np.inf], np.nan)
    f = pd.DataFrame({
        'date': g.date, 'atr_pct': atr20 / c * 100,
        'rsi6': rsi6, 'rsi12': rsi12,
        'ma_bull': (ma5 > ma10) & (ma10 > ma20) & (ma20 > ma60),
        'ma20_gt_ma60': ma20 > ma60,
        'ma20_slope5': (ma20 / ma20.shift(5) - 1) * 100,
        'dist_ma20': (c / ma20 - 1) * 100,
        'ret5': (c / c.shift(5) - 1) * 100,
        'ret20': (c / c.shift(20) - 1) * 100,
        'vr': vr, 'pos60': pos60, 'dist_hi20': (c / hi20 - 1) * 100,
        'amount': g.amount,
        'big_day_20': (c / c.shift(1) - 1 > 0.05).rolling(20).max().astype('boolean').fillna(False),
    })
    feat_rows.append(f.assign(code=code))

feat = pd.concat(feat_rows, ignore_index=True)
# 去掉与特征同名的旧列
t = t.drop(columns=['atr_pct', 'vr'], errors='ignore')
# 只保留需要的 sig_date
t = t.merge(feat, left_on=['code', 'sig_date'], right_on=['code', 'date'], how='left')
print('feature join missing:', t.atr_pct.isna().sum())

# 大盘特征（emo_daily + HS300 由 hs300 序列算）
emo = pd.read_sql_query("select date,red,green,zt,dt,zbr,lb,maxboard,amt,hs300 from emo_daily order by date", db)
emo['date'] = emo['date'].astype(str).str[:10]
for col in ('zbr', 'amt', 'hs300', 'maxboard'):
    emo[col] = pd.to_numeric(emo[col], errors='coerce')
emo['hs_ma20'] = emo.hs300.rolling(20).mean()
emo['hs_ret20'] = (emo.hs300 / emo.hs300.shift(20) - 1) * 100
emo['hs_up_ma20'] = emo.hs300 > emo.hs_ma20
emo['hs_up_ma60'] = emo.hs300 > emo.hs300.rolling(60).mean()
# 炸板率历史分位（越低越好→转成 100-分位）
emo['zbr_pct'] = emo.zbr.rolling(260, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
# 近5日大盘涨跌
emo['hs_ret5'] = (emo.hs300 / emo.hs300.shift(5) - 1) * 100
emo['hs_dret'] = (emo.hs300 / emo.hs300.shift(1) - 1) * 100
mcols = ['date', 'hs300', 'zbr', 'amt', 'hs_ma20', 'hs_ret20', 'hs_up_ma20', 'hs_up_ma60', 'zbr_pct', 'hs_ret5', 'hs_dret']
t = t.merge(emo[mcols], left_on='sig_date', right_on='date', how='left', suffixes=('', '_m'))
# 成交额分位（量能）
emo['amt_pct'] = emo.amt.rolling(250, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
t = t.merge(emo[['date', 'amt_pct']], left_on='sig_date', right_on='date', how='left', suffixes=('', '_m2'))

t.to_csv('/workspace/QuantDeskV3/v3_trades_features.csv', index=False)
print('saved', t.shape)
print(t[['sig_date', 'code', 'level', 'verdict', 'atr_pct', 'rsi6', 'ret20', 'pos60', 'vr', 'hs_up_ma20', 'zbr_pct']].head(3).to_string())
