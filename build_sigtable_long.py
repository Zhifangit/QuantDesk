# -*- coding: utf-8 -*-
"""构建 2015-01 ~ 2026-12 长信号表（均值回归族所需的最小列）。"""
import sqlite3
import time
import numpy as np
import pandas as pd
import backtest_live as bl

OUT = 'sigtable_long.pkl'


def feat_min(df):
    d = df.copy()
    for col in ('open', 'high', 'low', 'close', 'volume'):
        d[col] = pd.to_numeric(d[col], errors='coerce')
    d = d.dropna(subset=['open', 'high', 'low', 'close']).reset_index(drop=True)
    if len(d) < 60:
        return None
    c = d['close']
    for n in (5, 10, 20, 60):
        d[f'ma{n}'] = c.rolling(n).mean()
    diff = c.diff()
    up = diff.clip(lower=0).ewm(alpha=1 / 6, adjust=False).mean()
    dn = (-diff.clip(upper=0)).ewm(alpha=1 / 6, adjust=False).mean()
    d['rsi6'] = 100 - 100 / (1 + up / dn.replace(0, 1e-9))
    bm = c.rolling(20).mean()
    sd = c.rolling(20).std()
    d['boll_dn'] = bm - 2 * sd
    d['vol_ma5_prev'] = d['volume'].shift(1).rolling(5).mean()
    d['vol_ratio'] = (d['volume'] / d['vol_ma5_prev']).replace([np.inf, -np.inf], np.nan).fillna(1.0)
    d['hi60'] = d['high'].rolling(60).max()
    d['lo60'] = d['low'].rolling(60).min()
    pc = c.shift(1)
    tr = pd.concat([(d['high'] - d['low']), (d['high'] - pc).abs(), (d['low'] - pc).abs()], axis=1).max(axis=1)
    d['atr20'] = tr.rolling(20).mean()
    d['pct_chg'] = (c / pc - 1) * 100
    d['chg20'] = (c / c.shift(20) - 1) * 100
    d['pos_in_60d'] = ((c - d['lo60']) / (d['hi60'] - d['lo60']).replace(0, 1e-9)).clip(0, 1)
    return d


def main():
    t0 = time.time()
    db = sqlite3.connect('data/quant.db')
    db.row_factory = sqlite3.Row
    temp = bl.market_temp_history(db)
    hs = pd.Series({r['date']: float(r['hs300']) for r in
                    db.execute("select date,hs300 from emo_daily where hs300 is not null")})
    hs.index = pd.to_datetime(hs.index)
    hs = hs.sort_index()
    mkt = ((hs / hs.shift(20) - 1) * 100).round(2)
    mkt_map = {d.strftime('%Y-%m-%d'): v for d, v in mkt.items()}

    codes = [r[0] for r in db.execute(
        "select distinct code from kline where code like '60%' or code like '00%'")]
    frames = []
    for i, code in enumerate(codes):
        kl = db.execute(
            "select date,open,high,low,close,volume from kline where code=? and date>='2013-06-01' order by date",
            (code,)).fetchall()
        if len(kl) < 260:
            continue
        ff = feat_min(pd.DataFrame([dict(r) for r in kl]))
        if ff is None:
            continue
        ff['date'] = ff['date'].astype(str).str[:10]
        ff = ff[(ff['date'] >= '2015-01-01')]
        if ff.empty:
            continue
        close = ff['close'].to_numpy(float)
        pct = ff['pct_chg'].to_numpy(float)
        mask = (close >= 2.0) & (close <= 200.0) & (np.abs(pct) < 9.75)
        ff = ff[mask]
        if ff.empty:
            continue
        ff = ff.dropna(subset=['rsi6', 'boll_dn', 'chg20', 'ma60', 'atr20', 'pos_in_60d'])
        if ff.empty:
            continue
        close = ff['close'].to_numpy(float)
        atr20 = ff['atr20'].to_numpy(float)
        atr = np.round(np.maximum(atr20, close * 0.015), 3)
        risk = np.minimum(np.maximum(1.6 * atr, close * 0.03), close * 0.08)
        sl = np.round(close - risk, 3)
        rev_tp = np.round(np.minimum(close + 2.4 * atr, close * 1.15), 3)
        out = pd.DataFrame({
            'date': ff['date'].to_numpy(),
            'code': code,
            'close': np.round(close, 3),
            'pos60': np.round(ff['pos_in_60d'].to_numpy(float), 3),
            'rsi6': ff['rsi6'].to_numpy(float),
            'boll_dn': ff['boll_dn'].to_numpy(float),
            'chg20': ff['chg20'].to_numpy(float),
            'ma60': ff['ma60'].to_numpy(float),
            'vol_ratio': ff['vol_ratio'].to_numpy(float),
            'pct_chg': ff['pct_chg'].to_numpy(float),
            'atr': atr, 'sl': sl, 'rev_tp': rev_tp,
        })
        out['temp'] = out['date'].map(temp).astype(float).fillna(50.0).round(1)
        out['mkt'] = out['date'].map(mkt_map).astype(float).round(2)
        frames.append(out)
        if i % 100 == 0:
            print(f"  [{i}/{len(codes)}] {code} rows={sum(len(x) for x in frames)} t={time.time()-t0:.0f}s")

    t = pd.concat(frames, ignore_index=True)
    t = t.sort_values(['date', 'code']).reset_index(drop=True)
    t.to_pickle(OUT)
    print(f"[done] {OUT} rows={len(t)} dates={t['date'].nunique()} "
          f"({t['date'].min()} ~ {t['date'].max()}) {time.time()-t0:.0f}s")


if __name__ == '__main__':
    main()
