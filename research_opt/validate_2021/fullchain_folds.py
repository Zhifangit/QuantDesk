# -*- coding: utf-8 -*-
"""真正的时间序列 walk-forward（2021–2026）：
对同一张 155,520 组合联合网格，按 2021→2026 逐年滚动：
  fold1: train 2021-2022 → test 2023
  fold2: train 2021-2023 → test 2024
  fold3: train 2021-2024 → test 2025
  fold4: train 2021-2025 → test 2026
每折只在训练段选参数（分别按 Sharpe / Calmar / CAGR），再只看下一年测试段结果；
同时报告 fixed 基线、固定稳健候选（amt42/top15/vr1.8-3.0/atr5.5/ret26）的逐年表现。
只读研究，不改业务代码。
"""
import os, sys, json, time, pickle
from concurrent.futures import ProcessPoolExecutor, as_completed
import numpy as np
import pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'validate_2021')
if OUT not in sys.path: sys.path.insert(0, OUT)
import fullchain_grid as fg  # noqa: E402

PREP = os.path.join(OUT, 'fullchain_base_prepared.pkl')
FOLDS = [
    ('f1', '2021-01-04', '2022-12-31', '2023-01-01', '2023-12-31'),
    ('f2', '2021-01-04', '2023-12-31', '2024-01-01', '2024-12-31'),
    ('f3', '2021-01-04', '2024-12-31', '2025-01-01', '2025-12-31'),
    ('f4', '2021-01-04', '2025-12-31', '2026-01-01', '2026-12-18'),
]
ROBUST = dict(amt_min=42.0, top_n=15, vr_min=1.8, vr_max=3.0, pos60_max=0.9, atr_max=5.5, ret60_max=26.0)
BASE = dict(amt_min=50.0, top_n=10, vr_min=2.0, vr_max=3.0, pos60_max=0.9, atr_max=0.0, ret60_max=20.0)


def init(prep):
    fg.init_worker(prep)


def _eval_window(sel, lo, hi):
    bi = fg._G['bi']; ex = fg._G['exit']
    s = sel[(bi[sel] >= lo) & (ex[sel] <= hi)]
    if len(s) == 0: return None
    old_si, old_ei = fg._G['si'], fg._G['ei']
    fg._G['si'] = lo; fg._G['ei'] = hi
    try:
        return fg._eval_sel(s)
    finally:
        fg._G['si'] = old_si; fg._G['ei'] = old_ei


def worker_fold(task, bounds):
    vr_min, vr_max, pos_max, atr_max, ret_max = task
    vr = fg._G['vol_ratio']; pos = fg._G['pos_in_60d']; atr = fg._G['atr_pct']; ret = fg._G['ret60']
    rank = fg._G['rank_all']; vb = fg._G['verdict_buy']; amt = fg._G['amt_pct']; bi = fg._G['bi']; ex = fg._G['exit']
    m = ((vr >= vr_min) & (vr <= vr_max) & (pos <= pos_max) & np.isfinite(ret) & (ret <= ret_max) &
         vb & np.isfinite(amt))
    if atr_max > 0 and atr_max < 999: m &= (atr <= atr_max)
    if not m.any(): return []
    lo1, hi1, lo2, hi2 = bounds
    rows = []
    for tn in fg.TOPN:
        idx = np.flatnonzero(m & (rank <= tn))
        if len(idx) == 0: continue
        d = bi[idx]; first = idx[np.r_[True, d[1:] != d[:-1]]]
        cache = {}
        for amt_min in fg.AMOUNTS:
            sel = first[amt[first] >= amt_min]
            if len(sel) == 0: continue
            key = sel.tobytes()
            if key not in cache:
                a = _eval_window(sel, lo1, hi1); b = _eval_window(sel, lo2, hi2)
                cache[key] = (a, b)
            a, b = cache[key]
            if a is None or b is None: continue
            rows.append((amt_min, tn, vr_min, vr_max, pos_max, atr_max, ret_max,
                         a[0], a[2], a[3], a[4], a[5], a[6], a[7], a[8], a[9], a[10],
                         b[0], b[2], b[3], b[4], b[5], b[6], b[7], b[8], b[9], b[10]))
    return rows


def main():
    with open(PREP, 'rb') as fh: prep0 = pickle.load(fh)
    dates = prep0['dates']; pos = {d: i for i, d in enumerate(dates)}
    bounds = []
    for _, a1, a2, b1, b2 in FOLDS:
        lo1 = next(i for i, d in enumerate(dates) if d >= a1); hi1 = max(i for i, d in enumerate(dates) if d <= a2)
        lo2 = next(i for i, d in enumerate(dates) if d >= b1); hi2 = max(i for i, d in enumerate(dates) if d <= b2)
        bounds.append((lo1, hi1, lo2, hi2))
    tasks = [(vr0, vr1, p, at, rt) for (vr0, vr1) in fg.VRV for p in fg.POSV for at in fg.ATRV for rt in fg.RETV]
    cols = ['amt_min', 'top_n', 'vr_min', 'vr_max', 'pos60_max', 'atr_max', 'ret60_max',
            'n_tr', 'mean_tr', 'pf_tr', 't_tr', 'taken_tr', 'final_tr', 'cagr_tr', 'mdd_tr', 'sharpe_tr', 'calmar_tr',
            'n_te', 'mean_te', 'pf_te', 't_te', 'taken_te', 'final_te', 'cagr_te', 'mdd_te', 'sharpe_te', 'calmar_te']
    t0 = time.time(); allrows = []; done = 0
    total = len(tasks)
    with ProcessPoolExecutor(max_workers=18, initializer=init, initargs=(PREP,)) as ex:
        for fi, (_, a1, a2, b1, b2) in enumerate(FOLDS):
            futs = [ex.submit(worker_fold, t, bounds[fi]) for t in tasks]
            frows = []
            for fut in as_completed(futs):
                try: frows.extend(fut.result())
                except Exception as e: print('[fold] worker err', repr(e), flush=True)
            df = pd.DataFrame(frows, columns=cols)
            df.to_pickle(os.path.join(OUT, 'fold_%s_results.pkl' % FOLDS[fi][0]))
            allrows.append((FOLDS[fi][0], df))
            print('[fold] %s rows=%d elapsed=%.1fs' % (FOLDS[fi][0], len(df), time.time() - t0), flush=True)

    # 汇总选择
    summaries = []
    def sel_row(df, crit):
        q = df[(df.n_tr >= 20) & (df.mdd_tr >= -25)].copy()
        if crit == 'sharpe': q = q.sort_values('sharpe_tr', ascending=False)
        elif crit == 'calmar': q = q.sort_values('calmar_tr', ascending=False)
        else: q = q.sort_values('cagr_tr', ascending=False)
        return q.iloc[0] if len(q) else None
    for fi, (fid, a1, a2, b1, b2) in enumerate(FOLDS):
        df = allrows[fi][1]
        print('\n===== %s train %s..%s -> test %s..%s rows=%d =====' % (fid, a1, a2, b1, b2, len(df)), flush=True)
        for crit in ['sharpe', 'calmar', 'cagr']:
            r = sel_row(df, crit)
            if r is None: continue
            print('pick[%s] params amt=%g topN=%g vr=%g-%g pos=%.2f atr=%g ret=%g | train n=%d CAGR=%.1f Sharpe=%.2f Calmar=%.2f MDD=%.1f || TEST n=%d CAGR=%.1f MDD=%.1f Sharpe=%.2f Calmar=%.2f win=%.1f mean=%.2f' % (
                crit, r.amt_min, r.top_n, r.vr_min, r.vr_max, r.pos60_max, r.atr_max, r.ret60_max,
                r.n_tr, r.cagr_tr, r.sharpe_tr, r.calmar_tr, r.mdd_tr, r.n_te, r.cagr_te, r.mdd_te, r.sharpe_te, r.calmar_te, r.get('win_tr', np.nan), r.mean_te), flush=True)
            summaries.append(dict(fold=fid, crit=crit, **{k: float(r[k]) if isinstance(r[k], (np.floating, np.integer)) else r[k] for k in cols}))
        # fixed baseline / robust param test rows (same fold grid)
        for nm, p in [('baseline_fixed', BASE), ('robust_fixed', ROBUST)]:
            z = df[(df.amt_min == p['amt_min']) & (df.top_n == p['top_n']) & (df.vr_min == p['vr_min']) & (df.vr_max == p['vr_max']) & (df.pos60_max == p['pos60_max']) & (df.atr_max == p['atr_max']) & (df.ret60_max == p['ret60_max'])]
            if len(z):
                r = z.iloc[0]
                print('  %s: train n=%d CAGR=%.1f Sharpe=%.2f MDD=%.1f | TEST n=%d CAGR=%.1f MDD=%.1f Sharpe=%.2f Calmar=%.2f' % (nm, r.n_tr, r.cagr_tr, r.sharpe_tr, r.mdd_tr, r.n_te, r.cagr_te, r.mdd_te, r.sharpe_te, r.calmar_te), flush=True)
        # count configs beating baseline on test CAGR & sharpe
        b = df[(df.amt_min == 50) & (df.top_n == 10) & (df.vr_min == 2) & (df.vr_max == 3) & (df.pos60_max == .9) & (df.atr_max == 0) & (df.ret60_max == 20)]
        if len(b):
            b = b.iloc[0]; q = df[df.n_te >= 15]
            print('  test n=%d: %% beat base CAGR %.1f, Sharpe %.1f, both %.1f' % (
                len(q), (q.cagr_te > b.cagr_te).mean() * 100, (q.sharpe_te > b.sharpe_te).mean() * 100,
                ((q.cagr_te > b.cagr_te) & (q.sharpe_te > b.sharpe_te)).mean() * 100), flush=True)
    with open(os.path.join(OUT, 'fullchain_walkforward_summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summaries, f, ensure_ascii=False, indent=1, default=str)
    print('[wf] DONE %.1fs' % (time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
