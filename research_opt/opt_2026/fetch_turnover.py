# -*- coding: utf-8 -*-
"""Phase1：抓 00/60 主板非ST fmv>=100亿 股票 2021-01-04..2026-12-18 的日线（含换手率/振幅）。
akshare stock_zh_a_hist（东财）返回历史换手率；逐票 .csv.gz 缓存，可续传。
只写 research_opt/opt_2026/data/turnover_raw，不改生产数据。
"""
import os, sys, time, sqlite3, argparse, traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026', 'data', 'turnover_raw')
DB = os.path.join(ROOT, 'data', 'quant.db')
os.makedirs(OUT, exist_ok=True)


def universe():
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True); con.row_factory = sqlite3.Row
    rows = con.execute("select s.code,s.name,e.float_mv from spot s join ext_quote e on e.code=s.code where (s.code like '00%' or s.code like '60%') and e.float_mv>=100 and e.float_mv<=99999").fetchall()
    con.close()
    return [r['code'] for r in rows if not any(k in (r['name'] or '') for k in ('ST', '退', 'S'))]


def fetch_one(code, retries=3):
    path = os.path.join(OUT, code + '.csv.gz')
    if os.path.exists(path) and os.path.getsize(path) > 500:
        return code, 'cached', None
    import akshare as ak
    last = None
    for k in range(retries):
        try:
            # 东财 stock_zh_a_hist 可能被限流/断连；新浪 stock_zh_a_daily 同样返回
            # outstanding_share + turnover（换手率，小数），且含 2021–2026 日线；作为可续传备用源。
            prefix = 'sh' if code.startswith(('60', '68')) else 'sz'
            df = ak.stock_zh_a_daily(symbol=prefix + code, start_date='20210101', end_date='20261218', adjust='')
            if df is None or len(df) == 0:
                raise RuntimeError('empty')
            df.to_csv(path, index=False, encoding='utf-8-sig', compression='gzip')
            return code, 'ok', len(df)
        except Exception as e:
            last = repr(e)
            time.sleep(1.5 + k * 2.0)
    return code, 'error', last


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--workers', type=int, default=6); ap.add_argument('--limit', type=int, default=0); a = ap.parse_args()
    codes = universe();
    if a.limit: codes = codes[:a.limit]
    print('[turnover] universe=%d workers=%d' % (len(codes), a.workers), flush=True)
    t0 = time.time(); done = 0; ok = err = cached = 0; errs = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(fetch_one, c): c for c in codes}
        for fut in as_completed(futs):
            code, st, info = fut.result(); done += 1
            if st == 'ok': ok += 1
            elif st == 'cached': cached += 1
            else: err += 1; errs.append((code, info))
            if done % 25 == 0 or done == len(codes):
                print('[turnover] %d/%d ok=%d cached=%d err=%d elapsed=%.1fs' % (done, len(codes), ok, cached, err, time.time() - t0), flush=True)
    with open(os.path.join(OUT, '_fetch_errors.txt'), 'w', encoding='utf-8') as f:
        for c, e in errs: f.write('%s\t%s\n' % (c, e))
    print('[turnover] DONE ok=%d cached=%d err=%d elapsed=%.1fs' % (ok, cached, err, time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
