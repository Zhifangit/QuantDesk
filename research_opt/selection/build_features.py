# -*- coding: utf-8 -*-
"""为 v3 长历史竞价成交表（3881 笔）重建信号日可得特征（2015-2026）。

输入：
  C:/QuantDesk/v3_long_all_trades_withfeat.csv   （只读）
  C:/QuantDesk/data/quant.db                      （sqlite mode=ro 只读）
输出：
  research_opt/selection/trades_features_full.csv

所有特征只用 sig_date 收盘及之前的数据（T 日收盘可知）。r1..r10 为给定标签，不参与特征。
"""
import os
import sqlite3
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DB = os.path.join(ROOT, 'data', 'quant.db')


def load_base():
    t = pd.read_csv(os.path.join(ROOT, 'v3_long_all_trades_withfeat.csv'), dtype={'code': str})
    t['code'] = t['code'].str.zfill(6)
    t['sig_date'] = t['sig_date'].astype(str).str[:10]
    t['buy_date'] = t['buy_date'].astype(str).str[:10]
    # 去掉旧的重复特征列（保留 r1..r10、gap、level、verdict、tag、downgrade、ord、keep）
    keep = ['sig_date', 'buy_date', 'code', 'level', 'verdict', 'tag', 'gap', 'px', 'downgrade',
            'r1', 'r2', 'r3', 'r4', 'r5', 'r6', 'r7', 'r8', 'r9', 'r10', 'bi', 'ord']
    t = t[keep].copy()
    return t


def stock_features(db, codes):
    q = ','.join('?' * len(codes))
    raw = pd.read_sql_query(
        f"select code,date,open,high,low,close,volume,amount from kline "
        f"where code in ({q}) and date>='2013-06-01' order by code,date",
        db, params=codes)
    raw['date'] = raw['date'].astype(str).str[:10]
    for c in ('open', 'high', 'low', 'close', 'volume', 'amount'):
        raw[c] = pd.to_numeric(raw[c], errors='coerce')
    out = []
    for code, g in raw.groupby('code', sort=False):
        g = g.dropna(subset=['open', 'high', 'low', 'close']).reset_index(drop=True)
        c, o, h, l, v = g.close, g.open, g.high, g.low, g.volume
        pc = c.shift(1)
        tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
        atr20 = tr.rolling(20).mean()
        ma5, ma10, ma20, ma60 = [c.rolling(n).mean() for n in (5, 10, 20, 60)]
        diff = c.diff()
        rsi = {}
        for n in (6, 12, 24):
            up = diff.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
            dn = (-diff.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
            rsi[n] = 100 - 100 / (1 + up / dn.replace(0, 1e-9))
        # MACD (12,26,9)
        ema12 = c.ewm(span=12, adjust=False).mean()
        ema26 = c.ewm(span=26, adjust=False).mean()
        dif = ema12 - ema26
        dea = dif.ewm(span=9, adjust=False).mean()
        hist = (dif - dea) * 2
        hi60 = h.rolling(60).max(); lo60 = l.rolling(60).min()
        pos60 = ((c - lo60) / (hi60 - lo60).replace(0, 1e-9)).clip(0, 1)
        hi20 = h.rolling(20).max()
        hi250 = h.rolling(250).max(); lo250 = l.rolling(250).min()
        pos250 = ((c - lo250) / (hi250 - lo250).replace(0, 1e-9)).clip(0, 1)
        vr = (v / v.shift(1).rolling(5).mean()).replace([np.inf, -np.inf], np.nan)
        pct = c / pc - 1
        big = (pct >= 0.05).to_numpy()
        # 距最近一次 >=5% 大阳的交易日数（0=当日）；过去20日内计数
        age = np.full(len(g), np.nan)
        last = -1
        for i in range(len(g)):
            if big[i]:
                last = i
            if last >= 0:
                age[i] = i - last
        age = pd.Series(age).where(pd.Series(age) < 20)
        nbig = pd.Series(big.astype(float)).rolling(20).sum()
        up = (c > pc).astype(float)
        # 连涨天数：截至当日的连续 close>prev close 天数
        streak = np.zeros(len(g))
        s = 0
        for i in range(len(g)):
            if i > 0 and c.iloc[i] > c.iloc[i - 1]:
                s += 1
            else:
                s = 0
            streak[i] = s
        f = pd.DataFrame({
            'date': g.date, 'f_close': c, 'f_open': o, 'f_high': h, 'f_low': l,
            'f_volume': v, 'f_amount': g.amount,
            'pct_chg': pct * 100,
            'rsi6': rsi[6], 'rsi12': rsi[12], 'rsi24': rsi[24],
            'ma5': ma5, 'ma10': ma10, 'ma20': ma20, 'ma60': ma60,
            'ma_bull': (ma5 > ma10) & (ma10 > ma20) & (ma20 > ma60),
            'ma20_gt_ma60': ma20 > ma60,
            'ma5_gt_ma20': ma5 > ma20,
            'ma20_slope5': (ma20 / ma20.shift(5) - 1) * 100,
            'ma60_slope10': (ma60 / ma60.shift(10) - 1) * 100,
            'dist_ma20': (c / ma20 - 1) * 100,
            'dist_ma60': (c / ma60 - 1) * 100,
            'ret5': (c / c.shift(5) - 1) * 100,
            'ret20': (c / c.shift(20) - 1) * 100,
            'ret60': (c / c.shift(60) - 1) * 100,
            'vr': vr, 'pos60': pos60, 'pos250': pos250,
            'hi20': hi20, 'ma20_prev5': ma20.shift(5),
            'hist_prev': hist.shift(1), 'prev_close': pc,
            'dist_hi20': (c / hi20 - 1) * 100,
            'dist_hi60': (c / hi60 - 1) * 100,
            'atr_pct': atr20 / c * 100,
            'amount': g.amount, 'amt_yi': g.amount / 1e8,
            'amount_ma5': g.amount.rolling(5).mean(),
            'big_day_20': (pct >= 0.05).rolling(20).max().astype(bool),
            'big_day_age': age, 'n_big_20': nbig,
            'day_close_pos': ((c - l) / (h - l).replace(0, 1e-9)).clip(0, 1),
            'amplitude': (h - l) / pc * 100,
            'up_streak': streak,
            'dif': dif, 'dea': dea, 'macd_hist': hist,
            'macd_golden': (dif > dea) & (hist > 0),
            'hist_expand': hist > hist.shift(1),
        })
        out.append(f.assign(code=code))
    feat = pd.concat(out, ignore_index=True)
    return feat


def market_features(db):
    e = pd.read_sql_query(
        "select date,red,green,zt,dt,zb,zbr,lb,lb4,maxboard,yizi,amt,hs300,if_basis from emo_daily order by date", db)
    e['date'] = e['date'].astype(str).str[:10]
    for c in e.columns:
        if c != 'date':
            e[c] = pd.to_numeric(e[c], errors='coerce')
    hs = e.hs300
    ret = hs / hs.shift(1) - 1
    e['hs_ma20'] = hs.rolling(20).mean()
    e['hs_ma60'] = hs.rolling(60).mean()
    e['hs_up_ma20'] = hs > e.hs_ma20
    e['hs_up_ma60'] = hs > e.hs_ma60
    e['hs_ret5'] = (hs / hs.shift(5) - 1) * 100
    e['hs_ret20'] = (hs / hs.shift(20) - 1) * 100
    e['hs_dret'] = ret * 100
    e['hs_vol20'] = ret.rolling(20).std() * np.sqrt(252) * 100
    e['hs_dist_ma20'] = (hs / e.hs_ma20 - 1) * 100
    e['hs_ma20_slope5'] = (e.hs_ma20 / e.hs_ma20.shift(5) - 1) * 100
    e['hs_up50_20'] = (ret > 0).rolling(20).sum()
    # 连续上涨/下跌天数
    upstreak = np.zeros(len(e)); downstreak = np.zeros(len(e))
    us = ds = 0
    for i in range(len(e)):
        if i > 0 and hs.iloc[i] > hs.iloc[i - 1]:
            us += 1; ds = 0
        elif i > 0 and hs.iloc[i] < hs.iloc[i - 1]:
            ds += 1; us = 0
        else:
            us = ds = 0
        upstreak[i] = us; downstreak[i] = ds
    e['hs_up_streak'] = upstreak
    e['hs_down_streak'] = downstreak
    e['zbr_pct'] = e.zbr.rolling(260, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
    e['amt_pct'] = e.amt.rolling(250, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
    # 涨跌家数比、涨停跌停差
    e['red_ratio'] = e.red / (e.red + e.green).replace(0, np.nan)
    e['zt_dt_diff'] = e.zt - e.dt
    e['zbr_raw'] = e.zbr
    # 市场温度（复刻 backtest_auction.market_temp_history，逐日只用截至当日的历史）
    temp = np.full(len(e), 50.0)
    for i in range(len(e)):
        r = e.iloc[i]
        parts = []
        if pd.notna(r.red) and pd.notna(r.green) and r.red + r.green > 0:
            parts.append((0.20, r.red / (r.red + r.green) * 100))
        if pd.notna(r.zt):
            hd = (e.zt - e.dt).iloc[:i + 1].dropna()
            if len(hd) > 20:
                rdt = r['dt']
                parts.append((0.15, float((hd <= (r.zt - (rdt if pd.notna(rdt) else 0))).mean() * 100)))
        if pd.notna(r.maxboard):
            parts.append((0.12, min(100.0, float(r.maxboard) / 7 * 100)))
        if pd.notna(r.zbr):
            parts.append((0.13, max(0.0, min(100.0, 100 - float(r.zbr)))))
        if pd.notna(r.amt):
            ha = e.amt.iloc[:i + 1].dropna()
            if len(ha) > 20:
                parts.append((0.10, float((ha <= r.amt).mean() * 100)))
        if parts:
            temp[i] = sum(w * v for w, v in parts) / sum(w for w, _ in parts)
    e['mkt_temp'] = temp
    mcols = ['date', 'hs300', 'hs_ma20', 'hs_ma60', 'hs_up_ma20', 'hs_up_ma60', 'hs_ret5', 'hs_ret20',
             'hs_dret', 'hs_vol20', 'hs_dist_ma20', 'hs_ma20_slope5', 'hs_up50_20', 'hs_up_streak',
             'hs_down_streak', 'zbr', 'zbr_pct', 'amt', 'amt_pct', 'red', 'green', 'red_ratio',
             'zt', 'dt', 'zt_dt_diff', 'lb', 'maxboard', 'mkt_temp']
    return e[mcols]


def main():
    db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    t = load_base()
    codes = sorted(t.code.unique())
    print('trades', len(t), 'codes', len(codes))
    sf = stock_features(db, codes)
    print('stock feature rows', len(sf), 'missing sig match:',
          len(t.merge(sf, left_on=['code', 'sig_date'], right_on=['code', 'date'], how='left')) - len(t))
    # 用特征表对 2020+ 做校验
    m = t.merge(sf, left_on=['code', 'sig_date'], right_on=['code', 'date'], how='left')
    assert m.atr_pct.isna().sum() == 0, m.atr_pct.isna().sum()
    old = pd.read_csv(os.path.join(ROOT, 'v3_trades_features.csv'), dtype={'code': str})
    old['code'] = old['code'].str.zfill(6)
    chk = m.merge(old[['sig_date', 'code', 'rsi6', 'rsi12', 'atr_pct', 'ret20', 'vr', 'pos60', 'amount']],
                  on=['sig_date', 'code'], how='inner', suffixes=('', '_old'))
    for c in ('rsi6', 'rsi12', 'atr_pct', 'ret20', 'vr', 'pos60'):
        d = (chk[c] - chk[c + '_old']).abs()
        print('validate', c, 'n', len(chk), 'maxdiff', round(float(d.max()), 4), 'corr',
              round(float(chk[[c, c + '_old']].corr().iloc[0, 1]), 6))
    # ---- 复刻生产 score_raw（engine.quant_score，v3.0 口径）----
    import sys
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import engine
    def _score(r):
        f = dict(
            close=float(r.f_close), ma5=round(r.ma5, 2), ma10=round(r.ma10, 2),
            ma20=round(r.ma20, 2), ma60=round(r.ma60, 2),
            ma20_slope5=round(r.ma20_slope5, 2) if pd.notna(r.ma20_slope5) else 0.0,
            dif=round(r.dif, 3), dea=round(r.dea, 3), macd_hist=round(r.macd_hist, 3),
            hist_prev=round(r.hist_prev, 3) if pd.notna(r.hist_prev) else 0.0,
            hist_expand=bool(r.hist_expand), rsi12=round(r.rsi12, 1),
            vol_ratio=round(r.vr, 2) if pd.notna(r.vr) else 1.0,
            pct_chg=round(r.pct_chg, 2), day_close_pos=round(r.day_close_pos, 3),
            hi20=round(r.hi20, 2), ma20_dev=round(r.dist_ma20, 2),
            pos_in_250d=round(r.pos250, 3), pos_in_60d=round(r.pos60, 3))
        return engine.quant_score(f)
    sc = m.apply(_score, axis=1)
    m['score_raw'] = [x[0] for x in sc]
    m['score_detail'] = [x[1] for x in sc]
    # 与生产 ord 的一致性校验：轻仓票按 ord 升序应大致是 score_raw 降序
    chk2 = m[m.level == '轻仓尝试'].groupby('sig_date').filter(lambda g: len(g) >= 2)
    cors = chk2.groupby('sig_date').apply(
        lambda g: g.ord.rank().corr(g.score_raw.rank()), include_groups=False)
    print('score reconstruction: within-day corr(ord,score) n_days', len(cors), 'median', round(float(cors.median()), 3),
          'share<-0.8', round(float((cors < -0.8).mean()), 3))
    mf = market_features(db)
    m = m.merge(mf, left_on='sig_date', right_on='date', how='left', suffixes=('', '_mkt'))
    print('market missing:', m[['hs_up_ma20', 'zbr_pct', 'mkt_temp']].isna().sum().to_dict())
    m = m.drop(columns=['date'])
    out = os.path.join(HERE, 'trades_features_full.csv')
    m.to_csv(out, index=False, encoding='utf-8')
    print('saved', out, m.shape)
    print('amt_pct missing', int(m.amt_pct.isna().sum()), 'big_day_age missing', int(m.big_day_age.isna().sum()))


if __name__ == '__main__':
    main()
