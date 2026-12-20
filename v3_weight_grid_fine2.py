# -*- coding: utf-8 -*-
"""V3 竞价确认成交（2307 笔，2020–2026）权重细网格（修正时序：同日先开盘买、后收盘卖）。
   w_full / w_light ∈ 0~100 整数百分比；5 仓上限、现金约束、按原文件顺序（同日优先级）；
   买入 T+1 开盘、T+N 收盘卖、费 0.127%/笔。输出 v3_weight_grid_fine_{1,5}.csv（正确时序）。
"""
import sqlite3, math, time
import numpy as np
import pandas as pd

FEE = 0.127
db = sqlite3.connect('/workspace/QuantDeskV3/data/quant.db'); db.row_factory = sqlite3.Row
dates = [str(r[0])[:10] for r in db.execute(
    "select distinct date from kline where (code like '60%' or code like '00%') and date>='2019-12-01' order by date")]
pos = {d: i for i, d in enumerate(dates)}
ND = len(dates)

t = pd.read_csv('/workspace/QuantDeskV3/backtest_auction_2020_trades_withbench.csv', dtype={'code': str})
t['buy_date'] = t.buy_date.astype(str)
t['bi'] = t.buy_date.map(pos)
t = t.dropna(subset=['bi']).copy()
t['bi'] = t['bi'].astype(int)
t['ord'] = range(len(t))

EV, H = {}, 5


def prep(h):
    tr = t.dropna(subset=['r%d' % h]).sort_values(['bi', 'ord'])
    ev = {}
    for row in tr.itertuples(index=False):
        ev.setdefault(int(row.bi), []).append((row.level == '满仓猛干', float(getattr(row, 'r%d' % h)) - FEE))
    return ev


def sim(wf, wl):
    a = wf / 100.0; b = wl / 100.0
    cash = 1.0; eqv = 1.0; posl = []
    eqs = np.empty(ND + 1); eqs[0] = 1.0
    peak = 1.0; mdd = 0.0; n = 0
    ev = EV; nd = ND; h = H
    for j in range(nd):
        # 1) 开盘买（用上一日收盘的权益规模；当日未到期持仓仍占仓/现金）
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
        # 2) 收盘卖到期
        k = 0
        while k < len(posl):
            if posl[k][0] <= j:
                cash += posl[k][1] * (1 + posl[k][2] / 100.0)
                posl.pop(k)
            else:
                k += 1
        # 3) 盯市
        mv = 0.0
        for ex, alloc, ret in posl:
            fr = (j - (ex - h) + 0.5) / h
            if fr > 1.0:
                fr = 1.0
            mv += alloc * (1 + ret / 100.0 * fr)
        eqv = cash + mv
        eqs[j + 1] = eqv
        if eqv > peak:
            peak = eqv
        dd = eqv / peak - 1
        if dd < mdd:
            mdd = dd
    final = eqs[-1]
    cagr = final ** (252.0 / nd) - 1
    r = np.diff(eqs) / eqs[:-1]
    sd = r.std(ddof=1)
    sharpe = (r.mean() / sd * math.sqrt(252)) if sd > 0 else np.nan
    calmar = cagr / abs(mdd) if mdd < 0 else np.nan
    return final, cagr, mdd, sharpe, calmar, n


def worker(wf):
    out = []
    for wl in range(0, 101):
        if wf == 0 and wl == 0:
            continue
        fe, cg, md, sh, cal, n = sim(wf, wl)
        out.append((wf, wl, round((fe - 1) * 100, 1), round(cg * 100, 2), round(md * 100, 2),
                    round(sh, 2) if np.isfinite(sh) else None,
                    round(cal, 2) if np.isfinite(cal) else None, n))
    return out


if __name__ == '__main__':
    import multiprocessing as mp
    t0 = time.time()
    for h in (1, 5):
        H = h
        EV = prep(h)
        with mp.Pool(5) as pool:
            res = pool.map(worker, range(0, 101))
        rows = [(h,) + r for lst in res for r in lst]
        df = pd.DataFrame(rows, columns=['h', 'wf', 'wl', 'total', 'cagr', 'mdd', 'sharpe', 'calmar', 'taken'])
        df.to_csv('/workspace/QuantDeskV3/v3_weight_grid_fine2_%d.csv' % h, index=False)
        print(f'\n===== T+{h} done rows={len(df)} sec={time.time() - t0:.1f} =====')
        for lim in (10, 15, 20, 25):
            sub = df[df.mdd >= -lim]
            if len(sub):
                x = sub.sort_values('cagr', ascending=False).iloc[0]
                print(f" MDD≤{lim}% 内年化最高: wf={int(x.wf)}% wl={int(x.wl)}% → 年化{x.cagr:+.1f}% MDD{x.mdd:.1f}% 夏普{x.sharpe} 成交{int(x.taken)}")
        x = df.sort_values('cagr', ascending=False).iloc[0]
        print(f" 年化最高: wf={int(x.wf)}% wl={int(x.wl)}% → 年化{x.cagr:+.1f}% MDD{x.mdd:.1f}% 成交{int(x.taken)}")
        x = df.sort_values('calmar', ascending=False).iloc[0]
        print(f" Calmar最高: wf={int(x.wf)}% wl={int(x.wl)}% → 年化{x.cagr:+.1f}% MDD{x.mdd:.1f}% Calmar{x.calmar}")
        x = df.sort_values('sharpe', ascending=False).iloc[0]
        print(f" 夏普最高: wf={int(x.wf)}% wl={int(x.wl)}% → 年化{x.cagr:+.1f}% MDD{x.mdd:.1f}% 夏普{x.sharpe}")
        for wf, wl in ((20, 10), (30, 15), (20, 30), (30, 30), (50, 25), (66, 33), (0, 100), (50, 50)):
            r = df[(df.wf == wf) & (df.wl == wl)]
            if len(r):
                y = r.iloc[0]
                print(f"   {wf}/{wl}: 年化{y.cagr:+.1f}% MDD{y.mdd:.1f}% 夏普{y.sharpe} 成交{int(y.taken)}")
