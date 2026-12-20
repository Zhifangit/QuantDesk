# -*- coding: utf-8 -*-
"""全候选池研究公共库（只读数据；只写 research_opt/fullpool 下文件）。

口径：
- 候选池 = research_opt/data/candidates.csv.gz（190,301 行，全部 T 日收盘后的可买档候选）。
- 排序 pick_rank = 同日 (满仓猛干优先, score 降序, code 升序)。
- 竞价通过 A = auction_verdict in {出手, 谨慎出手}。
- 三道过滤 F = vol_ratio>=2 & pos_in_60d<=0.9 & amt_pct>=50。
- 净收益 net_r3 = r3 - 0.127（单边合计费率 %，与 v3_long_eval / eval_lib 一致）。
- 组合：50/50 资金比例（满仓 50% 权益、轻仓 50% 权益），最多 5 槽，T+1 开盘买、T+1+h 收盘卖，
  先买后卖，线性盯市；与 research_opt/lead/portfolio_lab.py 及 selection/eval_lib.py 完全同逻辑。
"""
import math
import os
import sqlite3
import sys
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings('ignore', category=pd.errors.PerformanceWarning)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(ROOT, 'research_opt', 'data', 'candidates.csv.gz')
DB = os.path.join(ROOT, 'data', 'quant.db')
OUT = HERE
FEE = 0.127

PERIODS = {
    'full': ('2015-01-01', '2026-12-31'),
    'train_2015_2021': ('2015-01-01', '2021-12-31'),
    'oos_2022_2026': ('2022-01-01', '2026-12-31'),
    '2015_2019': ('2015-01-01', '2019-12-31'),
    '2020_2026': ('2020-01-01', '2026-12-31'),
    '2024_2026': ('2024-01-01', '2026-12-31'),
    '2020_2021': ('2020-01-01', '2021-12-31'),
    '2022_2023': ('2022-01-01', '2023-12-31'),
}
PORT_PERIODS = ['full', 'train_2015_2021', 'oos_2022_2026', '2015_2019', '2020_2026', '2024_2026']

_CAL = None


def calendar():
    global _CAL
    if _CAL is None:
        db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
        db.execute('PRAGMA query_only=ON')
        dates = [str(r[0])[:10] for r in db.execute(
            "select distinct date from kline where (code like '60%' or code like '00%') "
            "and date>='2014-01-01' order by date")]
        db.close()
        _CAL = (dates, {d: i for i, d in enumerate(dates)})
    return _CAL


def load():
    """读候选池、补 hs_vol20（emo_daily.hs300 T 日年化 20 日波动率）与交易日索引 bi。"""
    df = pd.read_csv(DATA, dtype={'code': str}, low_memory=False)
    df['code'] = df['code'].str.zfill(6)
    for c in ['sig_date', 'buy_date']:
        df[c] = df[c].astype(str).str[:10]
    # 布尔列在 CSV 里是 True/False 字符串
    for c in ['in_top10', 'overheat', 'ma_bull', 'hist_expand', 'macd_golden', 'big_day_20',
              'hi20_fresh_live', 'near_hi20', 'hs_up_ma20', 'hs_up_ma60', 'in_buy_zone',
              'buy_tradable', 'susp_after_buy']:
        if c in df.columns and df[c].dtype == object:
            df[c] = df[c].map({'True': True, 'False': False, True: True, False: False}).astype(bool)
    # hs_vol20 from emo_daily (与 selection/build_features.py 同公式)
    db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    db.execute('PRAGMA query_only=ON')
    emo = pd.read_sql_query('select date, hs300 from emo_daily order by date', db)
    db.close()
    emo['date'] = emo['date'].astype(str).str[:10]
    emo['hs300'] = pd.to_numeric(emo['hs300'], errors='coerce')
    ret = emo['hs300'] / emo['hs300'].shift(1) - 1
    emo['hs_vol20'] = ret.rolling(20).std() * np.sqrt(252) * 100
    emo['hs_vol20_chk'] = emo['hs300']
    m = emo.set_index('date')[['hs_vol20']]
    df = df.merge(m, left_on='sig_date', right_index=True, how='left', validate='many_to_one')
    # 核对 hs300 列对齐（防日期错位）
    chk = df[['sig_date', 'hs300']].drop_duplicates('sig_date').merge(
        emo[['date', 'hs300']], left_on='sig_date', right_on='date', how='left', suffixes=('', '_emo'))
    bad = int((chk['hs300'].astype(float) - chk['hs300_emo'].astype(float)).abs().gt(1e-6).sum())
    if bad:
        raise RuntimeError('hs300 alignment mismatch: %d' % bad)
    dates, pos = calendar()
    df['bi'] = df['buy_date'].map(pos)
    if df['bi'].isna().any():
        raise RuntimeError('buy_date not in calendar: %d' % int(df['bi'].isna().sum()))
    df = df.copy()
    df['bi'] = df['bi'].astype(int)
    df['ord'] = df['pick_rank'].astype(int)
    df['year'] = df['sig_date'].str[:4]
    df['net3'] = df['r3'] - FEE
    df['A'] = df['auction_verdict'].isin(['出手', '谨慎出手'])
    df['F'] = (df['vol_ratio'] >= 2.0) & (df['pos_in_60d'] <= 0.9) & (df['amt_pct'] >= 50.0)
    df['is_full'] = df['level'].eq('满仓猛干')
    return df


# ------------------------------------------------------------------ trade stats
def trade_stats(s):
    """净收益 % 序列的逐笔统计。"""
    a = np.asarray(pd.Series(s).dropna().values, dtype=float)
    n = len(a)
    if n == 0:
        return dict(n=0, win=None, mean=None, median=None, avgwin=None, avgloss=None, pl=None,
                    pf=None, t=None, std=None, sum=None)
    w = a[a > 0]
    l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    return dict(
        n=int(n),
        win=round(float((a > 0).mean() * 100), 1),
        mean=round(float(a.mean()), 3),
        median=round(float(np.median(a)), 3),
        avgwin=round(float(w.mean()), 3) if len(w) else None,
        avgloss=round(float(l.mean()), 3) if len(l) else None,
        pl=round(float(w.mean() / abs(l.mean())), 2) if len(l) and len(w) else None,
        pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
        t=round(float(a.mean() / (sd / math.sqrt(n))), 2) if n > 1 and sd > 0 else None,
        std=round(float(sd), 3) if n > 1 else None,
        sum=round(float(a.sum()), 1),
    )


def period_trade_stats(df, col='net3', periods=None):
    """按 sig_date 区间返回逐笔统计。"""
    periods = periods or list(PERIODS.keys())
    out = {}
    for p in periods:
        s, e = PERIODS[p]
        m = (df['sig_date'] >= s) & (df['sig_date'] <= e)
        out[p] = trade_stats(df.loc[m, col])
    return out


def yearly_trade_stats(df, col='net3'):
    rows = []
    for y in sorted(df['sig_date'].str[:4].unique()):
        a = df.loc[df['sig_date'].str[:4] == y, col]
        st = trade_stats(a)
        st['year'] = y
        rows.append(st)
    return pd.DataFrame(rows)[['year', 'n', 'win', 'mean', 'median', 'pl', 'pf', 't', 'sum']]


# ------------------------------------------------------------------ portfolio
def portfolio(sub, start='2015-01-05', end='2026-12-18', h=3, wf=50, wl=50, slots=5, fee=FEE,
              col=None):
    """简化组合（与 selection/eval_lib.portfolio 完全同逻辑；先买后卖、线性盯市）。

    sub 需含 bi, ord, level, col；col 默认 net_r{h}（已含 fee）；若传 r 列则扣 fee。
    返回 dict(final, cagr, mdd, sharpe, calmar, n, win, mean, pl, pf, yearly, avg_expo)。
    """
    dates, pos = calendar()
    if col is None:
        col = 'net_r%d' % h
        sub = sub.copy()
        sub[col] = sub['r%d' % h] - fee
    tr = sub.dropna(subset=[col, 'bi']).sort_values(['bi', 'ord'])
    si = pos[start] if start in pos else int(np.searchsorted(dates, start))
    ei = pos[end] if end in pos else int(np.searchsorted(dates, end, side='right') - 1)
    ev = {}
    for row in tr.itertuples(index=False):
        b = int(row.bi)
        if b < si or b > ei:
            continue
        isf = (row.level == '满仓猛干')
        ev.setdefault(b, []).append((isf, float(getattr(row, col))))
    a = wf / 100.0
    b_ = wl / 100.0
    cash = 1.0
    eqv = 1.0
    posl = []
    eqs = np.empty(ei - si + 2)
    eqs[0] = 1.0
    taken = []
    exposures = []
    for j in range(si, ei + 1):
        for isf, ret in ev.get(j, ()):
            if len(posl) >= slots:
                break
            alloc = min(eqv * (a if isf else b_), cash)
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
        mv = sum(al * (1 + ret / 100.0 * min(1.0, (j - (ex - h) + 0.5) / h))
                 for ex, al, ret in posl)
        eqv = cash + mv
        eqs[j - si + 1] = eqv
        exposures.append(1 - cash / eqv if eqv > 0 else 0.0)
    eq = eqs / eqs[0]
    rr = np.diff(eq) / eq[:-1]
    n_days = len(eq) - 1
    cagr = eq[-1] ** (252.0 / n_days) - 1 if n_days > 0 else np.nan
    sd = rr.std(ddof=1)
    sharpe = rr.mean() / sd * math.sqrt(252) if sd > 0 else np.nan
    pk = 1.0
    mdd = 0.0
    for x in eq:
        pk = max(pk, x)
        mdd = min(mdd, x / pk - 1)
    idx = dates[si:ei + 1]
    ys = pd.Series(eq[1:], index=idx)
    yearly = {}
    prev = 1.0
    for yy in sorted(set(d[:4] for d in idx)):
        sy = ys[ys.index.str[:4] == yy]
        if len(sy):
            yearly[yy] = round(float((sy.iloc[-1] / prev - 1) * 100), 1)
            prev = sy.iloc[-1]
    s = np.array(taken)
    w = s[s > 0]
    l = s[s <= 0]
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
                avg_expo=round(float(np.mean(exposures)) * 100, 1) if exposures else None,
                yearly=yearly)


def portfolio_periods(sub, h=3, **kw):
    """按 PERIODS 的 sig_date 窗口分别做组合（每段权益重置为 1，窗口起止用区间首尾交易日）。"""
    dates, pos = calendar()
    out = {}
    for p in PORT_PERIODS:
        s, e = PERIODS[p]
        ss = dates[int(np.searchsorted(dates, s))]
        ee = dates[int(np.searchsorted(dates, e, side='right') - 1)]
        part = sub[(sub['sig_date'] >= s) & (sub['sig_date'] <= e)]
        out[p] = portfolio(part, start=ss, end=ee, h=h, **kw)
    return out


def fmt_row(name, st):
    keys = ['n', 'win', 'mean', 'median', 'pl', 'pf', 't']
    return ' | '.join([str(name)] + [str(st.get(k)) for k in keys])


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    df = load()
    print(df.shape, 'hs_vol20 non-null', int(df.hs_vol20.notna().sum()))
    base = df[df.F & df.A & df.in_top10].copy()
    base['rk'] = base.groupby('buy_date').cumcount() + 1
    print('baseline all', trade_stats(base.net3))
    print('baseline rk1', trade_stats(base[base.rk == 1].net3))
    r1 = base[base.rk == 1]
    print('portfolio rk1 full', portfolio_periods(r1)['full'])
    print('portfolio all full', portfolio_periods(base)['full'])
    for p in ['train_2015_2021', 'oos_2022_2026', '2015_2019', '2021_2026' if False else '2024_2026']:
        print(p, {k: portfolio_periods(r1)[p][k] for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'n']})
