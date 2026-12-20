# -*- coding: utf-8 -*-
"""QuantDesk 策略研究组 · 仓位 / 资金管理 / 组合层研究引擎。

只读：candidates.csv.gz（候选级数据集）+ quant.db（只读，取交易日历与 emo_daily.hs300）。
不写库、不改生产代码。所有产出写到 research_opt/portfolio/。

口径（与 research_opt/lead/portfolio_lab.py、research_opt/exit/engine.py 对齐）：
  * 买入价 = buy_date 开盘价；卖出 = buy+3 收盘（r3，%）。净收益 = r3 - fee（fee 为双边合计 %）。
  * 每日先按开盘价买入（用上一日收盘权益 eqv 与当前现金），再处理当日收盘退出；**先买后卖**。
    → 退出资金当天不能用于当天开盘的新买入（保守）。
  * 单笔目标权重 w_i 为"上一日收盘权益"的比例；实际分配受现金与槽位约束。
  * 槽位上限 slots：按当日候选顺序（过滤后 rk，即 pick_rank 顺序）先到先得。
  * 现金不足：
      - 'first'：按顺序 alloc_i = min(eqv*w_i, cash)，先到先得，现金用完后面的跳过/缩水；
      - 'split'：对当日进入候选的前 k=min(候选数, 剩余槽位) 只，均分剩余现金（每家最多拿自己的目标额，
                 拿不满的余量继续在其余候选间均分——water-filling）。
  * 盯市：
      - 'lin'（线性插值，旧报告口径）：持仓每日按 net * (j-j0+0.5)/h 线性确认收益，h=3；
      - 'cls'（真实收盘盯市）：持仓每日按 close(j)/b_open-1 盯市（r0/r1/r2），退出日按 r3 确认现金。
  * 闲置现金收益：cash_yield 年化，按交易日 daily compound：cash *= (1 + y/252)（日终对未投入现金计提）。
  * 组合指标：CAGR 按 252 交易日年化；Sharpe = 日收益均值/标准差(ddof=1)*sqrt(252)，rf=0；
    MDD 为子区间内日终权益的峰谷最大回撤；Calmar = CAGR/|MDD|。
  * 子区间指标：从全样本模拟得到的日终权益曲线按日期切片计算（含区间开始前已持有仓位），
    不是把子区间单独重新开仓回测。逐年收益同理。
"""
from __future__ import annotations

import bisect
import math
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(r'C:\QuantDesk')
OUT = BASE / 'research_opt' / 'portfolio'
CAND = BASE / 'research_opt' / 'data' / 'candidates.csv.gz'
DB_URI = 'file:C:/QuantDesk/data/quant.db?mode=ro'
H = 3                       # 固定 T+3 收盘卖出
FEE_DEFAULT = 0.127         # 双边合计 %
START = '2015-01-05'
YEARS = list(range(2015, 2027))

# 期间定义（权益曲线按自然日切片）
PERIODS = [
    ('train_2015_2021', '2015-01-01', '2021-12-31'),
    ('oos_2022_2026', '2022-01-01', '2026-12-31'),
    ('alt_train_2015_2019', '2015-01-01', '2019-12-31'),
    ('alt_oos_2020_2026', '2020-01-01', '2026-12-31'),
    ('recent_2024_2026', '2024-01-01', '2026-12-31'),
]

USECOLS = [
    'sig_date', 'buy_date', 'code', 'level', 'score', 'atr_pct', 'risk_pct', 'ret60',
    'vol_ratio', 'pos_in_60d', 'amt_pct', 'auction_verdict', 'in_top10', 'pick_rank',
    'r0', 'r1', 'r2', 'r3', 'o1', 'o2', 'o3', 'mfe3', 'mae3', 'gap_pct', 'zone_pos',
    'hs300', 'hs_ma20', 'hs_ma60', 'hs_ret5', 'hs_ret20', 'hs_up_ma20', 'hs_up_ma60',
    'zbr', 'zbr_pct', 'temp', 'mkt_adj',
]


# --------------------------------------------------------------------------- data
def load_market():
    """读交易日历（与 lead 的 portfolio_lab 相同：2014-01-01 起 60/00 主板交易日）+ emo_daily.hs300 衍生特征。"""
    con = sqlite3.connect(DB_URI, uri=True)
    dates = [str(r[0])[:10] for r in con.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2014-01-01' order by date")]
    emo = pd.read_sql_query('select date, hs300 from emo_daily order by date', con)
    con.close()
    emo['date'] = emo['date'].astype(str).str[:10]
    # hs_vol20：emo_daily.hs300 日收益 20 日滚动 std × sqrt(252) × 100（T 日收盘可得）
    emo['hs_dret_calc'] = emo['hs300'].pct_change() * 100.0
    emo['hs_vol20'] = emo['hs300'].pct_change().rolling(20, min_periods=20).std() * math.sqrt(252) * 100.0
    return dates, emo[['date', 'hs_vol20']].copy()


def load_candidates():
    df = pd.read_csv(CAND, usecols=USECOLS, low_memory=False)
    df['code'] = df['code'].astype(str).str.zfill(6)
    df['in_top10'] = df['in_top10'].astype(str).isin(['True', 'true', '1'])
    for c in ('hs_up_ma20', 'hs_up_ma60'):
        df[c] = df[c].map({'True': True, 'False': False, True: True, False: False}).astype('float64')
    df = df.sort_values(['sig_date', 'pick_rank'], kind='mergesort').reset_index(drop=True)
    return df


def build_signals(dates=None, emo=None):
    """构造信号集。

    F：in_top10 & auction_verdict in (出手,谨慎出手) & vol_ratio>=2 & pos_in_60d<=0.9 & amt_pct>=50
       → 357 笔（305 个买入日）；rk 按 buy_date 内 pick_rank 顺序 1..n。
    R：F & ret60<=20 → 283 笔；rk=1 为 243 笔（推荐信号集）。
    返回 dict(F=..., R=...)，每行含 bi（buy_date 交易日序）、ret=r3、r0/r1/r2、市场特征。
    """
    if dates is None or emo is None:
        dates, emo = load_market()
    pos = {d: i for i, d in enumerate(dates)}
    ND = len(dates)
    df = load_candidates()
    passed = df['auction_verdict'].isin(['出手', '谨慎出手'])
    F = df[df['in_top10'] & passed &
           (df['vol_ratio'] >= 2.0) & (df['pos_in_60d'] <= 0.9) & (df['amt_pct'] >= 50.0)].copy()
    F = F.sort_values(['sig_date', 'pick_rank'], kind='mergesort').reset_index(drop=True)
    F['rk'] = F.groupby('buy_date', sort=False).cumcount().astype(int) + 1
    R = F[F['ret60'] <= 20.0].copy().reset_index(drop=True)
    R['rk'] = R.groupby('buy_date', sort=False).cumcount().astype(int) + 1
    for s in (F, R):
        s['bi'] = s['buy_date'].map(pos).astype(int)
        s['ret'] = s['r3'].astype(float)
        if s['bi'].isna().any():
            raise ValueError('buy_date 不在日历内')
        if s['ret'].isna().any():
            raise ValueError('信号集中存在 r3 缺失')
    F = F.merge(emo, left_on='sig_date', right_on='date', how='left').drop(columns=['date'])
    R = R.merge(emo, left_on='sig_date', right_on='date', how='left').drop(columns=['date'])
    return {'F': F, 'R': R}, dates, ND


def get_signal_set(sets, name):
    """name in R_rk1, R_rk12, R_all, F_rk1, F_rk12, F_all。"""
    base, scope = name.split('_')
    s = sets[base]
    if scope == 'rk1':
        s = s[s['rk'] == 1]
    elif scope == 'rk12':
        s = s[s['rk'] <= 2]
    elif scope == 'all':
        pass
    else:
        raise ValueError(name)
    return s.sort_values(['bi', 'rk'], kind='mergesort').reset_index(drop=True)


# --------------------------------------------------------------------------- weights
def _regime_scale(tr, p):
    """市场环境系数（0~1 或连续），只用信号日 T 已知的列。"""
    s = np.ones(len(tr), dtype=float)
    for c in p.get('conds', []):
        x = pd.to_numeric(tr[c['col']], errors='coerce').values.astype(float)
        if c.get('mode') == 'clip_inv':
            val = np.clip(float(c['target']) / x, float(c.get('floor', 0.3)), float(c.get('cap', 1.0)))
            val = np.where(np.isfinite(x) & (x > 0), val, 1.0)
            s = s * val
        else:
            op = c.get('op', '<')
            thr = float(c['thr'])
            if op == '<':
                m = np.isfinite(x) & (x < thr)
            elif op == '<=':
                m = np.isfinite(x) & (x <= thr)
            elif op == '>':
                m = np.isfinite(x) & (x > thr)
            elif op == '>=':
                m = np.isfinite(x) & (x >= thr)
            else:
                raise ValueError(op)
            s = np.where(m, s * float(c['scale']), s)
    return s


def desired_weights(tr, ws):
    """按权重方案返回每笔信号的目标权重（占上一日收盘权益的比例），np.array。

    ws = {'kind': ..., 'p': {...}}
      fixed        : p.w (%)                        固定单笔仓位（满仓/轻仓同权）
      level        : p.wf, p.wl (%)                 按 level 分档
      atr_target   : p.target (%)                   w=min(1, target/atr_pct)  —— 目标单笔 ATR 风险
      risk_target  : p.target (%)                   w=min(1, target/risk_pct) —— 目标单笔止损距离风险
      atr_inverse  : p.base (%)                     w∝1/atr_pct，归一化使该信号集平均目标仓位=base
      score_tilt   : p.base, p.k                     w∝1+k*z(score)，归一化均值=base
      score_tier   : p.base, p.hi, p.lo, p.hi_mult, p.lo_mult  按 score 分档，归一化均值=base
      regime       : p.base, p.conds                固定 base 乘以市场环境系数
      vol_control  : p.base, p.target, p.lb, p.floor, p.cap   策略自身过去波动率倒数缩放（在 simulate 内逐日算）
    """
    kind = ws['kind']
    p = ws.get('p', {})
    n = len(tr)
    if kind == 'fixed':
        return np.full(n, float(p['w']) / 100.0)
    if kind == 'level':
        return np.where(tr['level'].values == '满仓猛干', float(p['wf']) / 100.0, float(p['wl']) / 100.0)
    if kind == 'atr_target':
        return np.minimum(1.0, float(p['target']) / tr['atr_pct'].values.astype(float))
    if kind == 'risk_target':
        return np.minimum(1.0, float(p['target']) / tr['risk_pct'].values.astype(float))
    if kind == 'atr_inverse':
        inv = 1.0 / tr['atr_pct'].values.astype(float)
        w = (float(p['base']) / 100.0) * inv / inv.mean()
        return np.minimum(float(p.get('cap', 1.0)), w)
    if kind == 'score_tilt':
        sc = tr['score'].values.astype(float)
        z = (sc - sc.mean()) / sc.std(ddof=0)
        f = np.clip(1.0 + float(p['k']) * z, float(p.get('lo', 0.4)), float(p.get('hi', 1.6)))
        w = (float(p['base']) / 100.0) * f / f.mean()
        return np.minimum(float(p.get('cap', 1.0)), w)
    if kind == 'score_tier':
        sc = tr['score'].values.astype(float)
        f = np.where(sc >= float(p['hi']), float(p['hi_mult']),
                     np.where(sc < float(p['lo']), float(p['lo_mult']), 1.0))
        w = (float(p['base']) / 100.0) * f / f.mean()
        return np.minimum(float(p.get('cap', 1.0)), w)
    if kind == 'regime':
        return (float(p['base']) / 100.0) * _regime_scale(tr, p)
    if kind == 'vol_control':
        return np.full(n, float(p['base']) / 100.0)   # 逐日系数在 simulate 内乘
    raise ValueError(kind)


# --------------------------------------------------------------------------- simulator
def simulate(tr, ND, ws, slots=5, cash_mode='first', fee=FEE_DEFAULT, cash_yield=0.0, mtm='cls', h=H):
    """事件驱动组合模拟。tr 已按 (bi, rk) 排序；ret=r3（毛，%）。

    返回 dict(eqs, expo, npos, taken, target_w)。
    eqs 长度 ND+1：eqs[0]=1（dates[0] 之前），eqs[k]=dates[k-1] 收盘后的权益。
    """
    assert mtm in ('lin', 'cls')
    n = len(tr)
    w_base = desired_weights(tr, ws)
    kind = ws['kind']
    p = ws.get('p', {})
    vol_control = (kind == 'vol_control')
    if vol_control:
        # target 以百分数给出（如 12 = 12% 年化波动率），内部换算为小数
        lb = int(p.get('lb', 60)); tv = float(p['target']) / 100.0; floor = float(p.get('floor', 0.25)); cap = float(p.get('cap', 1.0))
    bi = tr['bi'].values.astype(int)
    ret = tr['ret'].values.astype(float)
    r0 = tr['r0'].values.astype(float) if 'r0' in tr.columns else np.zeros(n)
    r1 = tr['r1'].values.astype(float)
    r2 = tr['r2'].values.astype(float)
    mret = np.vstack([r0, r1, r2])          # (h, n)：收盘盯市收益 %
    entries = {}
    for i in range(n):
        entries.setdefault(int(bi[i]), []).append(i)
    for k in entries:
        entries[k].sort()

    cash = 1.0
    eqv = 1.0
    posl = []                              # list of dict
    eqs = np.empty(ND + 1); eqs[0] = 1.0
    expo = np.zeros(ND); npos = np.zeros(ND, dtype=int)
    taken = []
    ret_hist = []                          # 日收益（用于 vol_control）

    for j in range(ND):
        # ---------------- 1) 开盘买入（用上一日收盘权益 eqv 与当前现金）
        cand = entries.get(j)
        if cand is not None and len(posl) < slots:
            if vol_control:
                if len(ret_hist) >= lb:
                    sig = float(np.std(ret_hist[-lb:], ddof=1) * math.sqrt(252.0))
                    factor = float(np.clip(tv / sig, floor, cap)) if sig > 0 else 1.0
                else:
                    factor = 1.0
                w_today = w_base[cand] * factor
            else:
                w_today = w_base[cand]
            wmap = {i: float(w_today[k]) for k, i in enumerate(cand)}
            active = [i for i in cand if wmap[i] > 1e-12]
            rem_slots = slots - len(posl)
            if active and rem_slots > 0:
                if cash_mode == 'first':
                    for i in active:
                        if len(posl) >= slots:
                            break
                        alloc = min(eqv * wmap[i], cash)
                        if alloc <= 1e-9:
                            continue
                        posl.append(dict(i=i, alloc=alloc, j0=j, ex=j + h, net=float(ret[i] - fee),
                                         w_target=wmap[i], eqv_entry=eqv))
                        cash -= alloc
                elif cash_mode == 'split':
                    pool = active[:rem_slots]
                    desired = {i: eqv * wmap[i] for i in pool}
                    rem = cash
                    allocs = {}
                    while pool:
                        share = rem / len(pool)
                        small = [i for i in pool if desired[i] <= share + 1e-12]
                        if not small:
                            for i in pool:
                                allocs[i] = share
                            rem = 0.0
                            break
                        for i in small:
                            allocs[i] = desired[i]
                            rem -= desired[i]
                            pool.remove(i)
                    for i, alloc in allocs.items():
                        if alloc <= 1e-9:
                            continue
                        posl.append(dict(i=i, alloc=alloc, j0=j, ex=j + h, net=float(ret[i] - fee),
                                         w_target=wmap[i], eqv_entry=eqv))
                        cash -= alloc
                else:
                    raise ValueError(cash_mode)
        # ---------------- 2) 收盘退出（先买后卖 → 退出资金次日才能用）
        keep = []
        for pos in posl:
            if pos['ex'] == j:
                cash += pos['alloc'] * (1.0 + pos['net'] / 100.0)
                i = pos['i']
                taken.append(dict(idx=i, sig_date=tr['sig_date'].values[i], buy_date=tr['buy_date'].values[i],
                                  code=tr['code'].values[i], level=tr['level'].values[i],
                                  score=float(tr['score'].values[i]), atr_pct=float(tr['atr_pct'].values[i]),
                                  w_target=pos['w_target'], alloc=pos['alloc'],
                                  w_actual=pos['alloc'] / pos['eqv_entry'], eqv_entry=pos['eqv_entry'],
                                  j0=pos['j0'], ex=pos['ex'], gross=float(ret[i]), net=pos['net'],
                                  fee=fee))
            else:
                keep.append(pos)
        posl = keep
        # ---------------- 3) 日终盯市
        mv = 0.0
        for pos in posl:
            i = pos['i']
            k = j - pos['j0']
            if mtm == 'lin':
                g = pos['net'] * min(1.0, (k + 0.5) / h)
            else:
                g = float(mret[k, i]) if k < h else pos['net']
                if not np.isfinite(g):
                    g = 0.0
            mv += pos['alloc'] * (1.0 + g / 100.0)
        # ---------------- 4) 闲置现金收益（日终计提）
        if cash_yield:
            cash *= (1.0 + cash_yield / 252.0)
        eqv = cash + mv
        eqs[j + 1] = eqv
        expo[j] = mv / eqv if eqv > 0 else 0.0
        npos[j] = len(posl)
        if j > 0:
            prev = eqs[j]
            ret_hist.append(eqs[j + 1] / prev - 1.0 if prev > 0 else 0.0)
    tk = pd.DataFrame(taken)
    return dict(eqs=eqs, expo=expo, npos=npos, taken=tk, n_days=ND)


# --------------------------------------------------------------------------- stats
def trade_stats(vals):
    """逐笔统计（传入已经是净收益 %，每笔一个值）。loss 定义：<=0。"""
    s = pd.Series(vals, dtype=float).dropna()
    n = int(len(s))
    if n == 0:
        return dict(n=0, win=np.nan, mean=np.nan, median=np.nan, avg_win=np.nan, avg_loss=np.nan,
                    pl=np.nan, pf=np.nan, std=np.nan, tstat=np.nan, worst=np.nan, best=np.nan)
    w = s[s > 0]; l = s[s <= 0]
    sd = s.std(ddof=1) if n > 1 else np.nan
    return dict(
        n=n,
        win=round(float((s > 0).mean() * 100), 1),
        mean=round(float(s.mean()), 3),
        median=round(float(s.median()), 3),
        avg_win=round(float(w.mean()), 3) if len(w) else np.nan,
        avg_loss=round(float(l.mean()), 3) if len(l) else np.nan,
        pl=round(float(w.mean() / abs(l.mean())), 2) if len(w) and len(l) and l.mean() != 0 else np.nan,
        pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else np.nan,
        std=round(float(sd), 3) if np.isfinite(sd) else np.nan,
        tstat=round(float(s.mean() / (sd / math.sqrt(n))), 2) if np.isfinite(sd) and sd > 0 else np.nan,
        worst=round(float(s.min()), 2), best=round(float(s.max()), 2),
    )


def slice_indices(dates, a, b):
    s = bisect.bisect_left(dates, a)
    e = bisect.bisect_right(dates, b) - 1
    if s > e:
        raise ValueError(f'empty period {a}..{b}')
    return s, e


def period_metrics(run, dates, a, b):
    """按日期区间 [a,b] 从全样本权益曲线切片计算组合 + 成交笔指标。"""
    s, e = slice_indices(dates, a, b)
    eq = np.asarray(run['eqs'][s:e + 2], dtype=float)
    eq = eq / eq[0]
    r = np.diff(eq) / eq[:-1]
    ndays = len(eq) - 1
    final = float(eq[-1])
    cagr = final ** (252.0 / ndays) - 1.0 if final > 0 else -1.0
    sd = r.std(ddof=1) if ndays > 1 else np.nan
    sharpe = float(r.mean() / sd * math.sqrt(252.0)) if np.isfinite(sd) and sd > 0 else np.nan
    pk = 1.0; mdd = 0.0
    for x in eq:
        pk = max(pk, x); mdd = min(mdd, x / pk - 1.0)
    calmar = cagr / abs(mdd) if mdd < 0 else np.nan
    ex = np.asarray(run['expo'][s:e + 1], dtype=float)
    np_ = np.asarray(run['npos'][s:e + 1], dtype=float)
    tk = run['taken']
    if len(tk):
        m = (tk['buy_date'] >= a) & (tk['buy_date'] <= b)
        tks = tk[m]
    else:
        tks = tk
    tstats = trade_stats(tks['net'].values) if len(tks) else trade_stats([])
    out = dict(
        final=round(final * 100.0, 1),
        cagr=round(cagr * 100.0, 2),
        mdd=round(mdd * 100.0, 2),
        sharpe=round(sharpe, 2) if np.isfinite(sharpe) else None,
        calmar=round(float(calmar), 2) if np.isfinite(calmar) else None,
        vol=round(float(sd * math.sqrt(252.0) * 100.0), 2) if np.isfinite(sd) else None,
        n_days=int(ndays),
        avg_expo=round(float(ex.mean()) * 100.0, 1),
        max_expo=round(float(ex.max()) * 100.0, 1),
        time_invested=round(float((np_ > 0).mean()) * 100.0, 1),
        avg_npos=round(float(np_.mean()), 2),
        max_npos=int(np_.max()) if len(np_) else 0,
    )
    # 成交笔统计（按买入日落在区间内的已成交笔）
    out.update({'tk_' + k: v for k, v in tstats.items()})
    if len(tks):
        out['avg_w_target'] = round(float(tks['w_target'].mean()) * 100.0, 1)
        out['avg_w_actual'] = round(float(tks['w_actual'].mean()) * 100.0, 1)
        out['max_w_actual'] = round(float(tks['w_actual'].max()) * 100.0, 1)
    else:
        out['avg_w_target'] = np.nan; out['avg_w_actual'] = np.nan; out['max_w_actual'] = np.nan
    return out


def full_metrics(run, dates):
    return period_metrics(run, dates, START, dates[-1])


def yearly_returns(run, dates, years=YEARS):
    """按自然年（交易日历）从全样本权益曲线计算年度收益 %。"""
    out = {}
    for y in years:
        a, b = f'{y}-01-01', f'{y}-12-31'
        s = bisect.bisect_left(dates, a); e = bisect.bisect_right(dates, b) - 1
        if s > e:
            out[y] = None
            continue
        eq = run['eqs'][s:e + 2]
        out[y] = round(float(eq[-1] / eq[0] - 1.0) * 100.0, 2)
    return out


def yearly_detail(run, dates, years=YEARS):
    """逐年：收益%、夏普、MDD、平均仓位。"""
    rows = []
    for y in years:
        a, b = f'{y}-01-01', f'{y}-12-31'
        s = bisect.bisect_left(dates, a); e = bisect.bisect_right(dates, b) - 1
        if s > e:
            continue
        m = period_metrics(run, dates, a, b)
        m['year'] = y
        rows.append(m)
    return pd.DataFrame(rows)


if __name__ == '__main__':
    # 自检：复现 lead 基准
    sets, dates, ND = build_signals()
    print('F all/rk1:', len(sets['F']), int((sets['F'].rk == 1).sum()),
          ' R all/rk1:', len(sets['R']), int((sets['R'].rk == 1).sum()))
    for nm in ['F_rk1', 'R_rk1']:
        tr = get_signal_set(sets, nm)
        for mtm in ['lin', 'cls']:
            run = simulate(tr, ND, {'kind': 'fixed', 'p': {'w': 50}}, slots=5, cash_mode='first', mtm=mtm)
            m = full_metrics(run, dates)
            print(nm, mtm, {k: m[k] for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo', 'avg_npos', 'tk_n', 'tk_win']})
