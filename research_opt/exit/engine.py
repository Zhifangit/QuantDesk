# -*- coding: utf-8 -*-
"""卖出/持有规则回测引擎：逐笔规则模拟 + 组合权益（两种盯市口径）。
所有数据来自 build_panel.py 生成的面板；DB 只读。
约定：
- 买入价 = buy_date 开盘价；r_h = close(buy_date+h)/open(buy_date)-1（%）。
- 单边总费用 FEE=0.127%（双边合计，直接从毛收益里扣）；敏感性另加成本/滑点。
- T+1 制度：d=0 买入日不可卖，h>=1 才允许退出。
- 盘中止损/止盈只知日K：low<=stop 时按 min(open, stop) 成交；止损与止盈同日皆触及时
  除非开盘已跳空到止盈价之上（按开盘成交），否则一律按止损优先。
- 跟踪止损的止损价只用前一交易日收盘及之前的信息设定，当日 high 不用于抬高当日止损。
"""
import math
import numpy as np
import pandas as pd

OUT = r'C:\QuantDesk\research_opt\exit'
FEE = 0.127
MAXH = 20
SPLIT_CUT = '2021-01-01'   # Train < 2021, OOS >= 2021

_dates = None

def calendar():
    global _dates
    if _dates is None:
        import sqlite3
        con = sqlite3.connect('file:C:/QuantDesk/data/quant.db?mode=ro', uri=True)
        _dates = [str(r[0])[:10] for r in con.execute(
            "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
    return _dates

class U:
    """把 panel 转成 (nt, H+1) 矩阵。"""
    def __init__(self, tag):
        panel = pd.read_pickle(f'{OUT}\\panel_{tag}.pkl')
        trades = pd.read_pickle(f'{OUT}\\trades_{tag}.pkl').reset_index(drop=True)
        if 'tid' not in trades.columns:
            trades['tid'] = range(len(trades))
        self.tag = tag
        self.trades_all = trades.copy()
        self.tids = np.asarray(sorted(panel.tid.unique()))
        self.trades = trades.set_index('tid').loc[self.tids].reset_index()
        self.nt = len(self.tids)
        H = MAXH
        self.H = H
        def piv(col):
            return panel.pivot(index='tid', columns='h', values=col).reindex(self.tids).values.astype(float)
        self.r = piv('r')
        self.cl = piv('cl'); self.o = piv('o'); self.hi = piv('hi'); self.lo = piv('lo'); self.pc = piv('pc')
        self.open_ret = piv('open_ret'); self.hi_ret = piv('hi_ret'); self.lo_ret = piv('lo_ret')
        self.ma5 = piv('ma5'); self.ma10 = piv('ma10'); self.ma20 = piv('ma20')
        self.atr14 = piv('atr14')
        self.lim = piv('lim')
        self.lim_close = panel.pivot(index='tid', columns='h', values='lim_close').reindex(self.tids).values.astype(bool)
        self.lim_touch = panel.pivot(index='tid', columns='h', values='lim_touch').reindex(self.tids).values.astype(bool)
        self.lim_open = panel.pivot(index='tid', columns='h', values='lim_open').reindex(self.tids).values.astype(bool)
        self.oneword = panel.pivot(index='tid', columns='h', values='oneword').reindex(self.tids).values.astype(bool)
        self.atr_pct = self.trades.atr_pct.values.astype(float)
        self.gap = self.trades.gap.values.astype(float)
        self.pos60 = self.trades.pos60.values.astype(float)
        self.vr = self.trades.vr.values.astype(float)
        self.amt_pct = self.trades.amt_pct.values.astype(float)
        self.rk = self.trades.rk.values.astype(int)
        self.sig_date = self.trades.sig_date.values
        self.buy_date = self.trades.buy_date.values
        self.year = np.array([int(x[:4]) for x in self.sig_date])
        dates = calendar()
        self.pos = {d: i for i, d in enumerate(dates)}
        self.bi = np.array([self.pos[d] for d in self.buy_date], dtype=int)
        self.ND = len(dates)

    def cols(self, m):
        return m

    def subset(self, mask):
        """按布尔 mask 取子集（返回同类型 U 的浅拷贝视图）。"""
        v = object.__new__(U)
        arrs = ['r', 'cl', 'o', 'hi', 'lo', 'pc', 'open_ret', 'hi_ret', 'lo_ret', 'ma5', 'ma10', 'ma20',
                'atr14', 'lim', 'lim_close', 'lim_touch', 'lim_open', 'oneword', 'atr_pct', 'gap',
                'pos60', 'vr', 'amt_pct', 'rk', 'sig_date', 'buy_date', 'year', 'bi']
        for a in arrs:
            setattr(v, a, getattr(self, a)[mask])
        v.tids = self.tids[mask] if isinstance(self.tids, np.ndarray) else np.asarray(self.tids)[mask]
        v.trades = self.trades.loc[mask].reset_index(drop=True)
        v.nt = int(np.sum(mask)); v.tag = self.tag; v.pos = self.pos; v.ND = self.ND; v.H = self.H
        v.trades_all = self.trades_all
        return v

# ------------------------------------------------------------------ simulators
# 每个 simulator 返回 (exit_h int array, gross ret % float array, kind object array)

def _empty_result(U, base_h, kind='time'):
    return (np.full(U.nt, base_h, dtype=int), U.r[:, base_h].copy(),
            np.array([kind] * U.nt, dtype=object))

def sim_fixed(U, h):
    return _empty_result(U, h, 'time')

def sim_close_trigger(U, base_h, sl=None, tp=None, exec_='next_open'):
    """收盘确认止损/止盈。exec_='close'：收盘价成交（盘中临近收盘近似）；
    exec_='next_open'：收盘确认后下一交易日开盘卖（严格无同bar前视）。"""
    eh, er, ek = _empty_result(U, base_h, 'time')
    done = np.zeros(U.nt, dtype=bool)
    for d in range(1, base_h + 1):
        cond = np.zeros(U.nt, dtype=bool)
        is_sl = np.zeros(U.nt, dtype=bool)
        is_tp = np.zeros(U.nt, dtype=bool)
        if sl is not None:
            is_sl = U.r[:, d] <= -sl
            cond |= is_sl
        if tp is not None:
            is_tp = U.r[:, d] >= tp
            cond |= is_tp
        cond &= ~done
        if not cond.any():
            continue
        if exec_ == 'close' or d == base_h:
            eh[cond] = d
            er[cond] = U.r[cond, d]
            k = np.where(is_sl, 'SL', 'TP').astype(object)
            ek[cond] = k[cond]
            done |= cond
        else:
            eh[cond] = d + 1
            er[cond] = U.open_ret[cond, d + 1]
            k = np.where(is_sl, 'SL', 'TP').astype(object)
            ek[cond] = k[cond]
            done |= cond
    return eh, er, ek

def sim_intraday(U, base_h, sl=None, tp=None, atr_k=None):
    """盘中止损/止盈（日K近似，保守成交）。sl/tp 为相对买入开盘价的 %；atr_k 用 csv atr_pct。"""
    eh, er, ek = _empty_result(U, base_h, 'time')
    done = np.zeros(U.nt, dtype=bool)
    if atr_k is not None:
        stop_ret = -atr_k * U.atr_pct      # array
    elif sl is not None:
        stop_ret = np.full(U.nt, -float(sl))
    else:
        stop_ret = None
    for d in range(1, base_h + 1):
        live = ~done
        lo = U.lo_ret[:, d]; op = U.open_ret[:, d]; hi = U.hi_ret[:, d]
        # 1) 开盘已在止盈之上 → 按开盘价成交（无论当天是否也触止损）
        if tp is not None:
            hit = live & (op >= tp)
            if hit.any():
                eh[hit] = d; er[hit] = op[hit]; ek[hit] = 'TP'; done |= hit
        # 2) 止损（止损优先于盘中触止盈）
        if stop_ret is not None:
            live = ~done
            hit = live & (lo <= stop_ret)
            if hit.any():
                eh[hit] = d
                er[hit] = np.minimum(op[hit], stop_ret[hit] if np.ndim(stop_ret) else stop_ret)
                ek[hit] = 'SL'; done |= hit
        # 3) 盘中止盈
        if tp is not None:
            live = ~done
            hit = live & (hi >= tp)
            if hit.any():
                eh[hit] = d; er[hit] = tp; ek[hit] = 'TP'; done |= hit
        if done.all():
            break
    return eh, er, ek

def sim_trail_pct(U, base_h, x, arm_gain=None):
    """最高价（自买入日起，含当日 high；但当日 high 只用于次日止损）回撤 x% 的盘中止损。"""
    eh, er, ek = _empty_result(U, base_h, 'time')
    done = np.zeros(U.nt, dtype=bool)
    peak = np.maximum(0.0, U.hi_ret[:, 0])
    for d in range(1, base_h + 1):
        live = ~done
        if arm_gain is None:
            armed = np.ones(U.nt, dtype=bool)
        else:
            armed = peak >= arm_gain
        stop_ret = ((1 + peak / 100.0) * (1 - x / 100.0) - 1) * 100.0
        hit = live & armed & (U.lo_ret[:, d] <= stop_ret)
        if hit.any():
            eh[hit] = d
            er[hit] = np.minimum(U.open_ret[hit, d], stop_ret[hit])
            ek[hit] = 'trail'
            done |= hit
        peak = np.where(done, peak, np.maximum(peak, U.hi_ret[:, d]))
    return eh, er, ek

def sim_trail_atr(U, base_h, k, arm_gain=None):
    """吊灯止损：止损 = 持仓以来最高 high − k×ATR(信号日已知的 atr_pct，固定)。"""
    eh, er, ek = _empty_result(U, base_h, 'time')
    done = np.zeros(U.nt, dtype=bool)
    peak = np.maximum(0.0, U.hi_ret[:, 0])
    for d in range(1, base_h + 1):
        live = ~done
        armed = np.ones(U.nt, dtype=bool) if arm_gain is None else (peak >= arm_gain)
        stop_ret = peak - k * U.atr_pct
        hit = live & armed & (U.lo_ret[:, d] <= stop_ret)
        if hit.any():
            eh[hit] = d
            er[hit] = np.minimum(U.open_ret[hit, d], stop_ret[hit])
            ek[hit] = 'trail_atr'
            done |= hit
        peak = np.where(done, peak, np.maximum(peak, U.hi_ret[:, d]))
    return eh, er, ek

def sim_breakeven(U, base_h, trigger, buffer_ret=0.0):
    """最高 high 曾达 +trigger% → 次日起止损上移至成本价(+buffer_ret%)。"""
    eh, er, ek = _empty_result(U, base_h, 'time')
    done = np.zeros(U.nt, dtype=bool)
    peak = np.maximum(0.0, U.hi_ret[:, 0])
    for d in range(1, base_h + 1):
        live = ~done
        armed = peak >= trigger
        hit = live & armed & (U.lo_ret[:, d] <= buffer_ret)
        if hit.any():
            eh[hit] = d
            er[hit] = np.minimum(U.open_ret[hit, d], buffer_ret)
            ek[hit] = 'breakeven'
            done |= hit
        peak = np.where(done, peak, np.maximum(peak, U.hi_ret[:, d]))
    return eh, er, ek

def sim_ma(U, ma_name, base_h, exec_='close'):
    """收盘跌破 MA5/MA10 离场。close 模式当日收盘成交；next_open 模式次日开盘成交。"""
    ma = U.ma5 if ma_name == 'ma5' else (U.ma10 if ma_name == 'ma10' else U.ma20)
    eh, er, ek = _empty_result(U, base_h, 'time')
    done = np.zeros(U.nt, dtype=bool)
    last_trigger_d = base_h - 1 if exec_ == 'next_open' else base_h
    for d in range(1, last_trigger_d + 1):
        cond = (~done) & np.isfinite(ma[:, d]) & (U.cl[:, d] < ma[:, d])
        if not cond.any():
            continue
        if exec_ == 'close':
            eh[cond] = d; er[cond] = U.r[cond, d]; ek[cond] = 'MA'; done |= cond
        else:
            eh[cond] = d + 1; er[cond] = U.open_ret[cond, d + 1]; ek[cond] = 'MA'; done |= cond
    return eh, er, ek

def sim_weak(U, base_h, d=1, thresh=0.0, exec_='next_open'):
    """T+d 收盘弱势（r_d < thresh）提前走，否则持有到 base_h 收盘。"""
    eh, er, ek = _empty_result(U, base_h, 'time')
    weak = U.r[:, d] < thresh
    if exec_ == 'close':
        eh[weak] = d; er[weak] = U.r[weak, d]
    else:
        eh[weak] = d + 1; er[weak] = U.open_ret[weak, d + 1]
    ek[weak] = 'weak'
    return eh, er, ek

def sim_strong_extend(U, d=1, s=3.0, short_h=3, long_h=10):
    """T+d 收盘强势（r_d >= s）→ 持有到 long_h，否则 short_h。收盘定时成交。"""
    eh, er, ek = _empty_result(U, short_h, 'time')
    strong = U.r[:, d] >= s
    eh[strong] = long_h; er[strong] = U.r[strong, long_h]; ek[strong] = 'strong_hold'
    return eh, er, ek

def sim_strong_trail(U, d=1, s=3.0, x=5.0, short_h=3, long_h=10):
    """T+d 收盘强势（r_d>=s）→ 用最高价回撤 x% 跟踪止损，最长持有到 long_h；
    不强势 → 最迟 short_h 收盘走（若跟踪止损更早触发则按止损）。"""
    teh, ter, tek = sim_trail_pct(U, long_h, x)
    strong = U.r[:, d] >= s
    cap = (~strong) & (teh > short_h)
    teh = teh.copy(); ter = ter.copy(); tek = tek.copy()
    teh[cap] = short_h; ter[cap] = U.r[cap, short_h]; tek[cap] = 'not_strong_time'
    return teh, ter, tek

def sim_t1_profit_trail(U, base_h, x=5.0):
    """T+1 收盘不盈利 → T+1 收盘走；T+1 盈利 → 次日起按最高 high 回撤 x% 跟踪止盈，fallback base_h。"""
    eh, er, ek = _empty_result(U, base_h, 'time')
    weak = U.r[:, 1] <= 0
    eh[weak] = 1; er[weak] = U.r[weak, 1]; ek[weak] = 't1_not_profit'
    done = weak.copy()
    peak = np.maximum(0.0, U.hi_ret[:, 0])
    peak = np.where(done, peak, np.maximum(peak, U.hi_ret[:, 1]))
    for d in range(2, base_h + 1):
        live = ~done
        stop_ret = ((1 + peak / 100.0) * (1 - x / 100.0) - 1) * 100.0
        hit = live & (U.lo_ret[:, d] <= stop_ret)
        if hit.any():
            eh[hit] = d; er[hit] = np.minimum(U.open_ret[hit, d], stop_ret[hit]); ek[hit] = 'trail'; done |= hit
        peak = np.where(done, peak, np.maximum(peak, U.hi_ret[:, d]))
    return eh, er, ek

def ride_overlay(U, eh, er, ek, mode='open', maxh=MAXH):
    """涨停让利润奔跑：当规则本应在某日收盘卖出、而该日收盘涨停时，不卖，
    继续持有直到开板/不再涨停。
    mode='close'：持有到第一个收盘非涨停日，按该日收盘卖。
    mode='open' ：次日起，若开盘未涨停 → 开盘卖；若开盘涨停但盘中开板（收盘非涨停）→ 收盘卖；
                 若仍一字/收盘涨停 → 继续持有。
    """
    eh = eh.copy(); er = er.copy(); ek = ek.copy()
    for i in range(U.nt):
        h = int(eh[i])
        # 仅对收盘成交的定时/止盈退出应用；盘中止损退出不存在涨停封死问题
        if ek[i] in ('SL', 'trail', 'trail_atr', 'breakeven'):
            continue
        if h > maxh or not U.lim_close[i, h]:
            continue
        if mode == 'close':
            d = h
            while d < maxh and U.lim_close[i, d]:
                d += 1
            # 如果到了 maxh 仍涨停，也按 maxh 收盘（数据边界）
            eh[i] = d; er[i] = U.r[i, d]; ek[i] = 'ride_close'
        else:
            d = h
            exited = False
            while d < maxh:
                d += 1
                if not np.isfinite(U.open_ret[i, d]):
                    break
                if not U.lim_open[i, d]:
                    eh[i] = d; er[i] = U.open_ret[i, d]; ek[i] = 'ride_open'; exited = True; break
                if not U.lim_close[i, d]:
                    eh[i] = d; er[i] = U.r[i, d]; ek[i] = 'ride_open'; exited = True; break
            if not exited:
                # 数据末端仍在涨停/缺数据：按最后一个有效收盘
                dd = min(maxh, d)
                while dd > h and not np.isfinite(U.r[i, dd]):
                    dd -= 1
                eh[i] = dd; er[i] = U.r[i, dd]; ek[i] = 'ride_close'
    return eh, er, ek

# ------------------------------------------------------------------ stats
def tstats(net, extra_prefix=''):
    s = pd.Series(net).dropna().astype(float)
    n = len(s)
    if n == 0:
        return {}
    w = s[s > 0]; l = s[s <= 0]
    return {
        'n': n,
        'win': round((s > 0).mean() * 100, 1),
        'mean': round(s.mean(), 3),
        'median': round(s.median(), 3),
        'std': round(s.std(ddof=1), 3) if n > 1 else None,
        'pl': round(w.mean() / abs(l.mean()), 2) if len(w) and len(l) else None,
        'pf': round(w.sum() / abs(l.sum()), 2) if len(l) and l.sum() != 0 else None,
        'avg_win': round(w.mean(), 2) if len(w) else None,
        'avg_loss': round(l.mean(), 2) if len(l) else None,
        'worst': round(s.min(), 2),
        'best': round(s.max(), 2),
        'tstat': round(s.mean() / (s.std(ddof=1) / math.sqrt(n)), 2) if n > 1 and s.std(ddof=1) > 0 else None,
    }

def perf(eqs, taken, dates_s):
    """eqs: 从 2015-01-05 前一日归一为 1 的日终权益序列（长度 ND-s+1，eqs[0]=起点）。"""
    eq = np.asarray(eqs, dtype=float)
    eq = eq / eq[0]
    r = np.diff(eq) / eq[:-1]
    n_days = len(eq) - 1
    final = eq[-1]
    cagr = final ** (252.0 / n_days) - 1 if final > 0 else -1.0
    sd = r.std(ddof=1)
    sharpe = r.mean() / sd * math.sqrt(252) if sd > 0 else np.nan
    pk = 1.0; mdd = 0.0
    for x in eq:
        pk = max(pk, x); mdd = min(mdd, x / pk - 1)
    calmar = (cagr / abs(mdd)) if mdd < 0 else np.nan
    taken = np.asarray(taken, dtype=float)
    s = pd.Series(taken)
    w = s[s > 0]; l = s[s <= 0]
    out = dict(final=round(final * 100, 1), cagr=round(cagr * 100, 2), mdd=round(mdd * 100, 2),
               sharpe=round(sharpe, 2), calmar=round(calmar, 2), n=len(s),
               win=round((s > 0).mean() * 100, 1) if len(s) else None,
               mean=round(s.mean(), 3) if len(s) else None,
               pl=round(w.mean() / abs(l.mean()), 2) if len(w) and len(l) else None,
               pf=round(w.sum() / abs(l.sum()), 2) if len(l) and l.sum() != 0 else None)
    # 逐年
    ser = pd.Series(eq[1:], index=pd.Index(dates_s))
    prev = 1.0; yearly = {}
    for yy in range(2015, 2027):
        sub = ser[ser.index.str[:4] == str(yy)]
        if len(sub):
            yearly[yy] = round((sub.iloc[-1] / prev - 1) * 100, 1)
            prev = sub.iloc[-1]
    out['yearly'] = yearly
    return out

def first_date_ge(d):
    for x in calendar():
        if x >= d:
            return x
    raise ValueError(d)

def portfolio(U, eh, er, mtm='close', w=0.5, slots=5, extra_cost=0.0,
              start_date='2015-01-05', end_date=None):
    """事件驱动组合。返回 (perf dict, taken 明细 DataFrame)。
    mtm='close'：持仓按当日收盘价盯市（真实日K）；
    mtm='linear'：复刻 v3_long_eval.py 的线性插值盯市（基准口径）。
    end_date：截止日（含）；None = 到日历最后一天。"""
    dates = calendar()
    s = U.pos[start_date]
    e = U.ND - 1 if end_date is None else U.pos[end_date]
    ND = U.ND
    trades = U.trades
    entries = {}
    for i in range(U.nt):
        h = int(eh[i]); ret = er[i]
        if not np.isfinite(ret) or h < 1 or h > MAXH:
            continue
        entries.setdefault(int(U.bi[i]), []).append(i)
    for k in entries:
        entries[k].sort()
    cash = 1.0; eqv = 1.0; posl = []; eqs = [1.0]; taken = []; taken_rows = []
    for j in range(s, e + 1):
        # --- entries at open, using prior close equity and available cash
        for i in entries.get(j, []):
            if len(posl) >= slots:
                break
            alloc = min(eqv * w, cash)
            if alloc <= 1e-9:
                continue
            h = int(eh[i])
            posl.append(dict(i=i, alloc=alloc, j0=j, ex=j + h, ret=float(er[i]) - extra_cost, h=h))
            cash -= alloc
        # --- exits realized at close (or on exit day's open fill already embedded in er)
        keep = []
        for p in posl:
            if p['ex'] == j:
                net = p['ret'] - FEE
                cash += p['alloc'] * (1 + net / 100.0)
                taken.append(net)
                taken_rows.append((p['i'], p['alloc'], p['j0'], p['ex'], p['ret'] - FEE))
            else:
                keep.append(p)
        posl = keep
        # --- mark to market at close
        mv = 0.0
        for p in posl:
            i = p['i']
            if mtm == 'close':
                g = U.r[i, j - p['j0']]        # close(j)/open(entry)-1 in %
            else:
                g = p['ret'] * ((j - p['j0']) + 0.5) / (p['ex'] - p['j0'])
            if not np.isfinite(g):
                g = 0.0
            mv += p['alloc'] * (1 + g / 100.0)
        eqv = cash + mv
        eqs.append(eqv)
    p = perf(eqs, taken, dates[s:e + 1])
    det = pd.DataFrame(taken_rows, columns=['tid', 'alloc', 'entry_j', 'exit_j', 'net'])
    if len(det):
        det['code'] = U.trades.code.values[det.tid.values] if 'code' in U.trades else ''
        det['sig_date'] = U.sig_date[det.tid.values]
        det['exit_h'] = det.exit_j - det.entry_j
    return p, det

def attach_meta(U, eh, er, ek):
    df = pd.DataFrame({'tid': U.tids, 'sig_date': U.sig_date, 'buy_date': U.buy_date, 'rk': U.rk,
                       'exit_h': eh, 'gross': er, 'kind': ek})
    df['net'] = df.gross - FEE
    return df

def split_masks(U):
    tr = U.sig_date < SPLIT_CUT
    return tr, ~tr

def summarize(U, eh, er, ek, extra_cost=0.0):
    """逐笔 train/OOS/all 统计（净费）。"""
    df = attach_meta(U, eh, er, ek)
    df['net'] = df.gross - FEE - extra_cost
    tr, oos = split_masks(U)
    out = {}
    for nm, m in (('all', np.ones(U.nt, bool)), ('train', tr), ('oos', oos)):
        st = tstats(df.net.values[m])
        for k, v in st.items():
            out[f'{nm}_{k}'] = v
        out[f'{nm}_hold'] = round(df.exit_h.values[m].mean(), 2)
    return out, df
