# -*- coding: utf-8 -*-
"""v3 过滤版（放量≥2 & 60日位置≤0.9 & 成交额近一年前50%）权重 0~100 细网格（T+5/T+10）。
   验证“满仓档/轻仓档到底谁该给更多钱”。"""
import sqlite3, math, time
import numpy as np, pandas as pd
import multiprocessing as mp

FEE = 0.127
db = sqlite3.connect('/workspace/QuantDeskV3/data/quant.db')
dates = [str(r[0])[:10] for r in db.execute(
    "select distinct date from kline where (code like '60%' or code like '00%') and date>='2019-12-01' order by date")]
pos = {d: i for i, d in enumerate(dates)}; ND = len(dates)
t = pd.read_csv('/workspace/QuantDeskV3/v3_trades_features.csv', dtype={'code': str})
# 过滤条件
t = t[(t.vr >= 2) & (t.pos60 <= 0.9) & (t.amt_pct >= 50)].copy()
t['buy_date'] = t.buy_date.astype(str)
t['bi'] = t.buy_date.map(pos)
t = t.dropna(subset=['bi']).copy(); t['bi'] = t['bi'].astype(int); t['ord'] = range(len(t))
print('filtered trades', len(t), t.level.value_counts().to_dict())

G_EV = {}; G_ND = ND; G_H = 5


def _sim(wf, wl):
    a = wf / 100.0; b = wl / 100.0
    cash = 1.0; eqv = 1.0; posl = []; taken = []
    eqs = np.empty(G_ND + 1); eqs[0] = 1.0
    peak = 1.0; mdd = 0.0; n = 0
    ev = G_EV; nd = G_ND; h = G_H
    for j in range(nd):
        for isfull, ret in ev.get(j, ()):
            if len(posl) >= 5: break
            w = a if isfull else b
            alloc = min(eqv * w, cash)
            if alloc <= 1e-9: continue
            posl.append((j + h, alloc, ret)); cash -= alloc; n += 1; taken.append(ret)
        k = 0
        while k < len(posl):
            if posl[k][0] <= j:
                cash += posl[k][1] * (1 + posl[k][2] / 100.0); posl.pop(k)
            else: k += 1
        mv = 0.0
        for ex, alloc, ret in posl:
            fr = min(1.0, (j - (ex - h) + 0.5) / h)
            mv += alloc * (1 + ret / 100.0 * fr)
        eqv = cash + mv; eqs[j + 1] = eqv
        if eqv > peak: peak = eqv
        dd = eqv / peak - 1
        if dd < mdd: mdd = dd
    final = eqs[-1]
    cagr = final ** (252.0 / nd) - 1
    r = np.diff(eqs) / eqs[:-1]; sd = r.std(ddof=1)
    sharpe = (r.mean() / sd * math.sqrt(252)) if sd > 0 else np.nan
    calmar = cagr / abs(mdd) if mdd < 0 else np.nan
    s = np.array(taken, dtype=float)
    w = s[s > 0]; l = s[s <= 0]
    pl = (w.mean() / abs(l.mean())) if len(w) and len(l) and l.mean() != 0 else np.nan
    pf = (w.sum() / abs(l.sum())) if len(l) and l.sum() != 0 else np.nan
    win = (s > 0).mean() * 100 if len(s) else np.nan
    return final, cagr, mdd, sharpe, calmar, n, win, pl, pf


def _worker(wf):
    out = []
    for wl in range(0, 101):
        if wf == 0 and wl == 0: continue
        fe, cg, md, sh, cal, n, win, pl, pf = _sim(wf, wl)
        out.append((G_H, wf, wl, round((fe - 1) * 100, 1), round(cg * 100, 2), round(md * 100, 2),
                    round(sh, 2) if np.isfinite(sh) else None,
                    round(cal, 2) if np.isfinite(cal) else None, n, round(win, 1) if np.isfinite(win) else None,
                    round(pl, 2) if np.isfinite(pl) else None, round(pf, 2) if np.isfinite(pf) else None))
    return out


if __name__ == '__main__':
    parts = []
    for h in range(1, 11):
        tr = t.dropna(subset=['r%d' % h]).sort_values(['bi', 'ord'])
        ev = {}
        for row in tr.itertuples(index=False):
            ev.setdefault(int(row.bi), []).append((row.level == '满仓猛干', float(getattr(row, 'r%d' % h)) - FEE))
        G_EV = ev; G_H = h
        with mp.Pool(5) as pool:
            res = pool.map(_worker, range(0, 101))
        df = pd.DataFrame([r for lst in res for r in lst],
                          columns=['h', 'wf', 'wl', 'total', 'cagr', 'mdd', 'sharpe', 'calmar', 'taken', 'win', 'pl', 'pf'])
        parts.append(df)
        print(f'\n===== T+{h} =====')
        x = df.sort_values('cagr', ascending=False).iloc[0]
        y = df.sort_values('pl', ascending=False).iloc[0]
        print(f' 年化最高: {int(x.wf)}/{int(x.wl)} 年化{x.cagr:+.1f}% MDD{x.mdd:.1f}% 盈亏比{x.pl} | 盈亏比最高: {int(y.wf)}/{int(y.wl)} PL{y.pl} 年化{y.cagr:+.1f}% MDD{y.mdd:.1f}%')
        for wf, wl in ((20,20),(30,20),(20,30)):
            r = df[(df.wf == wf) & (df.wl == wl)]
            if len(r):
                x = r.iloc[0]
                print(f'  {wf}/{wl}: 年化{x.cagr:+.1f}% MDD{x.mdd:.1f}% 盈亏比{x.pl} PF{x.pf} 胜率{x.win}% 终值{x.total:+.1f}%')
    out = pd.concat(parts, ignore_index=True)
    out.to_csv('/workspace/QuantDeskV3/v3_opt_weight_grid_pl.csv', index=False)
    print('saved')
