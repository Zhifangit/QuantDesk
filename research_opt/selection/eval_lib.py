# -*- coding: utf-8 -*-
"""公共评估函数：逐笔统计、简化组合（复用 v3_long_eval.portfolio 逻辑，支持任意起止窗口）。"""
import math
import os
import sqlite3
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DB = os.path.join(ROOT, 'data', 'quant.db')
FEE = 0.127

PERIODS = {
    'full': ('2015-01-01', '2026-12-31'),
    '2015_2019': ('2015-01-01', '2019-12-31'),
    '2020_2026': ('2020-01-01', '2026-12-31'),
    'train_2015_2021': ('2015-01-01', '2021-12-31'),
    'oos_2022_2026': ('2022-01-01', '2026-12-31'),
    'train_2015_2020': ('2015-01-01', '2020-12-31'),
    'oos_2021_2026': ('2021-01-01', '2026-12-31'),
    '2024_2026': ('2024-01-01', '2026-12-31'),
    '2020_2021': ('2020-01-01', '2021-12-31'),
    '2022_2023': ('2022-01-01', '2023-12-31'),
}

_DATES = None
_POS = None


def calendar():
    global _DATES, _POS
    if _DATES is None:
        db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
        _DATES = [str(r[0])[:10] for r in db.execute(
            "select distinct date from kline where (code like '60%' or code like '00%') "
            "and date>='2014-01-01' order by date")]
        db.close()
        _POS = {d: i for i, d in enumerate(_DATES)}
    return _DATES, _POS


def load(extra_csv=None):
    t = pd.read_csv(os.path.join(HERE, 'trades_features_full.csv'), dtype={'code': str})
    t['code'] = t['code'].str.zfill(6)
    t['sig_date'] = t['sig_date'].astype(str).str[:10]
    t['buy_date'] = t['buy_date'].astype(str).str[:10]
    # 基准三道过滤（与 v3_long_eval.py 完全一致）
    t['base'] = ((t.vr >= 2) & (t.pos60 <= 0.9) & (t.amt_pct >= 50)).fillna(False)
    t['rk_base'] = np.nan
    m = t['base']
    t.loc[m, 'rk_base'] = t[m].groupby('buy_date').cumcount().values + 1
    t['rk_base'] = t['rk_base'].astype(float)
    # 净收益
    for h in range(1, 11):
        t['net_r%d' % h] = t['r%d' % h] - FEE
    return t


def _arr(s):
    return np.asarray(pd.Series(s).dropna().values, dtype=float)


def trade_stats(s):
    """s: 净收益% 序列。返回 dict。"""
    a = _arr(s)
    n = len(a)
    if n == 0:
        return dict(n=0)
    w = a[a > 0]
    l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    d = dict(
        n=int(n),
        win=round(float((a > 0).mean() * 100), 1),
        mean=round(float(a.mean()), 3),
        median=round(float(np.median(a)), 3),
        avgwin=round(float(w.mean()), 3) if len(w) else None,
        avgloss=round(float(l.mean()), 3) if len(l) else None,
        pl=round(float(w.mean() / abs(l.mean())), 2) if len(l) and len(w) else None,
        pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
        sum=round(float(a.sum()), 1),
        std=round(float(sd), 2) if n > 1 else None,
        tstat=round(float(a.mean() / (sd / math.sqrt(n))), 2) if n > 1 and sd > 0 else None,
    )
    return d


def in_period(df, p):
    s, e = PERIODS[p]
    return (df.sig_date >= s) & (df.sig_date <= e)


def period_stats(df, cols=('net_r3', 'net_r2'), periods=None):
    periods = periods or list(PERIODS.keys())
    out = {}
    for p in periods:
        m = in_period(df, p)
        out[p] = {c: trade_stats(df.loc[m, c]) for c in cols}
    return out


def _stats_compact(s):
    a = _arr(s)
    n = len(a)
    if n == 0:
        return dict(n=0)
    w = a[a > 0]; l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    return dict(n=int(n), win=round(float((a > 0).mean() * 100), 1),
                mean=round(float(a.mean()), 2), median=round(float(np.median(a)), 2),
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(l) and len(w) else None,
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
                t=round(float(a.mean() / (sd / math.sqrt(n))), 2) if n > 1 and sd > 0 else None)


def portfolio(sub, start='2015-01-05', end='2026-12-18', h=3, wf=50, wl=50, slots=5, fee=FEE,
              col=None):
    """简化组合：T 日收盘信号→T+1 开盘买→T+1+h 收盘卖；每仓 wf/wl% 权益，最多 slots 仓。
    与 v3_long_eval.portfolio 同一逻辑，仅支持窗口起止与自定义收益列。"""
    dates, pos = calendar()
    col = col or ('net_r%d' % h)
    tr = sub.dropna(subset=[col]).sort_values(['bi', 'ord'])
    si = pos[start] if start in pos else int(np.searchsorted(dates, start))
    ei = pos[end] if end in pos else int(np.searchsorted(dates, end, side='right') - 1)
    ev = {}
    for row in tr.itertuples(index=False):
        b = int(row.bi)
        if b < si or b > ei:
            continue
        isf = (row.level == '满仓猛干')
        ev.setdefault(b, []).append((isf, float(getattr(row, col))))
    a = wf / 100.0; b_ = wl / 100.0
    cash = 1.0; eqv = 1.0; posl = []; eqs = np.empty(ei - si + 2); eqs[0] = 1.0
    taken = []
    for j in range(si, ei + 1):
        for isf, ret in ev.get(j, ()):
            if len(posl) >= slots:
                break
            alloc = min(eqv * (a if isf else b_), cash)
            if alloc <= 1e-9:
                continue
            posl.append((j + h, alloc, ret)); cash -= alloc; taken.append(ret)
        k = 0
        while k < len(posl):
            if posl[k][0] <= j:
                cash += posl[k][1] * (1 + posl[k][2] / 100.0); posl.pop(k)
            else:
                k += 1
        mv = sum(al * (1 + ret / 100.0 * min(1.0, (j - (ex - h) + 0.5) / h))
                 for ex, al, ret in posl)
        eqv = cash + mv
        eqs[j - si + 1] = eqv
    eq = eqs / eqs[0]
    rr = np.diff(eq) / eq[:-1]
    n_days = len(eq) - 1
    cagr = eq[-1] ** (252.0 / n_days) - 1 if n_days > 0 else np.nan
    sd = rr.std(ddof=1)
    sharpe = rr.mean() / sd * math.sqrt(252) if sd > 0 else np.nan
    pk = 1.0; mdd = 0.0
    for x in eq:
        pk = max(pk, x); mdd = min(mdd, x / pk - 1)
    # 逐年
    idx = dates[si:ei + 1]
    ys = pd.Series(eq[1:], index=idx)
    yearly = {}
    prev = 1.0
    for yy in sorted(set(d[:4] for d in idx)):
        sy = ys[ys.index.str[:4] == yy]
        if len(sy):
            yearly[yy] = round((sy.iloc[-1] / prev - 1) * 100, 1); prev = sy.iloc[-1]
    s = np.array(taken)
    w = s[s > 0]; l = s[s <= 0]
    return dict(final=round(float(eq[-1]) * 100, 1),
                cagr=round(float(cagr) * 100, 2),
                mdd=round(float(mdd) * 100, 2),
                sharpe=round(float(sharpe), 2) if np.isfinite(sharpe) else None,
                calmar=round(float(cagr / abs(mdd)) if mdd < 0 else np.nan, 2),
                n=int(len(s)),
                win=round(float((s > 0).mean() * 100), 1) if len(s) else None,
                mean=round(float(s.mean()), 2) if len(s) else None,
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(l) and len(w) else None,
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
                yearly=yearly)


def yoy(df, col='net_r3'):
    rows = []
    for y in sorted(df.sig_date.str[:4].unique()):
        a = _arr(df.loc[df.sig_date.str[:4] == y, col])
        if len(a) == 0:
            continue
        rows.append(dict(year=y, n=len(a), win=round(float((a > 0).mean() * 100), 1),
                         mean=round(float(a.mean()), 2), median=round(float(np.median(a)), 2),
                         sum=round(float(a.sum()), 1)))
    return pd.DataFrame(rows)
