# -*- coding: utf-8 -*-
"""策略库批量扫描（日K、尾盘收盘信号→收盘买入、持有 T+1 / T+5，扣实际费用）。

- 数据：v3 data/quant.db，全 60/00 股票（1073 只；幸存者偏差，需标注）
- 区间：2020-01-02 ~ 2026-12-18
- 统一规则：信号在 T 日收盘计算（只用截至 T 收盘数据，PIT），T 日收盘价买入（≈尾盘），
  分别持 T+1（次日收盘）/ T+5（第 5 个交易日收盘）卖出；扣 0.127%/笔（万一不免五+千1，3.67 万/笔）。
- 把 40+ 种来自公开资料的经典策略（趋势/突破/均值回归/量价/形态/日历/择时）放到同一口径对比：
  OOS 之外全是样本内，阈值多为经典默认值，未做参数寻优（防过拟合）。
- 每策略输出：信号数、胜率、毛均值、扣费净均值、相对全A等权的超额（同期同持有期）。
"""
import math
import sqlite3
import time

import numpy as np
import pandas as pd

DB = 'data/quant.db'
START = '2020-01-02'
END = '2026-12-18'
FEE = 0.127   # % 单笔往返（3.67万/笔实际费率）


def main():
    t0 = time.time()
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    gdates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2019-12-01' order by date")]
    gidx = {d: i for i, d in enumerate(gdates)}
    codes = [r[0] for r in db.execute(
        "select distinct code from kline where code like '60%' or code like '00%'")]
    print('dates', len(gdates), 'codes', len(codes))

    # ---- 全A等权基准（收盘→收盘，h=1,5） ----
    cl = np.full((len(codes), len(gdates)), np.nan, dtype='float32')
    cidx = {c: i for i, c in enumerate(codes)}
    for r in db.execute(
            "select code,date,close from kline where date>='2019-12-01' "
            "and (code like '60%' or code like '00%')"):
        i = cidx.get(r[0]); j = gidx.get(str(r[1])[:10])
        if i is not None and j is not None and r[2]:
            cl[i, j] = float(r[2])
    bench = {}
    for h in (1, 5):
        arr = np.full(len(gdates), np.nan, dtype='float32')
        a = cl[:, :len(gdates) - h]; b = cl[:, h:]
        m = (a > 0) & (b > 0) & np.isfinite(a) & np.isfinite(b)
        cnt = m.sum(0); s = np.where(m, b / a - 1, 0).sum(0)
        good = cnt > 50
        arr[:len(gdates) - h][good] = (s[good] / cnt[good] * 100).astype('float32')
        bench[h] = arr
    # ---- HS300 择时 ----
    hs = pd.Series({str(r['date'])[:10]: float(r['hs300']) for r in db.execute(
        "select date,hs300 from emo_daily where hs300 is not null")})
    hs = hs.reindex(gdates).ffill().bfill()
    hs_ma20 = hs.rolling(20).mean(); hs_ma60 = hs.rolling(60).mean()
    tim_hs20 = (hs > hs_ma20).values
    tim_hs60 = (hs > hs_ma60).values

    STATS = {}
    def add_stats(name, did, r1, r5):
        st = STATS.setdefault(name, {k: 0.0 for k in (
            'n1', 'w1', 's1', 'sq1', 'sn1', 'se1', 'sqe1', 'we1',
            'n5', 'w5', 's5', 'sq5', 'sn5', 'se5', 'sqe5', 'we5',
            'sig')})
        st['sig'] += len(did)
        for h, r, tag in ((1, r1, '1'), (5, r5, '5')):
            b = bench[h][did] if len(did) else np.array([])
            ok = np.isfinite(r) & np.isfinite(b)
            n = int(ok.sum())
            if n == 0:
                continue
            rr = r[ok]; bb = b[ok]; ex = rr - bb
            st['n' + tag] += n
            st['w' + tag] += int((rr > 0).sum())
            st['s' + tag] += float(rr.sum())
            st['sq' + tag] += float((rr ** 2).sum())
            st['sn' + tag] += int(((rr - FEE) > 0).sum())
            st['se' + tag] += float(ex.sum())
            st['sqe' + tag] += float((ex ** 2).sum())
            st['we' + tag] += int((ex > 0).sum())

    def emit(name, mask, did_arr):
        """mask: boolean np array aligned to code rows; did_arr: global index per row (-1 if out)."""
        m = mask & base & (did_arr >= 0)
        if not m.any():
            return
        idx = np.where(m)[0]
        add_stats(name, did_arr[idx], r1v[idx], r5v[idx])

    n_code = 0
    for code in codes:
        rows = db.execute(
            "select date,open,high,low,close,volume,amount from kline where code=? "
            "and date>='2018-06-01' order by date", (code,)).fetchall()
        if len(rows) < 260:
            continue
        df = pd.DataFrame([dict(r) for r in rows])
        df['date'] = df['date'].astype(str).str[:10]
        for c in ('open', 'high', 'low', 'close', 'volume', 'amount'):
            df[c] = pd.to_numeric(df[c], errors='coerce')
        df = df.dropna(subset=['open', 'high', 'low', 'close']).reset_index(drop=True)
        if len(df) < 260:
            continue
        n_code += 1
        c, o, h, l, v, amt = df['close'], df['open'], df['high'], df['low'], df['volume'], df['amount']
        prevc = c.shift(1)
        ret1 = (c / prevc - 1) * 100
        ret3 = (c / c.shift(3) - 1) * 100
        ret5 = (c / c.shift(5) - 1) * 100
        ret10 = (c / c.shift(10) - 1) * 100
        ret20 = (c / c.shift(20) - 1) * 100
        ret60 = (c / c.shift(60) - 1) * 100
        ma5 = c.rolling(5).mean(); ma10 = c.rolling(10).mean(); ma20 = c.rolling(20).mean()
        ma60 = c.rolling(60).mean(); ma120 = c.rolling(120).mean()
        ema12 = c.ewm(span=12, adjust=False).mean()
        ema26 = c.ewm(span=26, adjust=False).mean()
        dif = ema12 - ema26
        dea = dif.ewm(alpha=1 / 9, adjust=False).mean()
        hist = (dif - dea) * 2
        # RSI
        diff = c.diff()
        def _rsi(n_):
            up = diff.clip(lower=0).ewm(alpha=1 / n_, adjust=False).mean()
            dn = (-diff.clip(upper=0)).ewm(alpha=1 / n_, adjust=False).mean()
            return 100 - 100 / (1 + up / dn.replace(0, 1e-9))
        rsi6 = _rsi(6); rsi12 = _rsi(12)
        # BOLL
        bmid = c.rolling(20).mean(); bstd = c.rolling(20).std()
        bup = bmid + 2 * bstd; bdn = bmid - 2 * bstd
        bw = (bup - bdn) / bmid
        # ATR
        pc = c.shift(1)
        tr = pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
        atr = tr.rolling(20).mean()
        atrp = atr / c * 100
        vma5 = v.shift(1).rolling(5).mean()
        volr = (v / vma5).replace([np.inf, -np.inf], np.nan).fillna(1.0)
        vma5c = v.rolling(5).mean(); vma20c = v.rolling(20).mean()
        amtr = (amt / amt.shift(1).rolling(5).mean()).replace([np.inf, -np.inf], np.nan)
        hi20p = h.shift(1).rolling(20).max(); lo20p = l.shift(1).rolling(20).min()
        hi60p = h.shift(1).rolling(60).max(); lo60p = l.shift(1).rolling(60).min()
        hi20i = h.rolling(20).max(); lo20i = l.rolling(20).min()
        hi60i = h.rolling(60).max(); lo60i = l.rolling(60).min()
        hi250i = h.rolling(250).max(); lo250i = l.rolling(250).min()
        pos60 = ((c - lo60i) / (hi60i - lo60i).replace(0, 1e-9)).clip(0, 1)
        pos250 = ((c - lo250i) / (hi250i - lo250i).replace(0, 1e-9)).clip(0, 1)
        bigday20 = (ret1 >= 5).rolling(20).max().fillna(0).astype(bool)
        # KDJ
        l9 = l.rolling(9).min(); h9 = h.rolling(9).max()
        rsv = ((c - l9) / (h9 - l9).replace(0, 1e-9) * 100).fillna(50)
        K = rsv.ewm(alpha=1 / 3, adjust=False).mean()
        D = K.ewm(alpha=1 / 3, adjust=False).mean()
        J = 3 * K - 2 * D
        # CCI14
        tp = (h + l + c) / 3
        tma = tp.rolling(14).mean()
        md = (tp - tma).abs().rolling(14).mean()
        cci = (tp - tma) / (0.015 * md.replace(0, 1e-9))
        bias20 = (c / ma20 - 1) * 100
        op_prev = o.shift(1); c_prev = c.shift(1)
        upstreak = (c > c.shift(1)).astype(int)
        # 连续阳线天数
        up_days = (c > c.shift(1))
        consec_up = up_days.groupby((~up_days).cumsum()).cumsum()
        consec_dn = (~up_days).groupby(up_days.cumsum()).cumsum()
        weekday = pd.to_datetime(df['date']).dt.dayofweek
        dom = pd.to_datetime(df['date']).dt.day

        # 日期定位 & 前向收益
        did = np.array([gidx.get(d, -1) for d in df['date']], dtype=int)
        close_map = dict(zip(df['date'], c.values))
        lmap = len(gdates)
        r1v = np.full(len(df), np.nan); r5v = np.full(len(df), np.nan)
        for k in range(len(df)):
            gi = did[k]
            if gi < 0:
                continue
            if gi + 1 < lmap:
                t1 = close_map.get(gdates[gi + 1])
                if t1 and c.values[k] > 0:
                    r1v[k] = (t1 / c.values[k] - 1) * 100
            if gi + 5 < lmap:
                t5 = close_map.get(gdates[gi + 5])
                if t5 and c.values[k] > 0:
                    r5v[k] = (t5 / c.values[k] - 1) * 100
        # 公共过滤：有量、非涨跌停、价格>1、有60根历史
        base = (np.arange(len(df)) >= 60) & (v.values > 0) & (c.values > 1) & (ret1.abs().values < 9.75) & np.isfinite(ret1.values)
        # 择时时间掩码
        timi = np.array([tim_hs20[gi] if gi >= 0 else False for gi in did])
        tims = np.array([tim_hs60[gi] if gi >= 0 else False for gi in did])
        # 只评估 2020 起
        inrange = np.array([gi >= gidx[START] and gi <= gidx[END] for gi in did])
        base = base & inrange

        bull = (ma5 > ma10) & (ma10 > ma20) & (ma20 > ma60)
        # ---------------- 策略定义 ----------------
        S = {}
        S['01 双均线金叉(5,20)'] = (ma5 > ma20) & (ma5.shift(1) <= ma20.shift(1))
        S['02 均线多头排列(5>10>20>60)'] = bull & (ma20 > ma20.shift(1))
        S['03 中期金叉(20上穿60)'] = (ma20 > ma60) & (ma20.shift(1) <= ma60.shift(1))
        S['04 收盘破20日高'] = c > hi20p
        S['05 放量破20日高(量比1.5)'] = (c > hi20p) & (volr >= 1.5)
        S['06 破60日新高'] = c > hi60p
        S['07 海龟突破+MA20向上'] = (c > hi20p) & (ma20 > ma20.shift(1))
        S['08 平台突破(20日振幅<10%)'] = (c > hi20p) & ((hi20p / lo20p - 1) < 0.10) & (volr > 1.2)
        S['09 MACD金叉'] = (dif > dea) & (dif.shift(1) <= dea.shift(1)) & (c > ma20)
        S['10 MACD零轴上金叉'] = (dif > dea) & (dif.shift(1) <= dea.shift(1)) & (dif > 0) & (c > ma60)
        S['11 红柱放大+多头排列'] = (hist > 0) & (hist > hist.shift(1)) & bull
        S['12 放量突破(量比>=2,涨>3%)'] = (volr >= 2.0) & (ret1 > 3) & (c > ma20)
        S['13 三连阳+放量'] = (consec_up >= 3) & (volr > 1.2)
        S['14 缩量回踩20日线'] = (c > ma60) & (ma20 > ma60) & (l <= ma20 * 1.01) & (c >= ma20) & (volr < 0.8)
        S['15 缩量回踩10日线'] = (c > ma20) & (ma20 > ma60) & (l <= ma10 * 1.01) & (c >= ma10) & (volr < 0.8)
        S['16 回踩布林中轨收阳'] = (c > ma20) & (l <= bmid) & (c >= bmid) & (c > o)
        S['17 RSI6<20超卖'] = rsi6 < 20
        S['18 RSI6<30且60日低位'] = (rsi6 < 30) & (pos60 < 0.30)
        S['19 布林下轨反弹'] = (l <= bdn) & (c > bdn)
        S['20 急跌≥5%收阳'] = (ret1 <= -5) & (c > o)
        S['21 5日跌≥12%收阳'] = (ret5 <= -12) & (c > o)
        S['22 连跌3日后收阳'] = (consec_dn >= 3) & (c > o)
        S['23 BIAS20<-10%'] = bias20 < -10
        S['24 20日新低后收阳'] = (l <= lo20p) & (c > o)
        S['26 KDJ低位金叉(K<25)'] = (K > D) & (K.shift(1) <= D.shift(1)) & (K < 25)
        S['27 KDJ超卖(K<20)'] = K < 20
        S['28 布林收口突破上轨'] = (bw < bw.rolling(60).quantile(0.2)) & (c > bup)
        S['29 ATR通道突破(MA20+2ATR)'] = c > (ma20 + 2 * atr)
        S['30 CCI从-100下方上穿'] = (cci > -100) & (cci.shift(1) <= -100)
        S['31 放量长下影'] = (((np.minimum(o, c) - l) / (h - l).replace(0, 1e-9)) > 0.55) & (volr > 1.2)
        S['32 阳包阴'] = (ret1 > 0) & (ret1.shift(1) < 0) & (c > op_prev) & (o < c_prev)
        S['33 低价股(<5元)+站上MA20'] = (c < 5) & (c > ma20)
        S['34 低波动(ATRP<2%)站上MA20'] = (atrp < 2.0) & (c > ma20) & (ma20 > ma20.shift(1))
        S['35 20日动量>20%'] = (ret20 > 20) & (ret1 > 0) & (pos60 < 0.9)
        S['36 60日动量>30%'] = (ret60 > 30) & (c > ma20)
        S['37 5日跌超8%后收阳'] = (ret5 < -8) & (ret1 > 0)
        S['38 周一效应(周一+站上MA20)'] = (weekday.values == 0) & (c > ma20)
        S['39 月初前3日+站上MA20'] = (dom.values <= 3) & (c > ma20)
        S['40 均线粘合突破'] = ((pd.concat([ma5, ma10, ma20], axis=1).max(axis=1) /
                               pd.concat([ma5, ma10, ma20], axis=1).min(axis=1) - 1) < 0.02) & (c > ma20) & (volr > 1.2)
        S['41 上升趋势中阴线回调'] = (c > ma20) & (ma20 > ma60) & (c < o)
        S['42 昨日涨停今日回踩'] = (ret1.shift(1) >= 9.5) & (ret1 < 3) & (c > ma5)
        S['43 布林下轨+RSI12<35'] = (l <= bdn) & (c > bdn) & (rsi12 < 35)
        S['44 动量20强+沪深300>MA20'] = (ret20 > 20) & (ret1 > 0) & (pos60 < 0.9) & timi
        S['45 双均线金叉+沪深300>MA60'] = ((ma5 > ma20) & (ma5.shift(1) <= ma20.shift(1))) & tims
        S['46 量价齐升(量比1.5+涨3%+MA20上)'] = (volr >= 1.5) & (ret1 > 3) & (ma20 > ma20.shift(1))
        S['47 5日均量上穿20日均量'] = (vma5c > vma20c) & (vma5c.shift(1) <= vma20c.shift(1))
        S['48 RSI12>50且回踩MA20'] = (rsi12 > 50) & (l <= ma20 * 1.01) & (c >= ma20) & (c > ma60)

        for nm, mk in S.items():
            emit(nm, mk.fillna(False).values.astype(bool) if hasattr(mk, 'fillna') else np.asarray(mk, dtype=bool), did)

    print(f'processed codes {n_code}, elapsed {time.time()-t0:.1f}s')
    # ---------------- 汇总 ----------------
    rows = []
    for nm, st in STATS.items():
        row = dict(name=nm, n_sig=int(st['sig']))
        for tag in ('1', '5'):
            n = st['n' + tag]
            if n > 0:
                mean = st['s' + tag] / n
                var = max(st['sq' + tag] / n - mean * mean, 0) / max(n - 1, 1)
                t = mean / math.sqrt(var) if var > 0 else 0
                ex = st['se' + tag] / n
                vex = max(st['sqe' + tag] / n - ex * ex, 0) / max(n - 1, 1)
                tex = ex / math.sqrt(vex) if vex > 0 else 0
                row[f'n{tag}'] = int(n)
                row[f'win{tag}'] = round(st['w' + tag] / n * 100, 1)
                row[f'avg{tag}'] = round(mean, 2)
                row[f'net{tag}'] = round(mean - FEE, 2)
                row[f't{tag}'] = round(t, 2)
                row[f'ex{tag}'] = round(ex, 2)
                row[f'tx{tag}'] = round(tex, 2)
                row[f'win_net{tag}'] = round(st['sn' + tag] / n * 100, 1)
        rows.append(row)
    res = pd.DataFrame(rows).sort_values('win5', ascending=False)
    res.to_csv('strategy_lab_results.csv', index=False)
    pd.set_option('display.width', 250)
    cols = ['name', 'n5', 'win5', 'net5', 'ex5', 'tx5', 't5', 'win1', 'net1', 'ex1', 'tx1', 't1']
    print(res[cols].head(20).to_string(index=False))
    print('\n按 T+5 超额排序 top15:')
    print(res.sort_values('ex5', ascending=False)[cols].head(15).to_string(index=False))
    print('\n按 T+5 净期望排序 top15:')
    print(res.sort_values('net5', ascending=False)[cols].head(15).to_string(index=False))
    print('elapsed', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()
