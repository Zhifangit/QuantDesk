# -*- coding: utf-8 -*-
"""V3 竞价确认成交（2020–2026，2307 笔）：
   1) 计算 T+1..T+10 持有收益（买入日开盘价 → 买入后第 h 个交易日收盘，扣费 0.127%）
   2) 仓位权重 0~100 整数百分比细网格（101×101，满仓档 w_full / 轻仓档 w_light），5 仓上限、现金约束、
      同日先开盘买后收盘卖、按原优先级顺序；持有期 T+1..T+10 全扫。
   输出：v3_t1_t10_trades.csv、v3_weight_grid_t1_t10.csv
"""
import sqlite3, math, time, sys
import numpy as np
import pandas as pd
from collections import defaultdict
import multiprocessing as mp

FEE = 0.127
DB = '/workspace/QuantDeskV3/data/quant.db'
OUT_TRADES = '/workspace/QuantDeskV3/v3_t1_t10_trades.csv'
OUT_GRID = '/workspace/QuantDeskV3/v3_weight_grid_t1_t10.csv'

# ---------------- 1. 计算 T+1..T+10 收益 ----------------
def build_returns():
    db = sqlite3.connect(DB); db.row_factory = sqlite3.Row
    dates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') and date>='2019-12-01' order by date")]
    pos = {d: i for i, d in enumerate(dates)}
    ND = len(dates)
    t = pd.read_csv('/workspace/QuantDeskV3/backtest_auction_2020_trades_withbench.csv', dtype={'code': str})
    t['code'] = t['code'].str.zfill(6)
    t['buy_date'] = t['buy_date'].astype(str).str[:10]
    codes = sorted(set(t.code))
    px = {}
    for code in codes:
        rows = db.execute("select date,open,close from kline where code=? and date>='2019-12-01' order by date", (code,)).fetchall()
        px[code] = {str(r['date'])[:10]: (float(r['open']) if r['open'] else 0.0,
                                          float(r['close']) if r['close'] else 0.0) for r in rows}
    db.close()
    for h in range(1, 11):
        vals = []
        for code, bd in zip(t.code.values, t.buy_date.values):
            i = pos.get(bd); m = px.get(code, {})
            if i is None or i + h >= ND or bd not in m:
                vals.append(np.nan); continue
            o = m[bd][0]; d2 = dates[i + h]
            c = m.get(d2, (0.0, 0.0))[1]
            vals.append(round((c / o - 1) * 100, 2) if o > 0 and c > 0 else np.nan)
        t['r%d' % h] = vals
    # 与已存的 r1 / r5 口径核对
    for h in (1, 5):
        old = t['r%d' % h].values.astype(float); new = t['r%d' % h].values.astype(float)
        # 注意：t 里已有 r1/r5，这里覆写了；单独再读旧列核对
    old = pd.read_csv('/workspace/QuantDeskV3/backtest_auction_2020_trades_withbench.csv', dtype={'code': str})
    for h in (1, 5):
        a = old['r%d' % h].values.astype(float); b = t['r%d' % h].values.astype(float)
        m = np.isfinite(a) & np.isfinite(b)
        print(f'[check] r{h}: finite both={m.sum()} maxabsdiff={np.abs(a[m]-b[m]).max():.3f} '
              f'old_only={(np.isfinite(a) & ~np.isfinite(b)).sum()} new_only={(~np.isfinite(a) & np.isfinite(b)).sum()}')
    t.to_csv(OUT_TRADES, index=False)
    print('trades saved', t.shape, 'r1..r10 nan:', {h: int(t['r%d' % h].isna().sum()) for h in range(1, 11)})
    return t, dates, pos


# ---------------- 2. 权重网格 ----------------
G_EV = {}
G_ND = 0
G_H = 1


def _sim(wf, wl):
    a = wf / 100.0; b = wl / 100.0
    cash = 1.0; eqv = 1.0; posl = []
    eqs = np.empty(G_ND + 1); eqs[0] = 1.0
    peak = 1.0; mdd = 0.0; n = 0
    ev = G_EV; nd = G_ND; h = G_H
    for j in range(nd):
        for isfull, ret in ev.get(j, ()):
            if len(posl) >= 5:
                break
            w = a if isfull else b
            alloc = eqv * w
            if alloc > cash:
                alloc = cash
            if alloc <= 1e-9:
                continue
            posl.append((j + h, alloc, ret))
            cash -= alloc
            n += 1
        k = 0
        while k < len(posl):
            if posl[k][0] <= j:
                cash += posl[k][1] * (1 + posl[k][2] / 100.0)
                posl.pop(k)
            else:
                k += 1
        mv = 0.0
        for ex, alloc, ret in posl:
            fr = (j - (ex - h) + 0.5) / h
            if fr > 1.0: fr = 1.0
            mv += alloc * (1 + ret / 100.0 * fr)
        eqv = cash + mv
        eqs[j + 1] = eqv
        if eqv > peak: peak = eqv
        dd = eqv / peak - 1
        if dd < mdd: mdd = dd
    final = eqs[-1]
    cagr = final ** (252.0 / nd) - 1
    r = np.diff(eqs) / eqs[:-1]
    sd = r.std(ddof=1)
    sharpe = (r.mean() / sd * math.sqrt(252)) if sd > 0 else np.nan
    calmar = cagr / abs(mdd) if mdd < 0 else np.nan
    return final, cagr, mdd, sharpe, calmar, n


def _worker(wf):
    out = []
    for wl in range(0, 101):
        if wf == 0 and wl == 0:
            continue
        fe, cg, md, sh, cal, n = _sim(wf, wl)
        out.append((G_H, wf, wl, round((fe - 1) * 100, 1), round(cg * 100, 2), round(md * 100, 2),
                    round(sh, 2) if np.isfinite(sh) else None,
                    round(cal, 2) if np.isfinite(cal) else None, n))
    return out


def grid_one(h, t, ND, pos):
    global G_EV, G_ND, G_H
    t2 = t.copy()
    t2['bi'] = t2.buy_date.map(pos)
    t2 = t2.dropna(subset=['bi']).copy()
    t2['bi'] = t2['bi'].astype(int)
    t2['ord'] = range(len(t2))
    tr = t2.dropna(subset=['r%d' % h]).sort_values(['bi', 'ord'])
    ev = {}
    for row in tr.itertuples(index=False):
        ev.setdefault(int(row.bi), []).append((row.level == '满仓猛干', float(getattr(row, 'r%d' % h)) - FEE))
    G_EV, G_ND, G_H = ev, ND, h
    with mp.Pool(5) as pool:
        res = pool.map(_worker, range(0, 101))
    rows = [r for lst in res for r in lst]
    return pd.DataFrame(rows, columns=['h', 'wf', 'wl', 'total', 'cagr', 'mdd', 'sharpe', 'calmar', 'taken'])


if __name__ == '__main__':
    t0 = time.time()
    t, dates, pos = build_returns()
    ND = len(dates)
    allparts = []
    for h in range(1, 11):
        df = grid_one(h, t, ND, pos)
        allparts.append(df)
        sub = df[df.mdd >= -20].sort_values('cagr', ascending=False)
        best20 = sub.iloc[0] if len(sub) else None
        best = df.sort_values('cagr', ascending=False).iloc[0]
        print(f"T+{h}: done sec={time.time()-t0:.0f} 全网格年化最高 {int(best.wf)}/{int(best.wl)} → {best.cagr:+.2f}% MDD{best.mdd:.1f}% | "
              f"MDD≤20%最高 {int(best20.wf) if best20 is not None else '-'}/{int(best20.wl) if best20 is not None else '-'} → "
              f"{best20.cagr if best20 is not None else float('nan'):+.2f}% MDD{best20.mdd if best20 is not None else float('nan'):.1f}%", flush=True)
    full = pd.concat(allparts, ignore_index=True)
    full.to_csv(OUT_GRID, index=False)
    print('saved grid', full.shape, OUT_GRID)
