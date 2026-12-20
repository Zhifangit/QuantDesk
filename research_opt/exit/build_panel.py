# -*- coding: utf-8 -*-
"""构建卖出规则研究面板（只读 DB + 现有 CSV），输出 research_opt/exit/ 下的缓存。
每个 trade 给出 h=0..MAXH 的日K（h=0 为买入日，开盘=买入价）与当日收盘可知指标。"""
import sqlite3
import numpy as np
import pandas as pd

OUT = r'C:\QuantDesk\research_opt\exit'
DB = 'file:C:/QuantDesk/data/quant.db?mode=ro'
FEE = 0.127
MAXH = 20

con = sqlite3.connect(DB, uri=True)

def load_trades(fn, rk1=False):
    t = pd.read_csv(r'C:\QuantDesk\\' + fn, dtype={'code': str})
    t['code'] = t['code'].str.zfill(6)
    t['sig_date'] = t['sig_date'].astype(str).str[:10]
    t['buy_date'] = t['buy_date'].astype(str).str[:10]
    t = t.sort_values(['buy_date', 'ord']).reset_index(drop=True)
    t['rk'] = t.groupby('buy_date').cumcount() + 1
    if rk1:
        t = t[t.rk == 1].reset_index(drop=True)
    return t

# 交易日历与 v3_long_eval.py 完全一致：60/00 股票在 kline 中出现过的日期
dates = [str(r[0])[:10] for r in con.execute(
    "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
pos = {d: i for i, d in enumerate(dates)}
ND = len(dates)

def build(tag, t):
    codes = sorted(t.code.unique())
    q = ','.join('?' * len(codes))
    raw = pd.read_sql_query(
        f"select code,date,open,high,low,close,volume,amount,is_synthetic from kline "
        f"where code in ({q}) and date>='2013-06-01' order by code,date",
        con, params=codes)
    raw['date'] = raw['date'].astype(str).str[:10]
    for c in ('open', 'high', 'low', 'close', 'volume', 'amount'):
        raw[c] = pd.to_numeric(raw[c], errors='coerce')
    # 指标
    recs = []
    for code, g in raw.groupby('code', sort=False):
        g = g.dropna(subset=['open', 'high', 'low', 'close']).sort_values('date').reset_index(drop=True)
        pc = g.close.shift(1)
        tr = pd.concat([g.high - g.low, (g.high - pc).abs(), (g.low - pc).abs()], axis=1).max(axis=1)
        atr14 = tr.rolling(14).mean()
        f = pd.DataFrame({
            'code': code, 'date': g.date.values,
            'o': g.open.values, 'hi': g.high.values, 'lo': g.low.values, 'cl': g.close.values,
            'pc': pc.values, 'amt': g.amount.values,
            'ma5': g.close.rolling(5).mean().values,
            'ma10': g.close.rolling(10).mean().values,
            'ma20': g.close.rolling(20).mean().values,
            'atr14': atr14.values,
        })
        recs.append(f)
    feat = pd.concat(recs, ignore_index=True)
    mp = feat.set_index(['code', 'date'])
    # 取窗口
    rows = []
    for tid, r in enumerate(t.itertuples(index=False)):
        i = pos.get(r.buy_date)
        if i is None:
            continue
        o0 = mp['o'].get((r.code, r.buy_date), np.nan)
        for h in range(0, MAXH + 1):
            if i + h >= ND:
                break
            d = dates[i + h]
            try:
                x = mp.loc[(r.code, d)]
            except KeyError:
                rows.append(dict(tid=tid, h=h, date=d, o=np.nan, hi=np.nan, lo=np.nan, cl=np.nan,
                                 pc=np.nan, ma5=np.nan, ma10=np.nan, ma20=np.nan, atr14=np.nan,
                                 gap_open_ret=np.nan))
                continue
            pcv = x['pc']; lim = np.floor(pcv * 1.10 * 100 + 0.5) / 100 if np.isfinite(pcv) else np.nan
            rows.append(dict(
                tid=tid, h=h, date=d, o=float(x['o']), hi=float(x['hi']), lo=float(x['lo']), cl=float(x['cl']),
                pc=float(pcv) if np.isfinite(pcv) else np.nan,
                ma5=float(x['ma5']), ma10=float(x['ma10']), ma20=float(x['ma20']),
                atr14=float(x['atr14']) if np.isfinite(x['atr14']) else np.nan,
                lim=float(lim) if np.isfinite(lim) else np.nan,
                lim_close=bool(np.isfinite(lim) and x['cl'] >= lim - 0.001),
                lim_touch=bool(np.isfinite(lim) and x['hi'] >= lim - 0.001),
                lim_open=bool(np.isfinite(lim) and x['o'] >= lim - 0.001),
                oneword=bool(np.isfinite(lim) and x['lo'] >= lim - 0.001 and x['cl'] >= lim - 0.001),
                r=(x['cl'] / o0 - 1) * 100 if o0 > 0 else np.nan,
                hi_ret=(x['hi'] / o0 - 1) * 100 if o0 > 0 else np.nan,
                lo_ret=(x['lo'] / o0 - 1) * 100 if o0 > 0 else np.nan,
                open_ret=(x['o'] / o0 - 1) * 100 if o0 > 0 else np.nan,
                gap_open_ret=(x['o'] / pcv - 1) * 100 if (np.isfinite(pcv) and pcv > 0) else np.nan,
            ))
    p = pd.DataFrame(rows)
    # 把交易元数据并入面板
    meta = t.copy(); meta['tid'] = range(len(t))
    meta = meta[['tid', 'code', 'sig_date', 'buy_date', 'rk', 'level', 'atr_pct', 'vr', 'pos60', 'gap', 'amt_pct', 'bi']]
    p = p.merge(meta, on='tid', how='left')
    p.to_pickle(f'{OUT}\\panel_{tag}.pkl')
    t.to_pickle(f'{OUT}\\trades_{tag}.pkl')
    # 校验
    w = p[p.h == 3].set_index('tid').r.reindex(range(len(t)))
    tv = t.r3.values
    m = np.isfinite(w.values) & np.isfinite(tv)
    err = np.nanmax(np.abs(w.values[m] - tv[m]))
    print(f'[{tag}] trades={len(t)} panel={len(p)} r3_maxerr={err:.4f} missing_h1..10=',
          int(p[(p.h >= 1) & (p.h <= 10)].groupby('h').size().reindex(range(1, 11)).isna().sum()))
    print('  atr14_pct@h0 vs csv atr_pct corr:',
          np.corrcoef(p[p.h == 0].atr14 / p[p.h == 0].cl * 100, p[p.h == 0].atr_pct)[0, 1].round(4))
    print('  limit_close days h1..10:', int(p[(p.h >= 1) & (p.h <= 10)].lim_close.sum()),
          ' oneword:', int(p[(p.h >= 1) & (p.h <= 10)].oneword.sum()))
    return p, t

if __name__ == '__main__':
    f = load_trades('v3_long_filtered_trades.csv')
    a = load_trades('v3_long_all_trades_withfeat.csv')
    print('filtered', len(f), 'rk1', int((f.rk == 1).sum()), 'all', len(a))
    pf, f = build('filtered', f)
    pa, a = build('all', a)
    # 检查 atr_pct 与自算 atr14% 差异
    x = pf[pf.h == 0]
    print(x[['atr_pct']].assign(calc=x.atr14 / x.cl * 100).describe().round(2))
    print('done')
