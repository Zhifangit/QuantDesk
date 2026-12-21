# -*- coding: utf-8 -*-
"""2021-01-01..2026-12-18 在用因子/闸门只读验证（fmv≥100 亿、主板非ST 票池）。

主任务：
1) 全市场成交额近250日分位闸门 0..100 逐百分点扫描；
2) 在用因子的敏感性：topN、量比下限/上限、60日位置上限、ret60上限、ATR上限(当前禁用)、
   竞价 gap 下限、市值下限、过热 RSI6 阈值；
3) 所有指标同时给出 T+2 单笔统计、50%×5槽真实收盘逐日盯市组合、分段表现。
不改任何业务代码/设置；仅写 research_opt/validate_2021/ 下的输出。
"""
import os
import sys
import json
import time
import sqlite3

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import quantdb as qdb  # noqa: E402
import signals  # noqa: E402

OUT_DIR = os.path.join(ROOT, 'research_opt', 'validate_2021')
DB = os.path.join(ROOT, 'data', 'quant.db')
FEE = 0.127
SLOTS = 5
W = 50.0
START, END = '2021-01-01', '2026-12-18'
SUB = [('21_22', '2021-01-01', '2022-12-31'), ('23_24', '2023-01-01', '2024-12-31'),
       ('25_26', '2025-01-01', '2026-12-18')]

# 读入数据/日历/价格（只读）
panel = pd.read_pickle(os.path.join(OUT_DIR, 'panel.pkl'))
con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
dates = [str(r[0])[:10] for r in con.execute(
    "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
pos = {d: i for i, d in enumerate(dates)}
close_map, open_map = {}, {}
for code in sorted(panel.code.unique()):
    rows = con.execute('select date,open,close from kline where code=? and date>=? and date<=?',
                       (code, '2020-12-01', END)).fetchall()
    for d, o, c in rows:
        d = str(d)[:10]
        if o and o > 0: open_map[(code, d)] = float(o)
        if c and c > 0: close_map[(code, d)] = float(c)
con.close()
dates = [d for d in dates if '2020-12-01' <= d <= END]
pos = {d: i for i, d in enumerate(dates)}


def attach_return_and_path(df):
    """给交易行补 r2_net / 路径；r2 是 T+2 收盘相对 T+1 开盘，费另扣。"""
    if df is None or len(df) == 0:
        return df.copy()
    r2, paths = [], []
    for row in df.itertuples(index=False):
        code = row.code; bd = row.buy_date
        bo = open_map.get((code, bd)); bi = pos.get(bd)
        if bo is None or bo <= 0 or bi is None or bi + 2 >= len(dates):
            r2.append(np.nan); paths.append(None); continue
        ds = [dates[bi], dates[bi + 1], dates[bi + 2]]
        cs = [close_map.get((code, d)) for d in ds]
        if cs[2] is None:
            r2.append(np.nan); paths.append(None); continue
        # T+2 收盘净收益（百分比，不含费用）
        r2.append((cs[2] / bo - 1.0) * 100.0)
        # 每日收盘路径：缺失日沿用上一收盘（停牌）；起始=买入开盘/买入开盘=1
        last = bo; path = {bi: 1.0}
        for k, c in enumerate(cs):
            if c is not None: last = c
            path[bi + k] = last / bo
        paths.append(path)
    out = df.copy().reset_index(drop=True)
    out['r2'] = r2
    out['path_obj'] = paths
    out['bi_idx'] = [pos.get(x) for x in out.buy_date]
    out['ei_idx'] = [None if b is None else b + 2 for b in out['bi_idx']]
    return out


def trade_stats(df):
    x = pd.to_numeric(df['r2'], errors='coerce').dropna().values
    if len(x) == 0:
        return dict(n=0, win=None, mean=None, median=None, pf=None, pl=None, t=None, sum=None)
    net = x - FEE
    w = net[net > 0]; l = net[net <= 0]
    sd = net.std(ddof=1) if len(net) > 1 else 0.0
    return dict(n=int(len(net)), win=round(float((net > 0).mean() * 100), 1),
                mean=round(float(net.mean()), 3), median=round(float(np.median(net)), 3),
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(w) and len(l) and abs(l.sum()) > 1e-12 else None,
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(w) and len(l) and abs(l.mean()) > 1e-12 else None,
                t=round(float(net.mean() / (sd / len(net) ** 0.5)), 2) if sd > 0 else None,
                sum=round(float(net.sum()), 1))


def simulate(df, lo, hi, w=W, slots=SLOTS, fee=FEE):
    """50%×最多5槽、T+1开盘买/T+2收盘卖、真实收盘逐日盯市；闲置现金0息。"""
    if df is None or len(df) == 0:
        return dict(taken=0, final=100.0, cagr=0.0, mdd=0.0, sharpe=0.0, calmar=0.0, exposure=0.0)
    arr = np.asarray(dates)
    si = int(np.searchsorted(arr, lo, side='left'))
    ei = int(np.searchsorted(arr, hi, side='right') - 1)
    events = {}
    for row in df.itertuples(index=False):
        b = getattr(row, 'bi_idx', None); ex = getattr(row, 'ei_idx', None); path = getattr(row, 'path_obj', None)
        if b is None or ex is None or path is None or not np.isfinite(getattr(row, 'r2', np.nan)):
            continue
        if b < si or ex > ei:   # 子区间要求买卖都在区间内
            continue
        events.setdefault(int(b), []).append((int(ex), path))
    eqv = 1.0; cash = 1.0; posl = []; eqs = [1.0]; taken = 0; exp_acc = 0.0
    for j in range(si, ei + 1):
        if j in events:
            for ex, path in events[j]:
                if len(posl) >= slots: break
                alloc = min(eqv * (w / 100.0), cash)
                if alloc <= 1e-12: continue
                posl.append([ex, alloc, path]); cash -= alloc; taken += 1
        mv = 0.0; k = 0
        while k < len(posl):
            ex, al, path = posl[k]
            if ex <= j:
                cash += al * (path[ex] - fee / 100.0); posl.pop(k)
            else:
                mv += al * path.get(j, 1.0); k += 1
        eqv = cash + mv; eqs.append(eqv); exp_acc += mv / eqv if eqv > 0 else 0.0
    eq = np.asarray(eqs, float); nd = len(eq) - 1
    cagr = (eq[-1] ** (252.0 / nd) - 1) * 100 if nd > 0 and eq[-1] > 0 else 0.0
    rr = np.diff(eq) / eq[:-1]; sd = rr.std(ddof=1) if len(rr) > 1 else 0.0
    sharpe = rr.mean() / sd * (252 ** 0.5) if sd > 0 else 0.0
    pk = 1.0; mdd = 0.0
    for v in eq:
        pk = max(pk, v); mdd = min(mdd, v / pk - 1)
    return dict(taken=int(taken), final=round(float(eq[-1] * 100), 1),
                cagr=round(float(cagr), 2), mdd=round(float(mdd * 100), 2),
                sharpe=round(float(sharpe), 2), calmar=round(float(cagr / abs(mdd * 100)), 2) if mdd < 0 else 0.0,
                exposure=round(float(exp_acc / max(nd, 1) * 100), 1))


def metrics_for(df, lo=START, hi=END, subs=True):
    """对给定交易集（已含 r2/bi_idx/ei_idx/path_obj）算全期 + 分段交易统计/组合。"""
    out = {}
    # 成熟 = 存在 T+2 收盘
    tr = df[df['r2'].notna()].copy()
    out.update(pair('', trade_stats(tr))) if False else None
    m = trade_stats(tr)
    out.update(m)
    out.update({'p_' + k: v for k, v in simulate(tr, lo, hi).items()})
    if subs:
        for lab, slo, shi in SUB:
            t = tr[(tr['buy_date'] >= slo) & (tr['buy_date'] <= shi) & (tr['ei_idx'].notna())]
            # 子区间模拟要求 exit 在区间内
            _m = np.array([(e is not None and dates[int(e)] <= shi) for e in t['ei_idx']], dtype=bool)
            t = t.loc[_m]
            s = trade_stats(t); p = simulate(t, slo, shi)
            out.update({f'{lab}_{k}': v for k, v in s.items()})
            out.update({f'{lab}_p_{k}': v for k, v in p.items()})
    return out


def pair(prefix, d):
    return {prefix + k: v for k, v in d.items()}


# ============ 基础候选：当前档位（含当前过热规则） ============
base = panel[panel['level'].isin(['满仓猛干', '轻仓尝试'])].copy()
base['_lv'] = np.where(base['level'] == '满仓猛干', 0, 1)
base = base.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True])
base['rank_all'] = base.groupby('sig_date').cumcount() + 1

# 检查与 fast_candidates 对齐
fast = pd.read_pickle(os.path.join(ROOT, 'research_opt', 'fast_candidates.pkl'))
# fmv 票池与 panel 同：panel 已是 fmv>=100 非ST；比较 base 候选数
fc = fast[(fast.sig_date >= START) & (fast.sig_date <= END) & (fast.code.isin(set(base.code)))]
print('[check] base rows=%d fast fmv-coded rows=%d; base dates=%d' % (len(base), len(fc), base.sig_date.nunique()), flush=True)
print('[check] base levels', base.level.value_counts().to_dict(), 'fast levels', fc.level.value_counts().to_dict(), flush=True)

# 当前其他过滤（不含 amt 闸门，用于逐百分点扫描；amt 是日级统一，不会改变日内排序）
def qmask(df, vr_min=2.0, vr_max=3.0, pos_max=0.9, ret_max=20.0, atr_max=0.0, amt_min=50.0,
          gap_min=None, fmv_min=100.0, verdicts=('出手', '谨慎出手'), rsi_max=None, chg20_max=None, pos250_max=None):
    m = (df.vol_ratio >= vr_min) & (df.vol_ratio <= vr_max) & (df.pos_in_60d <= pos_max)
    m &= df.ret60.notna() & (df.ret60 <= ret_max)
    if atr_max and atr_max > 0: m &= df.atr_pct <= atr_max
    if amt_min is not None and amt_min > 0: m &= df.amt_pct.notna() & (df.amt_pct >= amt_min)
    if gap_min is not None: m &= df.gap >= gap_min
    if fmv_min is not None and fmv_min > 0: m &= df.fmv >= fmv_min
    m &= df.verdict.isin(list(verdicts))
    if rsi_max is not None: m &= df.rsi6 <= rsi_max
    if chg20_max is not None: m &= df.chg20 <= chg20_max
    if pos250_max is not None: m &= df.pos_in_250d <= pos250_max
    return m


def pick_rank1(df, mask, top_n=10):
    """在已按 rank_all 排序的全量 base 中取 top_n 内、mask 通过、每日 rank1；返回成熟交易行。"""
    top = df[df['rank_all'] <= top_n].copy()
    p = top[mask.reindex(top.index).fillna(False).astype(bool)].copy()
    if len(p) == 0:
        return p
    p = p.sort_values(['buy_date', 'rank_all', 'sig_date'])
    # 每日 rank1 = 通过过滤的 rank_all 最小者
    p['rk'] = p.groupby('buy_date').cumcount() + 1
    return p[p['rk'] == 1].copy()


# 缓存 attach：对每个 variant 重新 attach 会很慢，改为只对 rank1 集按 (code,buy_date) 缓存
_ret_cache = {}
def attach_cached(df):
    if len(df) == 0:
        out = df.copy()
        out['r2'] = pd.Series(dtype=float); out['path_obj'] = pd.Series(dtype=object)
        out['bi_idx'] = pd.Series(dtype=float); out['ei_idx'] = pd.Series(dtype=float)
        return out
    # 复用 attach_return_and_path 的逻辑，但按 code 批量读取 close/open 已经存在 dict
    rows = []
    for row in df.itertuples(index=False):
        key = (row.code, row.buy_date)
        v = _ret_cache.get(key)
        if v is None:
            bo = open_map.get(key); bi = pos.get(row.buy_date)
            if bo is None or bi is None or bi + 2 >= len(dates): v = (np.nan, None, bi, None)
            else:
                ds = [dates[bi], dates[bi + 1], dates[bi + 2]]
                cs = [close_map.get((row.code, d)) for d in ds]
                if cs[2] is None: v = (np.nan, None, bi, None)
                else:
                    last = bo; path = {bi: 1.0}
                    for k, c in enumerate(cs):
                        if c is not None: last = c
                        path[bi + k] = last / bo
                    v = ((cs[2] / bo - 1) * 100, path, bi, bi + 2)
            _ret_cache[key] = v
        rows.append(v)
    out = df.copy().reset_index(drop=True)
    out['r2'] = [x[0] for x in rows]; out['path_obj'] = [x[1] for x in rows]
    out['bi_idx'] = [x[2] for x in rows]; out['ei_idx'] = [x[3] for x in rows]
    return out


# ============ 1) 量能闸门 0..100 ============
print('[gate] preparing daily rank1 without amt gate...', flush=True)
base_mask_noamt = qmask(base, amt_min=0)
r1_noamt = pick_rank1(base, base_mask_noamt, top_n=10)
r1_noamt = attach_cached(r1_noamt)
print('[gate] base rank1 (no amt) rows=%d; mature=%d' % (len(r1_noamt), r1_noamt.r2.notna().sum()), flush=True)

gate_rows = []
for th in range(0, 101):
    t = r1_noamt[r1_noamt.amt_pct.notna() & (r1_noamt.amt_pct >= th)].copy()
    m = metrics_for(t, subs=False)
    # 分段
    for lab, slo, shi in SUB:
        ts = t[(t.buy_date >= slo) & (t.buy_date <= shi)]
        # 分段 portfolio 从该段起点开始，要求 exit 在段内
        _m2 = np.array([(x is not None and dates[int(x)] <= shi) for x in ts['ei_idx']], dtype=bool)
        ts = ts.loc[_m2]
        st = trade_stats(ts); sp = simulate(ts, slo, shi)
        m.update({f'{lab}_{k}': v for k, v in st.items()})
        m.update({f'{lab}_p_{k}': v for k, v in sp.items()})
    gate_rows.append(dict(threshold=th, **m))
gate = pd.DataFrame(gate_rows)
gate.to_csv(os.path.join(OUT_DIR, 'gate_sweep.csv'), index=False, encoding='utf-8-sig')
print('[gate] saved %d rows' % len(gate), flush=True)
print(gate[['threshold', 'n', 'win', 'mean', 'pf', 't', 'p_cagr', 'p_mdd', 'p_sharpe', 'p_calmar', 'p_final']].iloc[[0, 20, 30, 40, 45, 50, 55, 60, 70, 80, 90, 100]].to_string(index=False), flush=True)

# ============ 2) 当前因子敏感性 ============
variants = []
# 基线 (threshold 50) 由 gate 表提供；variants 中记录 factor/value
def eval_variant(factor, value, mask=None, top_n=10, df=None):
    df = base if df is None else df
    if mask is None:
        mask = qmask(df, amt_min=50)
    ts = pick_rank1(df, mask, top_n=top_n)
    ts = attach_cached(ts)
    m = metrics_for(ts)
    return dict(factor=factor, value=value, **m)

t0 = time.time()
# topN
for k in [3, 5, 8, 10, 12, 15, 20, 30]:
    variants.append(eval_variant('top_n', k, qmask(base, amt_min=50), top_n=k))
# vol_ratio lower (max=3 fixed) & upper (min=2 fixed)
for x in [1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2, 2.4, 2.6, 2.8, 3.0]:
    if x < 3.0: variants.append(eval_variant('vr_min', x, qmask(base, vr_min=x, vr_max=3.0, amt_min=50)))
for x in [2.0, 2.2, 2.5, 2.8, 3.0, 3.5, 4.0, 5.0, 6.0, 99.0]:
    if x > 2.0: variants.append(eval_variant('vr_max', x, qmask(base, vr_min=2.0, vr_max=x, amt_min=50)))
# vr 2D grid (min<max)
for mn in [1.5, 1.8, 2.0, 2.2, 2.5, 2.8]:
    for mx in [2.5, 3.0, 3.5, 4.0, 5.0]:
        if mn < mx:
            variants.append(eval_variant('vr_range', f'{mn}-{mx}', qmask(base, vr_min=mn, vr_max=mx, amt_min=50)))
# pos60 max
for x in [0.5, 0.6, 0.7, 0.8, 0.85, 0.88, 0.9, 0.92, 0.95, 1.0]:
    variants.append(eval_variant('pos60_max', x, qmask(base, pos_max=x, amt_min=50)))
# ret60 max
for x in [10, 15, 18, 20, 22, 25, 30, 40, 60, 999]:
    variants.append(eval_variant('ret60_max', x, qmask(base, ret_max=x, amt_min=50)))
# ATR max (当前设为0=禁用)
for x in [0, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 8.0, 999]:
    variants.append(eval_variant('atr_max', x, qmask(base, atr_max=x, amt_min=50)))
# gap lower (竞价高开幅度下限；当前只要求>0)
for x in [0, 0.2, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0]:
    variants.append(eval_variant('gap_min', x, qmask(base, gap_min=x, amt_min=50)))
# fmv min (当前快照近似；当前100)
for x in [100, 150, 200, 300, 500]:
    variants.append(eval_variant('fmv_min', x, qmask(base, fmv_min=x, amt_min=50)))
# 仅出手 vs 出手+谨慎出手
variants.append(eval_variant('verdicts', '出手only', qmask(base, verdicts=('出手',), amt_min=50)))
variants.append(eval_variant('verdicts', 'both', qmask(base, verdicts=('出手', '谨慎出手'), amt_min=50)))
# extra candidate factors (only test if any improvement)
for x in [60, 65, 70, 75, 80]:
    variants.append(eval_variant('rsi6_max', x, qmask(base, rsi_max=x, amt_min=50)))
for x in [10, 15, 20, 25, 30]:
    variants.append(eval_variant('chg20_max', x, qmask(base, chg20_max=x, amt_min=50)))
for x in [0.7, 0.8, 0.9, 0.95, 1.0]:
    variants.append(eval_variant('pos250_max', x, qmask(base, pos250_max=x, amt_min=50)))
# 当前档位/评分闸门的收紧敏感性（只做收紧，不引入面板外新候选）
_base_m = qmask(base, amt_min=50)
for x in [60, 65, 70, 72, 75, 80, 82]:
    variants.append(eval_variant('score_min', x, _base_m & (base.score >= x)))
for x in [40, 50, 60, 70, 80, 85]:
    variants.append(eval_variant('band_hi_min', x, _base_m & (base.band_hi >= x)))
for x in [0.9, 1.0, 1.1, 1.2, 1.4, 1.6]:
    variants.append(eval_variant('rr_now_min', x, _base_m & (base.rr_now >= x)))
for x in [30, 35, 40, 45, 50, 55, 60]:
    variants.append(eval_variant('temp_min', x, _base_m & (base.temp >= x)))
for x in [-6, -2, 0, 2, 4]:
    variants.append(eval_variant('mkt_min', x, _base_m & (base.mkt >= x)))
# baseline row
baseline = eval_variant('baseline_current', 50, qmask(base, amt_min=50), top_n=10)
variants.append(baseline)
fac = pd.DataFrame(variants)
# 去重 (factor,value)
fac = fac.drop_duplicates(['factor', 'value'], keep='last') if False else fac
fac.to_csv(os.path.join(OUT_DIR, 'factor_sensitivity.csv'), index=False, encoding='utf-8-sig')
print('[factors] saved %d variants %.1fs' % (len(fac), time.time() - t0), flush=True)
print(fac.sort_values('p_sharpe', ascending=False).head(12)[['factor', 'value', 'n', 'win', 'mean', 'pf', 't', 'p_cagr', 'p_mdd', 'p_sharpe', 'p_calmar']].to_string(index=False), flush=True)

# ============ 3) 基线细项 ============
base_trades = attach_cached(pick_rank1(base, qmask(base, amt_min=50), top_n=10))
base_trades = base_trades[base_trades['r2'].notna()].copy()
base_trades.to_csv(os.path.join(OUT_DIR, 'baseline_trades_2021_2026.csv'), index=False, encoding='utf-8-sig')
summary = dict(baseline=baseline, gate_n=len(gate), factor_n=len(fac),
               gate_best_by_cagr=gate.sort_values('p_cagr', ascending=False).head(10)[['threshold','n','win','mean','pf','t','p_cagr','p_mdd','p_sharpe','p_calmar','p_final']].to_dict('records'),
               gate_best_by_sharpe=gate.sort_values('p_sharpe', ascending=False).head(10)[['threshold','n','win','mean','pf','t','p_cagr','p_mdd','p_sharpe','p_calmar','p_final']].to_dict('records'),
               gate_best_by_mean=gate.sort_values('mean', ascending=False).head(10)[['threshold','n','win','mean','pf','t','p_cagr','p_mdd','p_sharpe','p_calmar','p_final']].to_dict('records'),
               factor_best_by_cagr=fac.sort_values('p_cagr', ascending=False).head(15).to_dict('records'),
               factor_best_by_sharpe=fac.sort_values('p_sharpe', ascending=False).head(15).to_dict('records'),
               base_trades=len(base_trades), base_first=str(base_trades.buy_date.min()), base_last=str(base_trades.buy_date.max()))
with open(os.path.join(OUT_DIR, 'analysis_summary.json'), 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
print('[done] baseline', {k: baseline.get(k) for k in ['n','win','mean','pf','t','p_cagr','p_mdd','p_sharpe','p_calmar','p_final']}, flush=True)
