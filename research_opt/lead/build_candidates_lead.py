# -*- coding: utf-8 -*-
"""Lead backup: build candidate-level dataset for v3 buyable signals (2015-2026).

Rows = T-close buyable-level candidates (before T+1 auction filter), with
T-day features, market features, T+1 open/gap/zone stats and forward returns.
Read-only on data/quant.db.
"""
import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import backtest_auction as ba  # noqa: E402
from backtest_auction import AuctionBacktester  # noqa: E402

OUT_DIR = os.path.join(ROOT, 'research_opt', 'lead', 'data')
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    t0 = time.time()
    db = sqlite3.connect('file:' + os.path.join(ROOT, 'data', 'quant.db').replace('\\', '/') + '?mode=ro', uri=True)
    print('loading backtester...', flush=True)
    bt = AuctionBacktester(db, start='2015-01-01', end='2026-12-18')
    dates = bt.dates
    ND = len(dates)
    pos = {d: i for i, d in enumerate(dates)}
    print('loaded %.1fs: codes=%d dates=%d' % (time.time() - t0, len(bt.feat), ND), flush=True)

    # --- market extras (all point-in-time, known at T close) ---
    emo = pd.read_sql_query(
        'select date,hs300,red,green,zt,dt,zbr,lb,maxboard,yizi,amt,jinji,med,if_basis,im_basis '
        'from emo_daily order by date', db)
    emo['date'] = emo['date'].astype(str).str[:10]
    for c in emo.columns:
        if c != 'date':
            emo[c] = pd.to_numeric(emo[c], errors='coerce')
    emo = emo.set_index('date')
    emo['hs_ma20'] = emo.hs300.rolling(20).mean()
    emo['hs_ma60'] = emo.hs300.rolling(60).mean()
    emo['hs_ret5'] = (emo.hs300 / emo.hs300.shift(5) - 1) * 100
    emo['hs_ret20'] = (emo.hs300 / emo.hs300.shift(20) - 1) * 100
    emo['hs_dret'] = (emo.hs300 / emo.hs300.shift(1) - 1) * 100
    emo['hs_up_ma20'] = emo.hs300 > emo.hs_ma20
    emo['hs_up_ma60'] = emo.hs300 > emo.hs_ma60
    emo['zbr_pct'] = emo.zbr.rolling(260, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
    emo['amt_pct'] = emo.amt.rolling(250, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
    emo['red_ratio'] = emo.red / (emo.red + emo.green).replace(0, np.nan) * 100
    emo_map = emo.to_dict('index')

    # feature columns to carry from signal day
    fcols = ['close', 'open', 'high', 'low', 'volume', 'amount', 'pct_chg',
             'rsi6', 'rsi12', 'rsi24', 'ma5', 'ma10', 'ma20', 'ma60', 'ma_bull',
             'ma20_slope5', 'ma20_dev', 'pos_in_60d', 'pos_in_250d', 'hi20', 'hi60',
             'atr20', 'chg20', 'vol_ratio', 'vol_ratio_prev', 'day_close_pos',
             'macd_hist', 'hist_prev', 'hist_expand', 'dif', 'dea', 'macd_golden',
             'near_hi20', 'big_day_20', 'big_day_age']

    rows = []
    t1 = time.time()
    skipped = 0
    for ci, code in enumerate(bt.feat):
        ff = bt.feat[code]
        p = bt.price.get(code)
        if p is None or ff is None:
            continue
        # vectorized cheap prefilter: big_day_20 + score>=60 + overheat count<2
        rsi6 = ff['rsi6']
        pos60 = ff['pos_in_60d']
        chg20 = ff['chg20']
        over_cnt = (rsi6 >= 80).astype(int) + (pos60 >= 0.95).astype(int) + (chg20 >= 25).astype(int)
        pre = (ff['big_day_20'].astype(bool)) & (ff['score'] >= 60.0) & (over_cnt < 2)
        cand_dates = ff.index[pre]
        valid_from = bt.valid_from.get(code, '')
        # keep only dates that are in global calendar and within range
        cand_dates = [d for d in cand_dates if d in pos and d >= valid_from and pos[d] + 1 < ND]
        for sd in cand_dates:
            c = bt._signal_on(code, sd)
            if not c:
                continue
            di = pos[sd] + 1
            bd = dates[di]
            av = bt._auction_verdict(c, bd)
            f = ff.loc[sd]
            row = dict(sig_date=sd, buy_date=bd, code=code,
                       level=c['level'], score=c['score'], band_hi=c['band_hi'],
                       buy_lo=c['buy_lo'], buy_hi=c['buy_hi'], sl=c['sl'], tp1=c['tp1'],
                       rr_now=c['rr_now'], rr_zone=c.get('rr_zone'), atr_pct=c.get('atr_pct'),
                       temp=c.get('temp'), mkt=c.get('mkt'), downgrade=c.get('downgrade', ''))
            for k in fcols:
                row[k] = f.get(k, np.nan) if k in ff.columns else np.nan
            # market features on signal day
            em = emo_map.get(sd, {})
            for k in ['hs300', 'hs_ma20', 'hs_ma60', 'hs_ret5', 'hs_ret20', 'hs_dret',
                      'hs_up_ma20', 'hs_up_ma60', 'zbr', 'zbr_pct', 'amt', 'amt_pct',
                      'red', 'green', 'red_ratio', 'zt', 'dt', 'maxboard', 'lb', 'if_basis']:
                row['mkt_' + k] = em.get(k, np.nan)
            # T+1 buy-day bar
            has_bar = bd in p.index
            if has_bar:
                prev_d = dates[di - 1]
                prev_c = float(p.loc[prev_d, 'close']) if prev_d in p.index else np.nan
                bo = float(p.loc[bd, 'open']); bh = float(p.loc[bd, 'high'])
                bl = float(p.loc[bd, 'low']); bc = float(p.loc[bd, 'close'])
                gap = (bo / prev_c - 1) * 100 if prev_c > 0 else np.nan
                rng = c['buy_hi'] - c['buy_lo']
                zp = (bo - c['buy_lo']) / rng if rng > 0 else np.nan
                row.update(prev_close=prev_c, b_open=bo, b_high=bh, b_low=bl, b_close=bc,
                           gap=gap, zone_pos=zp,
                           in_buy_zone=bool(c['buy_lo'] <= bo < c['buy_hi']))
                rows.append(row)
            else:
                rows.append(row)
        if (ci + 1) % 100 == 0:
            print('  %d/%d codes, candidates=%d, %.1fs' % (ci + 1, len(bt.feat), len(rows), time.time() - t1), flush=True)

    print('candidate loop done %.1fs, rows=%d' % (time.time() - t1, len(rows)), flush=True)
    df = pd.DataFrame(rows)
    # --- forward returns from buy-day open: r1..r10, o1..o10, mfe/mae ---
    # Build per-code price lookups (global date-indexed)
    for h in range(1, 11):
        df['r%d' % h] = np.nan
        df['o%d' % h] = np.nan
        df['mfe%d' % h] = np.nan
        df['mae%d' % h] = np.nan
    # group rows by code for efficient assignment
    for code, idx in df.groupby('code').groups.items():
        p = bt.price.get(code)
        if p is None:
            continue
        for i in idx:
            bd = df.at[i, 'buy_date']
            if bd not in p.index:
                continue
            di = pos[bd]
            bo = float(df.at[i, 'b_open'])
            if not np.isfinite(bo) or bo <= 0:
                continue
            for h in range(1, 11):
                j = di + h
                if j >= ND:
                    break
                d2 = dates[j]
                if d2 not in p.index:
                    # keep NaN for missing bar, continue to later h
                    continue
                rowp = p.loc[d2]
                df.at[i, 'r%d' % h] = round((float(rowp['close']) / bo - 1) * 100, 2)
                df.at[i, 'o%d' % h] = round((float(rowp['open']) / bo - 1) * 100, 2)
                # MFE/MAE over buy+1..buy+h using available bars
                sub_dates = [dates[k] for k in range(di + 1, j + 1) if dates[k] in p.index]
                if sub_dates:
                    sub = p.loc[sub_dates]
                    df.at[i, 'mfe%d' % h] = round((float(sub['high'].max()) / bo - 1) * 100, 2)
                    df.at[i, 'mae%d' % h] = round((float(sub['low'].min()) / bo - 1) * 100, 2)
    # auction tag/verdict (same as backtest)
    tags = []
    verds = []
    for r in df.itertuples(index=False):
        if pd.isna(r.b_open):
            tags.append('no_bar'); verds.append('无数据'); continue
        c = dict(code=r.code, level=r.level, score=r.score, band_hi=r.band_hi,
                 buy_lo=r.buy_lo, buy_hi=r.buy_hi, sl=r.sl, tp1=r.tp1,
                 rr_now=r.rr_now, max_chase=round(r.buy_hi * 1.01, 2),
                 temp=r.temp, mkt=r.mkt, atr_pct=r.atr_pct, overheat=False)
        av = bt._auction_verdict(c, r.buy_date)
        if av is None:
            tags.append('no_bar'); verds.append('无数据')
        else:
            verdict, gap, vr, px, tag = av
            tags.append(tag); verds.append(verdict)
    df['tag'] = tags
    df['auction_verdict'] = verds
    df['buy_tradable'] = df['b_open'].notna()
    out = os.path.join(OUT_DIR, 'candidates_lead.csv.gz')
    df.to_csv(out, index=False, encoding='utf-8-sig', compression='gzip')
    print('saved', out, df.shape, 'total %.1fs' % (time.time() - t0), flush=True)

    # reconcile against existing backtest
    ex = pd.read_csv(os.path.join(ROOT, 'backtest_auction_2015_trades.csv'), dtype={'code': str})
    ex['code'] = ex['code'].str.zfill(6)
    ex['sig_date'] = ex['sig_date'].astype(str).str[:10]
    ex['buy_date'] = ex['buy_date'].astype(str).str[:10]
    ex['code'] = ex['code'].astype(str).str.zfill(6)
    cur = df[df.auction_verdict.isin(['出手', '谨慎出手'])].copy()
    cur['code'] = cur['code'].astype(str).str.zfill(6)
    m = ex.merge(cur, on=['code', 'sig_date', 'buy_date'], how='left', suffixes=('_ex', '_cur'))
    print('existing trades:', len(ex), 'matched:', m.r1_cur.notna().sum())
    if m.r1_cur.notna().any():
        diff = (m.r1_ex - m.r1_cur).abs()
        print('r1 max abs diff:', round(float(diff.max()), 3), '>0.02:', int((diff > 0.02).sum()))
    print('candidate total:', len(df), 'buyable auction pass:', len(cur), 'in_buy_zone:', int(df.in_buy_zone.fillna(False).sum()))


if __name__ == '__main__':
    main()
