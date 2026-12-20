# -*- coding: utf-8 -*-
"""T+1..T+90 持有期 × 单票仓位 0–100% 网格 + 时间序列交叉验证（fmv≥100亿、无换手限制）

口径：
- 信号：最终 fmv100 S2 rank1（`research_opt/redteam_fmv100_S2.csv`，170 笔中 r90 已到期的共同 cohort）；
- 买：T+1 开盘（既有竞价确认后的开盘价）；卖：buy_date + h 个市场交易日收盘；h=1..90；
- 组合：单票仓位 w%（0,5,...,100；满仓/轻仓同权），最多 5 槽，先买后卖，不加杠杆；
  费 0.127%/笔；闲置现金不计息（与 fmv100 主表一致，便于隔离 h/w 影响）；
  **逐日以真实收盘价盯市（real-close，非线性插值；长持有期必须用此口径）**；
- 交叉验证：Train(2015–2021)/OOS(2022–2026) + 4 段 rolling walk-forward；选参用训练段，测试段只看表现；
- 共同 cohort：要求 r90 非空，避免长持有期被末尾数据截断造成样本不同；r_h 对缺失行按 NaN 跳过。
"""
import argparse
import json
import os
import sqlite3
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

FEE = 0.127
SLOTS = 5
W_GRID = list(range(0, 101, 5))
H_GRID = list(range(1, 91))
SIG_FILE = os.path.join(ROOT, 'research_opt', 'redteam_fmv100_S2.csv')
DB = os.path.join(ROOT, 'data', 'quant.db')
OUT_CSV = os.path.join(ROOT, 'research_opt', 'grid_t1_t90_pos_metrics.csv')
OUT_SIG = os.path.join(ROOT, 'research_opt', 'grid_t1_t90_signals.csv')
OUT_JSON = os.path.join(ROOT, 'research_opt', 'grid_t1_t90_summary.json')

RANGES = [
    ('full', '2015-01-05', '2026-12-18'),
    ('train_2015_2021', '2015-01-05', '2021-12-31'),
    ('oos_2022_2026', '2022-01-03', '2026-12-18'),
    ('wf1_train', '2015-01-05', '2018-12-28'), ('wf1_test', '2019-01-02', '2020-12-31'),
    ('wf2_train', '2015-01-05', '2020-12-31'), ('wf2_test', '2021-01-04', '2022-12-30'),
    ('wf3_train', '2015-01-05', '2022-12-30'), ('wf3_test', '2023-01-03', '2024-12-31'),
    ('wf4_train', '2015-01-05', '2024-12-31'), ('wf4_test', '2025-01-02', '2026-12-18'),
]
RANGE_DATES = {r[0]: (r[1], r[2]) for r in RANGES}

_G = {}


def load_signals():
    sig = pd.read_csv(SIG_FILE, dtype={'code': str}, low_memory=False)
    sig['code'] = sig['code'].str.zfill(6)
    sig = sig[sig['rk'] == 1].copy().sort_values(['buy_date', 'sig_date']).reset_index(drop=True)
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    dates = [str(r[0])[:10] for r in con.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
    pos = {d: i for i, d in enumerate(dates)}
    nd = len(dates)
    for h in range(1, 91):
        sig['r%d' % h] = np.nan
    sig['sid'] = np.arange(len(sig), dtype=int)
    paths = {}
    for code, g in sig.groupby('code'):
        rows = con.execute('select date,open,close from kline where code=? and date>=? order by date',
                           (code, '2014-01-01')).fetchall()
        omap = {str(r[0])[:10]: float(r[1]) for r in rows if r[1]}
        cmap = {str(r[0])[:10]: float(r[2]) for r in rows if r[2]}
        for ix, row in g.iterrows():
            bd = str(row['buy_date'])[:10]
            if bd not in pos or bd not in omap:
                continue
            i = pos[bd]
            bo = omap[bd]
            if bo <= 0:
                continue
            for h in range(1, 91):
                j = i + h
                if j < nd and dates[j] in cmap:
                    sig.at[ix, 'r%d' % h] = round((cmap[dates[j]] / bo - 1) * 100, 4)
            # 真实收盘逐日盯市路径：entry day close / 买入开盘价 ... 最多 90 个交易日（缺失日沿用上一收盘）
            path = {}
            last = bo
            for k in range(0, 91):
                j = i + k
                if j < nd and dates[j] in cmap:
                    last = cmap[dates[j]]
                path[j] = last / bo
            paths[int(sig.at[ix, 'sid'])] = path
    con.close()
    return dates, sig, paths


def load_signals_with_check():
    orig = pd.read_csv(SIG_FILE, dtype={'code': str}, low_memory=False)
    orig['code'] = orig['code'].str.zfill(6)
    orig = orig[orig['rk'] == 1].copy()
    dates, sig, paths = load_signals()
    # compare first 10 returns (rounding difference allowed)
    if len(orig) == len(sig):
        for h in range(1, 11):
            d = (pd.to_numeric(orig['r%d' % h], errors='coerce').values - sig['r%d' % h].values)
            d = np.abs(d[np.isfinite(d)])
            if len(d):
                print('r%d max diff recompute vs cache: %.4f' % (h, float(d.max())), flush=True)
    return dates, sig, paths


def _range_indices(dates, name):
    lo, hi = RANGE_DATES[name]
    si = next(i for i, d in enumerate(dates) if d >= lo)
    ei = max(i for i, d in enumerate(dates) if d <= hi)
    return si, ei


def _trade_stats_for(sig, dates, h, name):
    si, ei = _range_indices(dates, name)
    bd = sig['buy_date'].astype(str).str[:10]
    # buy_date index; use position map from calendar via searchsorted
    arr = np.array(dates)
    idx = np.searchsorted(arr, bd.values)
    mask = (idx >= si) & (idx <= ei) & np.isfinite(sig['r%d' % h].values)
    x = sig.loc[mask, 'r%d' % h].astype(float).values - FEE
    if len(x) == 0:
        return dict(n_sig=0, win=None, mean=None, median=None, pf=None, pl=None, t=None)
    w = x[x > 0]; l = x[x <= 0]
    sd = x.std(ddof=1) if len(x) > 1 else 0
    return dict(n_sig=int(len(x)), win=round(float((x > 0).mean() * 100), 1),
                mean=round(float(x.mean()), 3), median=round(float(np.median(x)), 3),
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(l) and l.mean() != 0 else None,
                t=round(float(x.mean() / (sd / len(x) ** 0.5)), 2) if sd > 0 else None)


def simulate(dates, events, paths, h, w, name, slots=SLOTS, fee=FEE):
    """真实收盘价逐日盯市组合模拟（比线性盯市更准确，尤其长持有期）。
    events={buy_idx: [(isfull, exit_idx, sid), ...]}；paths[sid]={day_idx: close/entry_open}。
    """
    si, ei = _range_indices(dates, name)
    if w <= 0:
        return dict(taken=0, final=100.0, cagr=0.0, mdd=0.0, sharpe=0.0, calmar=0.0)
    eqv = 1.0
    cash = 1.0
    posl = []
    eqs = [1.0]
    taken = 0
    for j in range(si, ei + 1):
        ev = events.get(j)
        if ev:
            for isf, ex, sid in ev:
                if len(posl) >= slots:
                    break
                alloc = min(eqv * (w / 100.0), cash)
                if alloc <= 1e-12:
                    continue
                posl.append([ex, alloc, sid])
                cash -= alloc
                taken += 1
        mv = 0.0
        k = 0
        while k < len(posl):
            ex, al, sid = posl[k]
            if ex <= j:
                cash += al * (paths[sid][ex] - fee / 100.0)
                posl.pop(k)
            else:
                mv += al * paths[sid].get(j, 1.0)
                k += 1
        eqv = cash + mv
        eqs.append(eqv)
    eq = np.asarray(eqs, dtype=float)
    n_days = len(eq) - 1
    cagr = (eq[-1] ** (252.0 / n_days) - 1) * 100 if n_days > 0 and eq[-1] > 0 else 0.0
    rr = np.diff(eq) / eq[:-1]
    sd = rr.std(ddof=1) if len(rr) > 1 else 0.0
    sharpe = (rr.mean() / sd * (252 ** 0.5)) if sd > 0 else 0.0
    pk = 1.0; mdd = 0.0
    for v in eq:
        if v > pk: pk = v
        dd = v / pk - 1
        if dd < mdd: mdd = dd
    calmar = (cagr / abs(mdd * 100)) if mdd < 0 else 0.0
    return dict(taken=int(taken), final=round(float(eq[-1] * 100), 1),
                cagr=round(float(cagr), 2), mdd=round(float(mdd * 100), 2),
                sharpe=round(float(sharpe), 2), calmar=round(float(calmar), 2))


def _worker_init(dates, sig_records, paths):
    _G['dates'] = dates
    _G['sig'] = pd.DataFrame(sig_records)
    _G['paths'] = paths


def _eval_h(h):
    dates = _G['dates']; sig = _G['sig']; t0 = time.time()
    rows = []
    # events by buy-date index, for every day (range filtering happens in simulate via day indices)
    arr = np.array(dates)
    bd = sig['buy_date'].astype(str).str[:10].values
    bidx = np.searchsorted(arr, bd)
    rets = pd.to_numeric(sig['r%d' % h], errors='coerce').values
    levels = sig['level'].values
    events = {}
    sids = sig['sid'].values.astype(int)
    for i in range(len(sig)):
        if not np.isfinite(rets[i]):
            continue
        events.setdefault(int(bidx[i]), []).append((levels[i] == '满仓猛干', int(bidx[i] + h), int(sids[i])))
    for name, _, _ in RANGES:
        ts = _trade_stats_for(sig, dates, h, name)
        for w in W_GRID:
            pm = simulate(dates, events, _G['paths'], h, w, name)
            rows.append(dict(h=h, w=w, range=name, **ts, **pm))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=min(16, os.cpu_count() or 4))
    a = ap.parse_args()
    t0 = time.time()
    print('[grid] loading signals & forward returns...', flush=True)
    dates, sig_all, paths = load_signals_with_check()
    mature = sig_all[sig_all['r90'].notna()].copy().reset_index(drop=True)
    paths_m = {int(s): paths[int(s)] for s in mature['sid'].values}
    print('[grid] all rank1 signals=%d, mature(r90 notna)=%d, dates=%d' % (len(sig_all), len(mature), len(dates)), flush=True)
    sig_all.to_csv(OUT_SIG, index=False, encoding='utf-8-sig')
    # for validation only: baseline h3 w50 all signals vs existing numbers
    print('[grid] mature date range:', mature.buy_date.min(), mature.buy_date.max(), flush=True)
    print('[grid] r90 non-null by buy year:', mature.groupby(mature.buy_date.str[:4]).size().to_dict(), flush=True)
    recs = mature.to_dict('records')
    rows = []
    if a.workers <= 1:
        _worker_init(dates, recs, paths_m)
        for h in H_GRID:
            rows.extend(_eval_h(h))
            print('[grid] h=%d done %.1fs' % (h, time.time() - t0), flush=True)
    else:
        with ProcessPoolExecutor(max_workers=a.workers, initializer=_worker_init, initargs=(dates, recs, paths_m)) as ex:
            futs = {ex.submit(_eval_h, h): h for h in H_GRID}
            for k, fut in enumerate(as_completed(futs)):
                try:
                    rows.extend(fut.result())
                except Exception as e:
                    print('[grid] h=%s ERR %r' % (futs[fut], e), flush=True)
                if (k + 1) % 10 == 0:
                    print('[grid] %d/%d h done, %.1fs' % (k + 1, len(H_GRID), time.time() - t0), flush=True)
    g = pd.DataFrame(rows)
    g.to_csv(OUT_CSV, index=False, encoding='utf-8-sig')
    print('[grid] saved %s rows=%d (%.1fs)' % (OUT_CSV, len(g), time.time() - t0), flush=True)
    # ---- analysis ----
    summary = {}
    full = g[g['range'] == 'full'].copy()
    # 排除低仓位假高夏普（只投 5% 也能高 Sharpe 但 CAGR 极低）与覆盖不足的组合
    valid_full = full[(full['w'] >= 20) & (full['taken'] >= 150)].copy()
    for metric, asc in [('sharpe', False), ('calmar', False), ('cagr', False), ('mdd', True), ('win', False), ('mean', False)]:
        col = metric if metric in valid_full.columns else metric
        top = valid_full.sort_values(col, ascending=asc).head(20) if col in valid_full.columns else pd.DataFrame()
        print('\n=== full top by %s ===' % metric)
        if len(top):
            print(top[['h', 'w', 'n_sig', 'win', 'mean', 'pf', 't', 'taken', 'final', 'cagr', 'mdd', 'sharpe', 'calmar']].to_string(index=False))
        summary['full_top_' + metric] = top.to_dict('records') if len(top) else []
    # CV stability: pivot each wf test fold
    for fold in ['wf1', 'wf2', 'wf3', 'wf4']:
        x = g[g['range'] == fold + '_test'].set_index(['h', 'w'])['sharpe']
        full.loc[:, fold + '_test_sharpe'] = [float(x.get((h, w), np.nan)) for h, w in zip(full['h'], full['w'])]
        xc = g[g['range'] == fold + '_test'].set_index(['h', 'w'])['cagr']
        full.loc[:, fold + '_test_cagr'] = [float(xc.get((h, w), np.nan)) for h, w in zip(full['h'], full['w'])]
    # note: 'full' includes w=0; add stability for all
    full['cv_med_sharpe'] = full[[c for c in full.columns if c.endswith('_test_sharpe')]].median(axis=1)
    full['cv_med_cagr'] = full[[c for c in full.columns if c.endswith('_test_cagr')]].median(axis=1)
    full['cv_pos_folds'] = (full[[c for c in full.columns if c.endswith('_test_cagr')]] > 0).sum(axis=1)
    cvtab = full[(full['w'] >= 20) & (full['taken'] >= 150) & (full['cagr'] > 0) & (full['sharpe'] > 0) & (full['cv_pos_folds'] >= 3)].sort_values(['cv_med_sharpe', 'sharpe'], ascending=False).head(30)
    print('\n=== full+CV stability top 30 by median test-fold Sharpe ===')
    print(cvtab[['h', 'w', 'win', 'mean', 'pf', 'sharpe', 'cagr', 'mdd', 'cv_med_sharpe', 'cv_med_cagr', 'cv_pos_folds']].to_string(index=False))
    full.to_csv(os.path.join(ROOT, 'research_opt', 'grid_t1_t90_full_analysis.csv'), index=False, encoding='utf-8-sig')
    summary['cv_top'] = cvtab[['h', 'w', 'win', 'mean', 'pf', 'sharpe', 'cagr', 'mdd', 'cv_med_sharpe', 'cv_med_cagr', 'cv_pos_folds']].to_dict('records')
    # walk-forward selection: train chooses by sharpe (with w>=10,w<=100, taken>=30); report test of that choice
    wf_sel = []
    for fold in ['wf1', 'wf2', 'wf3', 'wf4']:
        tr = g[(g['range'] == fold + '_train') & (g['w'] >= 20) & (g['taken'] >= 15)].copy()
        for crit in ['sharpe', 'calmar']:
            pick = tr.sort_values(crit, ascending=False).iloc[0] if len(tr) else None
            if pick is None:
                continue
            te = g[(g['range'] == fold + '_test') & (g['h'] == pick['h']) & (g['w'] == pick['w'])].iloc[0]
            wf_sel.append(dict(fold=fold, crit=crit, h=int(pick['h']), w=int(pick['w']),
                               train_sharpe=float(pick['sharpe']), train_cagr=float(pick['cagr']),
                               train_mdd=float(pick['mdd']), train_n=int(pick['taken']),
                               test_sharpe=float(te['sharpe']), test_cagr=float(te['cagr']),
                               test_mdd=float(te['mdd']), test_n=int(te['taken']),
                               test_win=float(te['win']) if pd.notna(te['win']) else None,
                               test_mean=float(te['mean']) if pd.notna(te['mean']) else None))
    wfs = pd.DataFrame(wf_sel)
    print('\n=== walk-forward selection (train only) ===')
    print(wfs.to_string(index=False) if len(wfs) else 'none')
    wfs.to_csv(os.path.join(ROOT, 'research_opt', 'grid_t1_t90_walkforward_selection.csv'), index=False, encoding='utf-8-sig')
    summary['walkforward_selection'] = wfs.to_dict('records') if len(wfs) else []
    summary['n_all'] = int(len(sig_all)); summary['n_mature'] = int(len(mature))
    summary['maturity'] = {'min_buy': str(mature.buy_date.min()), 'max_buy': str(mature.buy_date.max())}
    summary['ranges'] = {k: list(v) for k, v in RANGE_DATES.items()}
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
    print('\n[grid] DONE %.1fs; summary %s' % (time.time() - t0, OUT_JSON), flush=True)


if __name__ == '__main__':
    main()
