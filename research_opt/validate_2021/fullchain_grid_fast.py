# -*- coding: utf-8 -*-
"""把同一张 155,520 组合联合网格跑在 2015–2020 老样本与 2015–2026 全历史上。
数据源 fast_candidates（当前档位/竞价/过热），fmv100 票池；其余逻辑调用 fullchain_grid 的 worker，
保证与 2021–2026 面板格同口径（T+2、50%×5槽、费0.127%、真实收盘）。
"""
import os, sys, argparse, time, sqlite3, pickle
import numpy as np
import pandas as pd
from concurrent.futures import ProcessPoolExecutor, as_completed
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'validate_2021'); DB = os.path.join(ROOT, 'data', 'quant.db')
if OUT not in sys.path: sys.path.insert(0, OUT)
import fullchain_grid as fg  # noqa: E402


def build_prep(start, end, tag):
    prep = os.path.join(OUT, 'fullchain_base_fast_%s.pkl' % tag)
    if os.path.exists(prep):
        return prep
    fast = pd.read_pickle(os.path.join(ROOT, 'research_opt', 'fast_candidates.pkl'))
    fast['code'] = fast.code.str.zfill(6)
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True); con.row_factory = sqlite3.Row
    rows = con.execute("select s.code,s.name,e.float_mv from spot s join ext_quote e on e.code=s.code where (s.code like '00%' or s.code like '60%') and e.float_mv>=100 and e.float_mv<=99999").fetchall()
    uni = {r['code'] for r in rows if not any(k in (r['name'] or '') for k in ('ST', '退', 'S'))}
    d = fast[(fast.code.isin(uni)) & (fast.sig_date >= start) & (fast.sig_date <= end)].copy()
    d['_lv'] = np.where(d.level == '满仓猛干', 0, 1)
    d = d.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True]).reset_index(drop=True)
    d['rank_all'] = d.groupby('sig_date').cumcount() + 1
    all_dates = [str(r[0])[:10] for r in con.execute("select distinct date from kline where (code like '60%' or code like '00%') order by date")]
    dates = [x for x in all_dates if ('2014-12-01' if start < '2015-07-01' else '2020-12-01') <= x <= end]
    pos = {x: i for i, x in enumerate(dates)}
    close_map, open_map = {}, {}
    for code in sorted(d.code.unique()):
        for dt, o, c in con.execute('select date,open,close from kline where code=? and date>=? and date<=?', (code, dates[0], end)):
            dt = str(dt)[:10]
            if o and o > 0: open_map[(code, dt)] = float(o)
            if c and c > 0: close_map[(code, dt)] = float(c)
    con.close()
    n = len(d); r2 = np.full(n, np.nan); bi_arr = np.full(n, -1, np.int32); exit_arr = np.full(n, -1, np.int32)
    p0 = np.ones(n); p1 = np.ones(n); p2 = np.ones(n)
    for i, row in enumerate(d.itertuples(index=False)):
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
    si = int(next(i for i, x in enumerate(dates) if x >= start)); ei = int(max(i for i, x in enumerate(dates) if x <= end))
    out = dict(code=d.code.values, sig_date=d.sig_date.values, buy_date=d.buy_date.values, score=d.score.values.astype(float),
               rank_all=d.rank_all.values.astype(np.int16), vol_ratio=d.vol_ratio.values.astype(float),
               pos_in_60d=d.pos_in_60d.values.astype(float), ret60=d.ret60.values.astype(float),
               atr_pct=d.atr_pct.values.astype(float), amt_pct=d.amt_pct.values.astype(float),
               verdict_buy=d.verdict.isin(['出手', '谨慎出手']).values,
               r2=r2, bi=bi_arr, exit=exit_arr, p0=p0, p1=p1, p2=p2, si=si, ei=ei, dates=dates)
    with open(prep, 'wb') as f: pickle.dump(out, f, protocol=4)
    print('[fast-prep] rows=%d dates=%d..%d prep=%s' % (n, si, ei, prep), flush=True)
    return prep


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--start', required=True); ap.add_argument('--end', required=True); ap.add_argument('--tag', required=True); ap.add_argument('--workers', type=int, default=18)
    a = ap.parse_args(); prep = build_prep(a.start, a.end, a.tag); t0 = time.time()
    tasks = [(vr0, vr1, p, at, rt) for (vr0, vr1) in fg.VRV for p in fg.POSV for at in fg.ATRV for rt in fg.RETV]
    allrows = []; t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers, initializer=fg.init_worker, initargs=(prep,)) as ex:
        futs = {ex.submit(fg.worker, t): t for t in tasks}
        for k, fut in enumerate(as_completed(futs)):
            try: allrows.extend(fut.result())
            except Exception as e: print('[fast-grid] err', futs[fut], repr(e), flush=True)
        print('[fast-grid] %s tasks done rows=%d %.1fs' % (a.tag, len(allrows), time.time() - t0), flush=True)
    df = pd.DataFrame(allrows, columns=['amt_min', 'top_n', 'vr_min', 'vr_max', 'pos60_max', 'atr_max', 'ret60_max', 'n', 'win', 'mean', 'pf', 't', 'taken', 'final', 'cagr', 'mdd', 'sharpe', 'calmar'])
    df.to_pickle(os.path.join(OUT, a.tag + '_fullchain_grid_results.pkl'))
    df.to_csv(os.path.join(OUT, a.tag + '_fullchain_grid_results.csv.gz'), index=False, encoding='utf-8-sig', compression='gzip')
    b = df[(df.amt_min == 50) & (df.top_n == 10) & (df.vr_min == 2.0) & (df.vr_max == 3.0) & (df.pos60_max == .90) & (df.atr_max == 0) & (df.ret60_max == 20)]
    print('[fast-grid] baseline:', b[['n','win','mean','pf','t','final','cagr','mdd','sharpe','calmar']].to_dict('records'), flush=True)
    print('[fast-grid] DONE rows=%d' % len(df), flush=True)


if __name__ == '__main__':
    main()
