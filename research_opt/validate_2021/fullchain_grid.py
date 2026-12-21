# -*- coding: utf-8 -*-
"""全链路联合网格（2021-01-01..2026-12-18，fmv100 主板非ST）。

扫描（不是单因子）：
  量能分位 amt_min: 18 档
  topN: 6 档
  ret60_max: 9 档
  vol_ratio 区间: 8 档
  pos60_max: 5 档
  atr_max: 4 档（0=关闭）
= 155,520 组合。每个组合完整执行：
  按 (满仓优先, score 降序, code) 排名 → 取 topN → 质量过滤(含 amt/ret/vr/pos/atr)
  → 竞价 verdict in (出手,谨慎出手) → 每日 rank1 → T+1 开盘买/T+2 收盘卖
  → 费 0.127% / 50%×5槽 / 真实收盘逐日盯市 / 闲置现金0息。
固定：fmv≥100亿、竞价 gap/zone 现行规则、T+2、5槽、50%、过热规则现行。

只做研究，不改业务代码；输出 research_opt/validate_2021/fullchain_grid_results.pkl/.csv.gz。
并行：ProcessPoolExecutor；每个任务处理一个 (vr,pos,atr,ret) 行级组合并遍历 topN×amt。
"""
import os, sys, json, time, sqlite3, argparse, pickle
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'validate_2021'); DB = os.path.join(ROOT, 'data', 'quant.db')
START, END = '2021-01-01', '2026-12-18'
FEE = 0.127; SLOTS = 5; W = 50.0
AMOUNTS = [0, 20, 30, 35, 40, 42, 44, 45, 46, 48, 50, 52, 54, 55, 56, 58, 60, 70]
TOPN = [6, 8, 10, 12, 15, 20]
RETV = [18, 20, 22, 24, 25, 26, 28, 30, 999]
VRV = [(2.0, 3.0), (1.8, 5.0), (1.8, 4.0), (1.8, 3.0), (2.0, 4.0), (2.0, 5.0), (2.0, 6.0), (1.5, 5.0)]
POSV = [0.85, 0.90, 0.92, 0.95, 1.0]
ATRV = [0.0, 4.5, 5.0, 5.5]
PREP = os.path.join(OUT, 'fullchain_base_prepared.pkl')
_G = {}


def prepare():
    if os.path.exists(PREP):
        return
    panel = pd.read_pickle(os.path.join(OUT, 'panel.pkl'))
    base = panel[panel.level.isin(['满仓猛干', '轻仓尝试'])].copy()
    base['_lv'] = np.where(base.level == '满仓猛干', 0, 1)
    base = base.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True]).reset_index(drop=True)
    base['rank_all'] = base.groupby('sig_date').cumcount() + 1
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    all_dates = [str(r[0])[:10] for r in con.execute("select distinct date from kline where (code like '60%' or code like '00%') order by date")]
    dates = [d for d in all_dates if '2020-12-01' <= d <= END]
    pos = {d: i for i, d in enumerate(dates)}
    close_map, open_map = {}, {}
    for code in sorted(base.code.unique()):
        for d, o, c in con.execute('select date,open,close from kline where code=? and date>=? and date<=?', (code, '2020-12-01', END)):
            d = str(d)[:10]
            if o and o > 0: open_map[(code, d)] = float(o)
            if c and c > 0: close_map[(code, d)] = float(c)
    con.close()
    n = len(base)
    r2 = np.full(n, np.nan); bi_arr = np.full(n, -1, dtype=np.int32); exit_arr = np.full(n, -1, dtype=np.int32)
    p0 = np.ones(n); p1 = np.ones(n); p2 = np.ones(n)
    for i, row in enumerate(base.itertuples(index=False)):
        code = row.code; bd = row.buy_date; b = pos.get(bd); bo = open_map.get((code, bd))
        if b is None or bo is None or b + 2 >= len(dates): continue
        bi_arr[i] = b; exit_arr[i] = b + 2
        cs = [close_map.get((code, dates[b + k])) for k in (0, 1, 2)]
        last = bo; vals = []
        for k, c in enumerate(cs):
            if c is not None: last = c
            vals.append(last / bo)
        p0[i], p1[i], p2[i] = vals
        if cs[2] is not None: r2[i] = (cs[2] / bo - 1) * 100
    si = int(next(i for i, d in enumerate(dates) if d >= START)); ei = int(max(i for i, d in enumerate(dates) if d <= END))
    out = dict(code=base.code.values, sig_date=base.sig_date.values, buy_date=base.buy_date.values,
               score=base.score.values.astype(float), rank_all=base.rank_all.values.astype(np.int16),
               vol_ratio=base.vol_ratio.values.astype(float), pos_in_60d=base.pos_in_60d.values.astype(float),
               ret60=base.ret60.values.astype(float), atr_pct=base.atr_pct.values.astype(float),
               amt_pct=base.amt_pct.values.astype(float),
               verdict_buy=base.verdict.isin(['出手', '谨慎出手']).values,
               r2=r2, bi=bi_arr, exit=exit_arr, p0=p0, p1=p1, p2=p2,
               si=si, ei=ei, dates=dates)
    with open(PREP, 'wb') as f:
        pickle.dump(out, f, protocol=4)
    print('[prep] base=%d rows; si=%s(%d) ei=%s(%d); prep saved' % (n, dates[si], si, dates[ei], ei), flush=True)


def init_worker(prep_path):
    with open(prep_path, 'rb') as f: d = pickle.load(f)
    _G.update(d)


def _eval_sel(sel):
    """对已选出的每日 rank1 行（按 bi 升序）算 T+2 单笔统计与 50%×5槽真实收盘组合。"""
    r2 = _G['r2']; bi = _G['bi']; ex = _G['exit']; p0 = _G['p0']; p1 = _G['p1']; p2 = _G['p2']; si = int(_G['si']); ei = int(_G['ei'])
    valid = np.isfinite(r2[sel])
    r = r2[sel][valid]
    if len(r) == 0:
        return None
    net = r - FEE
    w = net[net > 0]; l = net[net <= 0]
    sd = float(net.std(ddof=1)) if len(net) > 1 else 0.0
    win = float((net > 0).mean() * 100); mean = float(net.mean())
    pf = float(w.sum() / abs(l.sum())) if len(w) and len(l) and abs(l.sum()) > 1e-12 else None
    tstat = float(net.mean() / (sd / len(net) ** 0.5)) if sd > 0 else None
    # 只保留成熟交易做组合；按 bi 升序（sel 本来就按 bi）
    s = sel[valid]
    # 每日 rank1 一天最多一笔，按 bi 升序；用指针遍历
    eqv = cash = 1.0; prev = 1.0; peak = 1.0; mdd = 0.0; sr_sum = 0.0; sr_sq = 0.0; cnt = 0; taken = 0
    posl = []; ptr = 0; ns = len(s)
    for j in range(si, ei + 1):
        while ptr < ns and int(bi[s[ptr]]) == j:
            idx = int(s[ptr]); al = min(eqv * W / 100.0, cash)
            if al > 1e-12:
                posl.append([int(ex[idx]), al, idx, int(bi[idx])]); cash -= al; taken += 1
            ptr += 1
        mv = 0.0; k = 0
        while k < len(posl):
            xx, al, idx, b = posl[k]
            if xx <= j:
                cash += al * (p2[idx] - FEE / 100.0); posl.pop(k)
            else:
                ratio = p0[idx] if j == b else (p1[idx] if j == b + 1 else p2[idx])
                mv += al * ratio; k += 1
        eqv = cash + mv
        if j > si and prev > 0:
            rr = eqv / prev - 1.0; sr_sum += rr; sr_sq += rr * rr; cnt += 1
        if eqv > peak: peak = eqv
        dd = eqv / peak - 1.0
        if dd < mdd: mdd = dd
        prev = eqv
    nd = max(cnt, 1)
    cagr = (eqv ** (252.0 / nd) - 1) * 100 if nd > 0 and eqv > 0 else 0.0
    var = sr_sq / nd - (sr_sum / nd) ** 2 if nd > 0 else 0.0
    sd2 = (var * nd / (nd - 1)) ** 0.5 if nd > 1 and var > 0 else 0.0
    sharpe = (sr_sum / nd) / sd2 * (252 ** 0.5) if sd2 > 0 else 0.0
    calmar = cagr / abs(mdd * 100) if mdd < 0 else 0.0
    return (len(net), round(win, 2), round(mean, 4),
            round(pf, 3) if pf is not None else None,
            round(tstat, 3) if tstat is not None else None,
            taken, round(float(eqv * 100), 2), round(float(cagr), 3),
            round(float(mdd * 100), 3), round(float(sharpe), 3), round(float(calmar), 3))


def worker(task):
    vr_min, vr_max, pos_max, atr_max, ret_max = task
    vr = _G['vol_ratio']; pos = _G['pos_in_60d']; atr = _G['atr_pct']; ret = _G['ret60']
    rank = _G['rank_all']; vb = _G['verdict_buy']; amt = _G['amt_pct']; bi = _G['bi']
    m = ((vr >= vr_min) & (vr <= vr_max) & (pos <= pos_max) & np.isfinite(ret) & (ret <= ret_max) &
         vb & np.isfinite(amt))
    if atr_max > 0 and atr_max < 999: m &= (atr <= atr_max)
    if not m.any(): return []
    rows = []
    for tn in TOPN:
        idx = np.flatnonzero(m & (rank <= tn))
        if len(idx) == 0: continue
        d = bi[idx]
        first = idx[np.r_[True, d[1:] != d[:-1]]]
        cache = {}
        for amt_min in AMOUNTS:
            sel = first[amt[first] >= amt_min]
            if len(sel) == 0: continue
            key = sel.tobytes()
            if key in cache:
                ev = cache[key]
            else:
                ev = _eval_sel(sel); cache[key] = ev
            if ev is None: continue
            n, win, mean, pf, tstat, taken, final, cagr, mdd, sharpe, calmar = ev
            rows.append((amt_min, tn, vr_min, vr_max, pos_max, atr_max, ret_max, n, win, mean, pf, tstat,
                         taken, final, cagr, mdd, sharpe, calmar))
    return rows


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--workers', type=int, default=18); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(); prepare(); t0 = time.time()
    tasks = [(vr0, vr1, p, at, rt) for (vr0, vr1) in VRV for p in POSV for at in ATRV for rt in RETV]
    if a.limit: tasks = tasks[:a.limit]
    print('[grid] tasks=%d total_combos=%d workers=%d' % (len(tasks), len(tasks) * len(TOPN) * len(AMOUNTS), a.workers), flush=True)
    allrows = []; done = 0
    cols = ['amt_min', 'top_n', 'vr_min', 'vr_max', 'pos60_max', 'atr_max', 'ret60_max', 'n', 'win', 'mean', 'pf', 't',
            'taken', 'final', 'cagr', 'mdd', 'sharpe', 'calmar']
    with ProcessPoolExecutor(max_workers=a.workers, initializer=init_worker, initargs=(PREP,)) as ex:
        futs = {ex.submit(worker, t): t for t in tasks}
        for fut in as_completed(futs):
            try: allrows.extend(fut.result())
            except Exception as e: print('[grid] worker err', futs[fut], repr(e), flush=True)
            done += 1
            if done % 50 == 0 or done == len(tasks):
                print('[grid] tasks %d/%d rows=%d elapsed=%.1fs' % (done, len(tasks), len(allrows), time.time() - t0), flush=True)
    df = pd.DataFrame(allrows, columns=cols)
    tag = 'fullchain_grid_results' if not a.limit else 'fullchain_grid_limit%d' % a.limit
    df.to_pickle(os.path.join(OUT, tag + '.pkl'))
    if not a.limit:
        df.to_csv(os.path.join(OUT, tag + '.csv.gz'), index=False, encoding='utf-8-sig', compression='gzip')
        # quick baseline check
        b = df[(df.amt_min == 50) & (df.top_n == 10) & (df.vr_min == 2.0) & (df.vr_max == 3.0) & (df.pos60_max == .90) & (df.atr_max == 0) & (df.ret60_max == 20)]
        print('[grid] baseline row:', b[['n','win','mean','pf','t','final','cagr','mdd','sharpe','calmar']].to_dict('records'), flush=True)
        q = df[df.n >= 80].copy()
        q['rank_cagr'] = q.cagr.rank(ascending=False); q['rank_sharpe'] = q.sharpe.rank(ascending=False); q['rank_calmar'] = q.calmar.rank(ascending=False)
        print('[grid] n>=80 combos:', len(q), 'best cagr:', q.sort_values('cagr', ascending=False).head(5)[cols].to_dict('records'), flush=True)
        print('[grid] best sharpe:', q.sort_values('sharpe', ascending=False).head(5)[['amt_min','top_n','vr_min','vr_max','pos60_max','atr_max','ret60_max','n','win','mean','pf','cagr','mdd','sharpe','calmar']].to_dict('records'), flush=True)
    print('[grid] DONE rows=%d elapsed=%.1fs -> %s' % (len(df), time.time() - t0, tag), flush=True)


if __name__ == '__main__':
    main()
