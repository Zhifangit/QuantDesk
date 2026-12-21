# -*- coding: utf-8 -*-
"""QuantDesk v3.2 最终主策略回测（与实盘 screener / 竞价 / T+3 口径对齐）

⚠ 2026-12-20 晚口径更正（重要）：
  本脚本的 frozen 1,073 只票池 **未施加原策略 fmv≥100亿 过滤**，也不是全市场；仅用于复现
  研究期 S2 的 184 笔/55.4%/1.805%/CAGR13.63%/MDD-9.17%/Sharpe2.01（该结果带票池选择偏差，不可作实盘预期）。
  用户最终口径（保留 fmv≥100亿，去掉换手限制）的回测见：
    backtest_fast.py（并行算全部候选）+ research_opt/redteam_fmv_eval.py（fmv100 票池评估）
  结果：旧基准 285笔 49.5%/+0.94%/CAGR8.06%/MDD-38.41%/Sharpe0.86；S2 170笔 54.1%/+1.52%/CAGR11.07%/MDD-11.20%/Sharpe1.65。
  参见 docs/OPT_20261220_REDTEAM.md §0.2。

主策略 S2（2026-12-20 研究定稿；见 research_opt/fullpool/REPORT.md 与 docs/OPT_20261220.md）：
  1) T 日收盘：全市场公式可买档（满仓猛干 / 轻仓尝试，不含 LLM；temp/mkt 用 market_regime 共享代理）
     按 (满仓优先, score 降序, code 升序) 排名取前 TOPN=15（v3.2.4 联合候选 D，先排名后过滤）；
  2) T+1 竞价：沿用现行规则 auction_verdict ∈ {出手, 谨慎出手}
     （等价 open 在买区上半部 zone_pos>=0.5 且 gap>0；11:25 竞价量历史不可得，vr 中性近似）；
  3) 质量/风险过滤：vol_ratio>=2 且 pos_in_60d<=0.9 且 amt_pct>=50
     且 ret60<=20 且 vol_ratio<=3；
  4) 同日多只通过时只取 pick_rank 第一只（每日最多 1 只）；T+1 开盘买、T+3 收盘卖；
  5) 费用 0.127%/笔（佣金万一+印花千一，3.67 万/笔口径）；组合 50%/笔、最多 5 槽、先买后卖、线性盯市。

用法（cwd = C:\QuantDesk）：
  python -X utf8 backtest_strategy.py --start 2015-01-01 --end 2026-12-18 --out final_trades.csv
"""
import argparse
import math
import os
import sqlite3
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import engine
import quantdb as qdb
import signals
from backtest import _f
from backtest_auction import AuctionBacktester

FEE = 0.127
# v3.2.4（2026-12-21 用户确认采用全链路联合候选 D）
TOPN = 15
SCREEN_VR_MIN = 1.8
SCREEN_VR_MAX = 3.0
SCREEN_POS60_MAX = 0.9
SCREEN_AMT_PCT_MIN = 50.0
SCREEN_RET60_MAX = 26.0
SCREEN_ATR_PCT_MAX = 5.5
THR_FULL_SCORE = 82
BAND_FULL = 85
BAND_LIGHT = 40
RR_LIGHT = 0.9
TEMP_BAN = 30
TEMP_FULL = 50


def _amt_pct_map(db):
    """emo_daily.amt 近 250 日滚动分位（含当日，min_periods=60）→ {date: pct}，与筛选/研究同口径。"""
    rows = db.execute("select date, amt from emo_daily where amt is not null order by date").fetchall()
    if not rows:
        return {}
    s = pd.Series([float(r['amt']) for r in rows], index=[str(r['date'])[:10] for r in rows])
    pct = s.rolling(250, min_periods=60).apply(lambda x: 100.0 * (x <= x.iloc[-1]).mean(), raw=False)
    return {d: float(v) for d, v in pct.dropna().items()}


def _filters_pass(fr, amt_pct):
    try:
        vr = _f(fr.get('vol_ratio'), 0)
        if not (SCREEN_VR_MIN <= vr <= SCREEN_VR_MAX):
            return False
        if _f(fr.get('pos_in_60d'), 1.0) > SCREEN_POS60_MAX:
            return False
        if amt_pct is None or amt_pct < SCREEN_AMT_PCT_MIN:
            return False
        r60 = fr.get('ret60')
        if r60 is None or not np.isfinite(float(r60)) or float(r60) > SCREEN_RET60_MAX:
            return False
        if SCREEN_ATR_PCT_MAX > 0:
            atr = fr.get('atr_pct')
            if atr is None:
                cl = _f(fr.get('close'), 0); atr20 = _f(fr.get('atr20'), 0)
                atr = (atr20 / cl * 100.0) if cl > 0 else None
            if atr is not None and float(atr) > SCREEN_ATR_PCT_MAX:
                return False
        return True
    except Exception:
        return False


def _load_universe():
    """v3.2 主榜票池（与实盘 screener.v32_universe 同一份 v32_universe.txt）。"""
    try:
        p = os.path.join(ROOT, 'v32_universe.txt')
        with open(p, encoding='utf-8') as f:
            return {ln.strip() for ln in f if ln.strip()}
    except Exception:
        return set()


def run_backtest(db, start='2015-01-01', end='2026-12-18'):
    bt = AuctionBacktester(db, start=start, end=end)
    _uni = _load_universe()
    if _uni:
        bt.feat = {k: v for k, v in bt.feat.items() if k in _uni}
    # compute_features_frame 无 ret60：在加载好的特征帧上补（close/close.shift(60)-1）*100
    for code, ff in bt.feat.items():
        try:
            ff['ret60'] = (ff['close'] / ff['close'].shift(60) - 1) * 100
            bt.feat[code] = ff
        except Exception:
            pass
    amt_pct = _amt_pct_map(db)
    dates = bt.dates
    ND = len(dates)
    trades = []
    for di in range(1, ND):
        sig_date = dates[di - 1]
        buy_date = dates[di]
        cands = []
        for code in bt.feat:
            c = bt._signal_on(code, sig_date)
            if not c:
                continue
            c['code'] = code
            fr = bt.feat[code].loc[sig_date]
            c['_fr'] = fr
            c['ret60'] = fr.get('ret60')
            c['vol_ratio'] = fr.get('vol_ratio')
            c['pos_in_60d'] = fr.get('pos_in_60d')
            cands.append(c)
        cands.sort(key=lambda x: (0 if x['level'] == '满仓猛干' else 1, -x['score'], x['code']))
        top = cands[:TOPN]
        ap = amt_pct.get(sig_date)
        for c in top:
            if not _filters_pass(c['_fr'], ap):
                continue
            av = bt._auction_verdict(c, buy_date)
            if not av:
                continue
            verdict, gap, vr, px, tag = av
            if verdict not in ('出手', '谨慎出手'):
                continue
            p = bt.price.get(c['code'])
            if p is None or buy_date not in p.index:
                continue
            i = bt.date_pos[buy_date]
            bo = _f(p.loc[buy_date, 'open'], 0)
            if bo <= 0:
                continue
            rec = dict(sig_date=sig_date, buy_date=buy_date, code=c['code'], level=c['level'],
                       score=c['score'], band_hi=c.get('band_hi'), ret60=round(_f(c.get('ret60')), 2),
                       vol_ratio=round(_f(c.get('vol_ratio')), 2),
                       pos_in_60d=round(_f(c.get('pos_in_60d')), 3),
                       amt_pct=round(ap, 2) if ap is not None else None,
                       atr_pct=c.get('atr_pct'), gap=round(gap, 2), px=round(bo, 3),
                       buy=r'开盘价')
            for h in range(1, 11):
                j = i + h
                if j >= ND or dates[j] not in p.index:
                    rec['r%d' % h] = None
                else:
                    rec['r%d' % h] = round((_f(p.loc[dates[j], 'close'], 0) / bo - 1) * 100, 2)
            trades.append(rec)
    df = pd.DataFrame(trades)
    if len(df):
        df = df.sort_values(['buy_date', 'score'], ascending=[True, False]).reset_index(drop=True)
        df['rk'] = df.groupby('buy_date').cumcount() + 1
    return bt, df


def _trade_stats(g, h=3, fee=FEE):
    x = (g['r%d' % h].astype(float) - fee).dropna()
    if len(x) == 0:
        return dict(n=0)
    w = x[x > 0]
    l = x[x <= 0]
    return dict(n=int(len(x)), win=round(float((x > 0).mean() * 100), 1), mean=round(float(x.mean()), 3),
                median=round(float(x.median()), 3),
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(l) and l.mean() != 0 else None,
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
                t=round(float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))), 2) if len(x) > 1 else None)


def portfolio_rk1(df, start='2015-01-05', end=None, h=3, wf=50.0, wl=50.0, slots=5, fee=FEE):
    """50/50、5 槽、先买后卖、线性盯市（与 v3_long_eval / 报告基准完全同口径）。"""
    # 交易日历（2014 起，与 v3_long_eval 同）
    import sqlite3
    db = sqlite3.connect('file:' + os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'quant.db').replace('\\', '/') + '?mode=ro', uri=True)
    dates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') and date>='2014-01-01' order by date")]
    db.close()
    pos = {d: i for i, d in enumerate(dates)}
    ND = len(dates)
    r1 = df[df.rk == 1].copy()
    r1['bi'] = r1.buy_date.map(pos)
    r1['ord'] = range(len(r1))
    tr = r1.dropna(subset=['bi']).copy()
    tr['bi'] = tr.bi.astype(int)
    ev = {}
    for row in tr.itertuples(index=False):
        isf = (row.level == '满仓猛干')
        ret = float(getattr(row, 'r%d' % h)) - fee
        if not np.isfinite(ret):
            continue
        ev.setdefault(int(row.bi), []).append((isf, ret))
    a, b = wf / 100.0, wl / 100.0
    cash = 1.0
    eqv = 1.0
    posl = []
    eqs = np.empty(ND + 1)
    eqs[0] = 1.0
    peak, mdd = 1.0, 0.0
    taken = []
    for j in range(ND):
        for isf, ret in ev.get(j, ()):
            if len(posl) >= slots:
                break
            alloc = min(eqv * (a if isf else b), cash)
            if alloc <= 1e-9:
                continue
            posl.append((j + h, alloc, ret))
            cash -= alloc
            taken.append(ret)
        k = 0
        while k < len(posl):
            if posl[k][0] <= j:
                cash += posl[k][1] * (1 + posl[k][2] / 100.0)
                posl.pop(k)
            else:
                k += 1
        mv = sum(al * (1 + ret / 100.0 * min(1.0, (j - (ex - h) + 0.5) / h)) for ex, al, ret in posl)
        eqv = cash + mv
        eqs[j + 1] = eqv
        if eqv > peak:
            peak = eqv
        dd = eqv / peak - 1
        if dd < mdd:
            mdd = dd
    # start 可能落在非交易日（如 2022-01-01）：取 >= start 的首个交易日；end 同理截到 <= end 的末日
    si = 0
    for i, d in enumerate(dates):
        if d >= start:
            si = i
            break
    ei = ND
    if end:
        for i, d in enumerate(dates):
            if d > str(end)[:10]:
                ei = i
                break
    eq_s = eqs[si:ei + 1] if ei < ND else eqs[si:]
    base = eq_s[0] if eq_s[0] > 0 else 1.0
    eq_s = eq_s / base
    rr = np.diff(eq_s) / eq_s[:-1]
    n_days = len(eq_s) - 1
    cagr = eq_s[-1] ** (252.0 / n_days) - 1
    sd = rr.std(ddof=1)
    sharpe = rr.mean() / sd * math.sqrt(252) if sd > 0 else float('nan')
    pk, mdd2 = 1.0, 0.0
    for x in eq_s:
        pk = max(pk, x)
        mdd2 = min(mdd2, x / pk - 1)
    s = np.array(taken)
    w = s[s > 0]
    l = s[s <= 0]
    return dict(final=round(eq_s[-1] * 100, 1), cagr=round(cagr * 100, 2), mdd=round(mdd2 * 100, 2),
                sharpe=round(sharpe, 2), calmar=round(cagr / abs(mdd2), 2) if mdd2 < 0 else None,
                n=len(s), win=round((s > 0).mean() * 100, 1) if len(s) else None,
                pl=round(w.mean() / abs(l.mean()), 2) if len(l) else None,
                pf=round(w.sum() / abs(l.sum()), 2) if len(l) and l.sum() != 0 else None,
                avg_expo=None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2015-01-01')
    ap.add_argument('--end', default='2026-12-18')
    ap.add_argument('--out', default='final_trades.csv')
    a = ap.parse_args()
    db = sqlite3.connect('file:' + os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'quant.db').replace('\\', '/') + '?mode=ro', uri=True)
    bt, df = run_backtest(db, a.start, a.end)
    db.close()
    print('S2 主策略回测：%s ~ %s，全部通过信号 %d 笔 / %d 个买入日' % (a.start, a.end, len(df), df.buy_date.nunique() if len(df) else 0))
    periods = [('full', None, None), ('train_2015_2021', None, '2021-12-31'),
               ('oos_2022_2026', '2022-01-01', None), ('2015_2019', None, '2019-12-31'),
               ('2020_2026', '2020-01-01', None), ('2024_2026', '2024-01-01', None)]
    for label, lo, hi in periods:
        sub = df
        if lo:
            sub = sub[sub.sig_date >= lo]
        if hi:
            sub = sub[sub.sig_date <= hi]
        rk1 = sub[sub.rk == 1]
        s_all = _trade_stats(sub)
        s_rk1 = _trade_stats(rk1)
        print('[%s] 全部: %s | rank1: %s' % (label, s_all, s_rk1))
        p = portfolio_rk1(sub, start=lo or '2015-01-05', end=hi)
        print('    portfolio(rank1, 50/50, 5槽, T+3):', p)
    if a.out:
        df.to_csv(a.out, index=False, encoding='utf-8-sig')
        print('saved', a.out, len(df))


if __name__ == '__main__':
    main()
