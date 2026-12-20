# -*- coding: utf-8 -*-
"""entry 研究公共库：数据加载/派生/逐笔统计/组合模拟（只读数据库、只写 entry 目录）。

口径与 `research_opt/data/build_report.md`、`v3_long_eval.py`、`selection/eval_lib.py` 对齐：
- 收益为百分点（%），r_h = 买入日开盘 -> 买入后第 h 个交易日收盘；
- FEE = 0.127 百分点/笔（双边佣金+印花税）；组合逐笔按净收益。
"""
import json
import math
import os
import sqlite3
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA_DIR = os.path.join(ROOT, 'research_opt', 'data')
CAND = os.path.join(DATA_DIR, 'candidates.csv.gz')
DB = os.path.join(ROOT, 'data', 'quant.db')
FEE = 0.127

PERIODS = {
    'full': ('2015-01-01', '2026-12-31'),
    '2015_2019': ('2015-01-01', '2019-12-31'),
    '2020_2026': ('2020-01-01', '2026-12-31'),
    'train_2015_2021': ('2015-01-01', '2021-12-31'),
    'oos_2022_2026': ('2022-01-01', '2026-12-31'),
    '2024_2026': ('2024-01-01', '2026-12-31'),
}


# ----------------------------------------------------------------------------- data
def load_base(force=False):
    """加载候选数据并缓存为 entry/cache_base.pkl（仅 entry 目录可写）。"""
    cache = os.path.join(HERE, 'cache_base.pkl')
    if os.path.exists(cache) and not force:
        return pd.read_pickle(cache)
    sys.path.insert(0, DATA_DIR)
    from load_helper import load_candidates
    df = load_candidates(CAND)
    # 紧凑化：字符串类别/重复列
    df.to_pickle(cache)
    return df


def calendar():
    """全市场交易日历（2014-01-01 起，60/00 主板），与 eval_lib.calendar 同口径；缓存到 entry/calendar.json。"""
    cache = os.path.join(HERE, 'calendar.json')
    if os.path.exists(cache):
        with open(cache, 'r', encoding='utf-8') as f:
            return json.load(f)
    db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    dates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2014-01-01' order by date")]
    db.close()
    with open(cache, 'w', encoding='utf-8') as f:
        json.dump(dates, f)
    return dates


def ret_of(numer_col, factor):
    """入场价 = b_open*factor、卖出价 = b_open*(1+numer_col/100) 的收益 %。"""
    return ((1.0 + numer_col / 100.0) / factor - 1.0) * 100.0


def derive(df):
    """派生池标记、组内排名、替代买入时点/限价单收益、竞价特征。"""
    df = df.copy()
    dates = calendar()
    pos = {d: i for i, d in enumerate(dates)}
    df['bi'] = df['buy_date'].map(pos).astype('Int64')
    df['ord'] = np.arange(len(df), dtype=int)
    b = df['b_open'].astype(float)
    # ---- 池标记
    F = ((df['vol_ratio'] >= 2) & (df['pos_in_60d'] <= 0.9) & (df['amt_pct'] >= 50)).fillna(False).astype(bool)
    ap = df['auction_verdict'].isin(['出手', '谨慎出手']).fillna(False).astype(bool)
    top = df['in_top10'].fillna(False).astype(bool)
    df['F'] = F
    df['ap'] = ap
    df['top'] = top
    inzone = df['in_buy_zone'].fillna(False).astype(bool)
    df['inzone'] = inzone
    bt = df['buy_tradable'].fillna(False).astype(bool)
    df['bt'] = bt
    # ---- 组内排名（buy_date 内，行序 = sig_date, pick_rank）
    for nm, mask in [
        ('top10F', top & F),
        ('F', F),
        ('top10', top),
        ('top10Fap', top & F & ap),
        ('Fap', F & ap),
        ('top10ap', top & ap),
        ('ap', ap),
    ]:
        rk = pd.Series(np.nan, index=df.index, dtype=float)
        rk[mask] = df[mask].groupby('buy_date', sort=False).cumcount().to_numpy() + 1
        df['rk_' + nm] = rk
    # ---- 现有规则等价式：in_buy_zone & gap>0 & zone_pos>=0.5
    df['rule_now'] = inzone & (df['gap_pct'] > 0) & (df['zone_pos'] >= 0.5)
    # ---- 替代买入时点（卖出均为 buy_date+3 收盘，与基准同一卖出日）
    df['e_close3'] = ret_of(df['r3'], 1.0 + df['r0'] / 100.0)      # T+1 收盘买 -> buy+3 收盘
    df['e_open2'] = ret_of(df['r3'], 1.0 + df['o1'] / 100.0)       # T+2 开盘买 -> buy+3 收盘
    df['e_open3'] = ret_of(df['r4'], 1.0 + df['o2'] / 100.0)       # T+3 开盘买 -> buy+4 收盘
    df['e_close5'] = ret_of(df['r5'], 1.0 + df['r0'] / 100.0)      # T+1 收盘买 -> buy+5 收盘
    df['e_open2_5'] = ret_of(df['r5'], 1.0 + df['o1'] / 100.0)     # T+2 开盘买 -> buy+5 收盘
    df['o_next1'] = df['o1']                                       # T+2 开盘相对 b_open 收益 %
    # ---- 限价单（T+1 当日有效，未成交=NaN；成交价=min(open, limit)）
    low = df['b_low'].astype(float)
    for d in (0.3, 0.5, 1.0, 1.5, 2.0):
        L = b * (1.0 - d / 100.0)
        fill = (low <= L + 1e-9) & bt
        fac = np.where(fill, 1.0 - d / 100.0, np.nan)
        tag = ('%g' % d).replace('.', 'p')
        df['lim%s_ret' % tag] = ret_of(df['r3'], pd.Series(fac, index=df.index))
        df['lim%s_fill' % tag] = fill
    # 限价 = T 日收盘 prev_close
    fac = np.minimum(1.0, df['prev_close'] / b)
    fill = (low <= df['prev_close'] + 1e-9) & bt
    df['limPC_ret'] = ret_of(df['r3'], fac.where(fill))
    df['limPC_fill'] = fill
    df['limPC_fac'] = fac
    # 限价 = buy_lo
    fac = np.minimum(1.0, df['buy_lo'] / b)
    fill = (low <= df['buy_lo'] + 1e-9) & bt
    df['limBL_ret'] = ret_of(df['r3'], fac.where(fill))
    df['limBL_fill'] = fill
    df['limBL_fac'] = fac
    # 限价 = buy_lo*1.01（回踩到买区下沿附近）
    L = df['buy_lo'] * 1.01
    fac = np.minimum(1.0, L / b)
    fill = (low <= L + 1e-9) & bt
    df['limBL1_ret'] = ret_of(df['r3'], fac.where(fill))
    df['limBL1_fill'] = fill
    # 限价 = open*(1-d) 但 GTC 到 T+2 收盘前（buy+1/buy+2 的 low 用 mae 累计最低价推算）
    for d in (0.5, 1.0, 1.5, 2.0):
        tag = ('%g' % d).replace('.', 'p')
        r = df['b_open'] * (1.0 - d / 100.0)
        low1 = df['b_open'] * (1.0 + df['mae1'] / 100.0)
        low2 = df['b_open'] * (1.0 + df['mae2'] / 100.0)
        fill0 = df['lim%s_fill' % tag]
        fill1 = (~fill0) & (low1 <= r + 1e-9)
        fill2 = (~fill0) & (~fill1) & (low2 <= r + 1e-9)
        fill = (fill0 | fill1 | fill2) & bt
        fac = np.where(fill, 1.0 - d / 100.0, np.nan)
        df['gtc%s_ret' % tag] = ret_of(df['r3'], pd.Series(fac, index=df.index))
        df['gtc%s_fill' % tag] = fill
        df['gtc%s_day' % tag] = np.where(fill0, 0, np.where(fill1, 1, np.where(fill2, 2, np.nan)))
    # ---- 竞价/开盘特征（全部 T+1 9:25 可见）
    df['fill_now'] = b
    df['zone_pos_raw'] = df['zone_pos']
    df['zp_clip'] = df['zone_pos'].clip(lower=0.0, upper=1.0)
    df['open_ma5'] = (b / df['ma5'].astype(float) - 1.0) * 100.0
    df['open_ma10'] = (b / df['ma10'].astype(float) - 1.0) * 100.0
    df['open_ma20'] = (b / df['ma20'].astype(float) - 1.0) * 100.0
    df['open_t_high'] = (b / df['high'].astype(float) - 1.0) * 100.0
    df['open_t_low'] = (b / df['low'].astype(float) - 1.0) * 100.0
    df['gap_over_atr'] = df['gap_pct'] / df['atr_pct'].astype(float).replace(0, np.nan)
    df['open_vs_bl'] = (b / df['buy_lo'].astype(float) - 1.0) * 100.0
    df['gap_minus_pctchg'] = df['gap_pct'] - df['pct_chg'].astype(float)
    df['full'] = (df['level'] == '满仓猛干')
    df['amt_wan'] = df['amount'].astype(float) / 1e4  # 仅占位
    return df


def load(force=False):
    """加载并派生（缓存 entry/cache_derived.pkl）。"""
    cache = os.path.join(HERE, 'cache_derived.pkl')
    if os.path.exists(cache) and not force:
        return pd.read_pickle(cache)
    df = derive(load_base(force=force))
    df.to_pickle(cache)
    return df


# ----------------------------------------------------------------------------- stats
def _clean(x):
    a = pd.to_numeric(pd.Series(x), errors='coerce').dropna().to_numpy(dtype=float)
    return a


def tstats(x, fee=0.0):
    """逐笔统计：x 为毛收益 % 序列；fee 为百分点/笔。t 为均值 t 值。"""
    a = _clean(x)
    if fee:
        a = a - fee
    n = len(a)
    if n == 0:
        return dict(n=0, win=np.nan, mean=np.nan, median=np.nan, pl=np.nan, pf=np.nan,
                    t=np.nan, avgwin=np.nan, avgloss=np.nan, std=np.nan, sum=np.nan)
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
        pl=round(float(w.mean() / abs(l.mean())), 2) if len(w) and len(l) and l.mean() != 0 else None,
        pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
        std=round(float(sd), 2) if n > 1 else None,
        t=round(float(a.mean() / (sd / math.sqrt(n))), 2) if n > 1 and sd > 0 else None,
        sum=round(float(a.sum()), 2),
    )


def boot_mean_ci(x, fee=0.0, n_boot=2000, seed=42):
    """均值的 bootstrap 95% 置信区间（按笔重抽样）。"""
    a = _clean(x) - fee
    n = len(a)
    if n < 2:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    m = a[idx].mean(axis=1)
    return (round(float(np.percentile(m, 2.5)), 3), round(float(np.percentile(m, 97.5)), 3))


def period_mask(df, p):
    s, e = PERIODS[p]
    return (df['sig_date'] >= s) & (df['sig_date'] <= e)


# ----------------------------------------------------------------------------- portfolio
_CAL = None
_POS = None


def _cal():
    global _CAL, _POS
    if _CAL is None:
        _CAL = calendar()
        _POS = {d: i for i, d in enumerate(_CAL)}
    return _CAL, _POS


def portfolio(sub, ret_col='r3', h=3, fee=FEE, start='2015-01-01', end='2026-12-31',
              wf=50.0, wl=50.0, slots=5, order_cols=('bi', 'ord'), period_end_liq=True):
    """复刻 eval_lib.portfolio / v3_long_eval.portfolio 的简化组合。

    - 每日最多按 order_cols 顺序开仓，仓位 = 权益*wf/wl%（满仓/轻仓），最多 slots 个持仓；
    - 持有 h 个交易日后按 ret_col 结算（收益已含费或在此扣 fee）；
    - 持仓期间按线性进度 mark-to-market；收益 % 为整段持有收益。
    sub 需含 `bi`(buy_date 在日历中的位置)、`level`、`ord`、`sig_date` 与 ret_col。
    """
    dates, pos = _cal()
    tr = sub.dropna(subset=[ret_col, 'bi']).copy()
    tr['bi'] = tr['bi'].astype(int)
    tr = tr.sort_values(list(order_cols))
    si = pos[start] if start in pos else int(np.searchsorted(dates, start))
    ei = pos[end] if end in pos else int(np.searchsorted(dates, end, side='right') - 1)
    ev = {}
    for row in tr.itertuples(index=False):
        b = int(row.bi)
        if b < si or b > ei:
            continue
        isf = (row.level == '满仓猛干')
        ev.setdefault(b, []).append((isf, float(getattr(row, ret_col)) - fee))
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
        exposures.append(1 - cash / eqv if eqv > 0 else 0)
    eq = eqs / eqs[0]
    rr = np.diff(eq) / eq[:-1]
    n_days = len(eq) - 1
    cagr = eq[-1] ** (252.0 / n_days) - 1 if n_days > 0 and eq[-1] > 0 else np.nan
    sd = rr.std(ddof=1)
    sharpe = rr.mean() / sd * math.sqrt(252) if sd > 0 else np.nan
    pk = 1.0
    mdd = 0.0
    for x in eq:
        pk = max(pk, x)
        mdd = min(mdd, x / pk - 1)
    s = np.array(taken)
    w = s[s > 0]
    l = s[s <= 0]
    return dict(
        final=round(float(eq[-1]) * 100, 1),
        cagr=round(float(cagr) * 100, 2) if np.isfinite(cagr) else None,
        mdd=round(float(mdd) * 100, 2),
        sharpe=round(float(sharpe), 2) if np.isfinite(sharpe) else None,
        calmar=round(float(cagr / abs(mdd)), 2) if mdd < 0 and np.isfinite(cagr) else None,
        n=int(len(s)),
        win=round(float((s > 0).mean() * 100), 1) if len(s) else None,
        mean=round(float(s.mean()), 2) if len(s) else None,
        pl=round(float(w.mean() / abs(l.mean())), 2) if len(l) and len(w) else None,
        pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
        avg_expo=round(float(np.mean(exposures)) * 100, 1) if exposures else None,
        mean_expo=round(float(np.mean(exposures)) * 100, 1) if exposures else None,
    )


def portfolio_yearly(sub, ret_col='r3', h=3, fee=FEE, **kw):
    """按自然年切分窗口，逐段起算新组合（每段独立 1.0 本金）。"""
    out = {}
    for y in range(2015, 2027):
        s = max('2015-01-01', '%d-01-01' % y)
        e = '%d-12-31' % y
        ss = sub[(sub['sig_date'] >= s) & (sub['sig_date'] <= e)]
        if len(ss) == 0:
            continue
        out[str(y)] = portfolio(ss, ret_col=ret_col, h=h, fee=fee, start=s, end=e, **kw)
    return out


def fmt_pct(x, nd=2):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return '—'
    return ('%.' + str(nd) + 'f%%') % x
