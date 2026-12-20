# -*- coding: utf-8 -*-
"""构建原打法(四维评分+主升档位)的 2015-2026 长信号表（含 score/band_hi/rr/sl/tp1/big_day 等）。"""
import sqlite3
import time
import numpy as np
import pandas as pd

from backtest import compute_features_frame
import backtest_live as bl

OUT = 'sigtable_strat_long.pkl'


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
        ff = compute_features_frame(pd.DataFrame([dict(r) for r in kl]))
        if ff is None:
            continue
        ff = ff[ff.index >= '2015-01-01']
        if ff.empty:
            continue
        close = ff['close'].to_numpy(float)
        pct = ff['pct_chg'].to_numpy(float)
        keep = (close >= 2.0) & (close <= 200.0) & (np.abs(pct) < 9.75)
        ff = ff[keep]
        if ff.empty:
            continue

        close = ff['close'].to_numpy(float)
        pct = ff['pct_chg'].to_numpy(float)
        vr = ff['vol_ratio'].to_numpy(float)
        mb = ff['ma_bull'].to_numpy(bool)
        he = ff['hist_expand'].to_numpy(bool)
        mh = ff['macd_hist'].to_numpy(float)
        rsi6 = ff['rsi6'].to_numpy(float)
        pos60 = ff['pos_in_60d'].to_numpy(float)
        chg20 = ff['chg20'].to_numpy(float)
        hit = ((vr >= 1.2) & (pct > 0)).astype(int) + mb.astype(int) + (he & (mh > 0)).astype(int)
        over_n = (rsi6 >= 80).astype(int) + (pos60 >= 0.95).astype(int) + (chg20 >= 25).astype(int)
        band_hi = np.where(over_n >= 2, 39,
                  np.where((hit >= 3) & (pos60 < 0.70) & (rsi6 < 80), 100,
                  np.where(hit >= 2, 84, 69)))
        over = (over_n >= 1).astype(int)

        atr20 = ff['atr20'].to_numpy(float)
        N = np.maximum(atr20, close * 0.015)
        risk = np.minimum(np.maximum(1.6 * N, close * 0.03), close * 0.08)
        sl = close - risk
        hi20 = ff['hi20'].to_numpy(float)
        ma10 = ff['ma10'].to_numpy(float)
        tp1 = np.maximum(np.maximum(close + 2.4 * N, close * 1.06), hi20 * 1.01)
        tp1 = np.minimum(np.minimum(tp1, close + 6.0 * N), close * 1.30)
        buy_hi = close * 1.005
        buy_lo = np.maximum.reduce([ma10, close - 1.2 * N, close * 0.96, sl * 1.005])
        buy_lo = np.minimum(buy_lo, close * 0.995)
        buy_lo = np.where(buy_lo - sl < N, sl + N, buy_lo)
        buy_lo = np.where(buy_lo >= buy_hi, close * 0.985, buy_lo)
        rr_now = (tp1 - close) / np.maximum(close - sl, 0.01)
        rr_zone = np.minimum((tp1 - buy_lo) / np.maximum(buy_lo - sl, 0.01), 20.0)

        out = pd.DataFrame({
            'date': ff.index.astype(str).to_numpy(),
            'code': code,
            'close': np.round(close, 3),
            'score': ff['score'].to_numpy(float),
            'trend': ff['score_trend'].to_numpy(float),
            'mom': ff['score_mom'].to_numpy(float),
            'vol': ff['score_vol'].to_numpy(float),
            'pos': ff['score_pos'].to_numpy(float),
            'band_hi': band_hi, 'over': over,
            'rr_now': np.round(rr_now, 2), 'rr_zone': np.round(rr_zone, 2),
            'sl': np.round(sl, 3), 'tp1': np.round(tp1, 3),
            'atr': np.round(N, 3), 'buy_lo': np.round(buy_lo, 3),
            'big_day': ff['big_day_20'].to_numpy(int),
            'pos60': np.round(pos60, 3), 'rsi6': rsi6, 'chg20': chg20,
            'vol_ratio': vr, 'pct_chg': pct, 'ma_bull': mb.astype(int),
        })
        out['temp'] = out['date'].map(temp).astype(float).fillna(50.0).round(1)
        out['mkt'] = out['date'].map(mkt_map).astype(float).round(2)
        # 只保留可能触发档位的候选，省内存（原打法要求 big_day + temp>=30 + band_hi>=40 + score>=60）
        pre = (out['big_day'] == 1) & (out['temp'] >= 30) & (out['band_hi'] >= 40) & (out['score'] >= 55)
        out = out[pre]
        if not out.empty:
            frames.append(out)
        if i % 100 == 0:
            print(f"  [{i}/{len(codes)}] {code} rows={sum(len(x) for x in frames)} t={time.time()-t0:.0f}s")

    t = pd.concat(frames, ignore_index=True).sort_values(['date', 'code']).reset_index(drop=True)
    t.to_pickle(OUT)
    print(f"[done] {OUT} rows={len(t)} dates={t['date'].nunique()} "
          f"({t['date'].min()} ~ {t['date'].max()}) {time.time()-t0:.0f}s")


if __name__ == '__main__':
    main()
