# -*- coding: utf-8 -*-
"""v3.2 S2 主策略并行回测（红队/扩池验证，多进程拉满 CPU）

与 backtest_strategy.py 同一套信号/竞价/过滤/持有逻辑，但：
- 按股票并行（ProcessPoolExecutor，20 核机器可用 16 进程）；
- 一轮计算所有 2015-01-05 ~ 2026-12-18 的「可买档候选 + 次日竞价结果」；
- 父进程再按日期取 top10（先排名）→ 三滤 + ret60<=20 + 2<=vr<=3 → 每日 pick 第一只；
- 可在同一批候选上切换票池（frozen=研究冻结 1073 只 / all=当前已同步的全部 00/60 股票）；
- 可任选统计窗口切片（full / 2015-2016 / train / OOS / 逐年等），无需重算。

用法：
  python -X utf8 backtest_fast.py --workers 16 --universe both
不开多进程时 --workers 1 走同一进程（Windows 下也兼容）。
输出：research_opt/fast_backtest_summary.json、
      research_opt/final_trades_fast_frozen.csv、research_opt/final_trades_fast_all.csv
"""
import argparse
import json
import math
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

import engine  # noqa: E402
import signals  # noqa: E402
from backtest import compute_features_frame, _f  # noqa: E402
from market_regime import market_temp_history, mkt_history  # noqa: E402
from backtest_strategy import (  # noqa: E402
    _amt_pct_map, _filters_pass, _trade_stats, portfolio_rk1,
    FEE, TOPN, SCREEN_VR_MIN, SCREEN_VR_MAX, SCREEN_POS60_MAX, SCREEN_AMT_PCT_MIN, SCREEN_RET60_MAX,
    SCREEN_ATR_PCT_MAX,
)

DB = os.path.join(ROOT, 'data', 'quant.db')
UNIVERSE_FILE = os.path.join(ROOT, 'v32_universe.txt')

# 与 backtest_auction 常量一致（避免 import 副作用）
SCORE_FULL, SCORE_LIGHT = 82, 60
BAND_FULL, BAND_LIGHT = 85, 40
RR_FULL, RR_LIGHT = 1.4, 0.9
TEMP_BAN, TEMP_FULL = 30, 50
THR_VOL = 0.01
THR_FULL_SCORE = 82

COLS = ['sig_date', 'buy_date', 'code', 'level', 'score', 'band_hi', 'rr_now', 'rr_zone',
        'atr_pct', 'temp', 'mkt', 'vol_ratio', 'pos_in_60d', 'ret60', 'amt_pct',
        'gap', 'verdict', 'tag']

_W = {}


def _worker_init(start, end):
    db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    _W['db'] = db
    _all = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
    _W['dates'] = [d for d in _all if start <= d <= end]
    _W['temp'] = market_temp_history(db)
    _W['mkt'] = mkt_history(db)
    _W['amt'] = _amt_pct_map(db)
    _W['start'] = start
    _W['end'] = end


def _process_code(code):
    """一只股票：复刻 backtest_strategy / AuctionBacktester 的 T 日定档 + T+1 竞价。"""
    db = _W['db']; dates = _W['dates']; temps = _W['temp']; mkts = _W['mkt']; amt = _W['amt']
    start = _W['start']; end = _W['end']
    need_from = (pd.to_datetime(start) - pd.Timedelta(days=420)).strftime('%Y-%m-%d')
    kl = db.execute(
        'select date,open,high,low,close,volume,amount from kline where code=? and date>=? order by date',
        (code, need_from)).fetchall()
    if len(kl) < 260:
        return []
    df = pd.DataFrame([dict(r) for r in kl])
    ff = compute_features_frame(df)
    if ff is None or len(ff) < 60:
        return []
    ff = ff.copy()
    ff['ret60'] = (ff['close'] / ff['close'].shift(60) - 1) * 100
    valid_from = str(ff.index[59])[:10]
    price = df.assign(date=df['date'].astype(str).str[:10]).set_index('date')[['open', 'close']]
    out = []
    # 原始信号只在 T 日特征上判断；T+1 开盘价只用于竞价判定与买入价，不参与选股
    for i in range(1, len(dates)):
        sig_date = dates[i - 1]
        buy_date = dates[i]
        if sig_date < start or buy_date > end:
            continue
        if sig_date < valid_from or sig_date not in ff.index:
            continue
        fr = ff.loc[sig_date]
        temp = float(temps.get(sig_date, 50.0))
        if temp < TEMP_BAN:
            continue
        if not bool(fr.get('big_day_20', False)):
            continue
        fscore = _f(fr.get('score'), 0)
        band = engine.allowed_bands(fr)
        band_hi = _f(band['hi'], 0)
        if band_hi < BAND_LIGHT:
            continue
        z = engine.price_zones(fr)
        rr_now = z['rr_now']; rr_zone = z['rr_zone']
        mkt = float(mkts.get(sig_date, 0.0))
        if (fscore >= SCORE_FULL and band_hi >= BAND_FULL and rr_now >= RR_FULL
                and mkt > -6 and temp >= TEMP_FULL):
            lvl = '满仓猛干'
        elif (fscore >= SCORE_LIGHT and band_hi >= BAND_LIGHT
              and (rr_now >= RR_LIGHT or rr_zone >= 2.0)):
            lvl = '轻仓尝试'
        else:
            continue
        close_ = _f(fr.get('close'), 0)
        atr_pct = round(_f(fr.get('atr20'), 0) / close_ * 100, 2) if close_ > 0 else 0.0
        over, _oh = engine.is_overheat(fr)
        downgrade = ''
        if lvl == '满仓猛干' and atr_pct > 6.0:
            lvl = '轻仓尝试'; downgrade = 'atr'
        if lvl == '满仓猛干' and over:
            lvl = '轻仓尝试'; downgrade = (downgrade + '+overheat').strip('+')
        elif lvl == '轻仓尝试' and over:
            continue
        # T+1 竞价（只在有 T+1 开盘价的股票/日期出候选）
        if buy_date not in price.index or sig_date not in price.index:
            continue
        px = _f(price.loc[buy_date, 'open'], 0)
        prev_close = _f(price.loc[sig_date, 'close'], 0)
        if px <= 0 or prev_close <= 0:
            continue
        gap = (px / prev_close - 1) * 100
        vr = THR_VOL
        gates_ok = bool(fscore >= THR_FULL_SCORE and band_hi >= BAND_FULL
                        and mkt > -6 and temp >= TEMP_FULL)
        r = signals.price_verdict(
            lvl, px, z['buy_lo'], z['buy_hi'], z['sl'], z['tp1'],
            pct=gap, vr=vr, vr_ok=THR_VOL, vr_strong=THR_VOL * 1.5,
            rr=rr_now, gates_ok=gates_ok, is_holding=False,
            max_chase_px=z['max_chase'], cur_level=lvl, overheat=False)
        tag = r['tag']
        if tag == 'zone_full':
            verdict = '出手'
        elif tag == 'zone_light' or (tag == 'over_buy' and r['verdict'] == '轻仓尝试'):
            verdict = '谨慎出手'
        else:
            verdict = '观望'
        # 过滤/排序字段必须保留原始精度（曾因 pos_in_60d 0.900383 四舍五入为 0.900 多出边界信号）
        _r60 = fr.get('ret60')
        _r60 = float(_r60) if pd.notna(_r60) and np.isfinite(float(_r60)) else None
        out.append((sig_date, buy_date, code, lvl, float(fscore), float(band_hi),
                    float(_f(rr_now)), float(_f(rr_zone)), atr_pct, float(temp),
                    float(mkt), float(_f(fr.get('vol_ratio'), 0)),
                    float(_f(fr.get('pos_in_60d'), 1)), _r60,
                    float(amt[sig_date]) if amt.get(sig_date) is not None else None,
                    float(gap), verdict, tag))
    return out


def attach_returns(df):
    """给选出的最终信号补 r1..r10（T+1 开盘买；r_h = 之后第 h 个交易日收盘）。"""
    if df is None or len(df) == 0:
        return df
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    dates = [str(r[0])[:10] for r in con.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
    pos = {d: i for i, d in enumerate(dates)}
    ND = len(dates)
    ret_cols = {h: [] for h in range(1, 11)}
    for row in df.itertuples(index=False):
        rows = con.execute('select date,close from kline where code=? and date>=? order by date limit 12',
                           (row.code, row.buy_date)).fetchall()
        dmap = {str(x[0])[:10]: float(x[1]) for x in rows if x[1] is not None}
        bo = None
        if row.buy_date in dmap:
            bo = dmap[row.buy_date]  # 占位；下面用 open 重取
        # 买入价用开盘
        r0 = con.execute('select open from kline where code=? and date=?', (row.code, row.buy_date)).fetchone()
        bo = float(r0[0]) if r0 and r0[0] else 0.0
        i = pos.get(row.buy_date, -1)
        for h in range(1, 11):
            val = None
            if i >= 0 and i + h < ND and bo > 0:
                d2 = dates[i + h]
                if d2 in dmap:
                    val = round((dmap[d2] / bo - 1) * 100, 2)
            ret_cols[h].append(val)
    con.close()
    for h in range(1, 11):
        df['r%d' % h] = ret_cols[h]
    return df


def select_and_eval(cand, universe_codes, windows):
    """在给定票池上，按 S2 口径：top10 → 三滤+ret60+vr → 竞价出手 → 每日 rank1。"""
    if universe_codes is not None:
        cand = cand[cand.code.isin(universe_codes)].copy()
    out = {}
    if cand is None or len(cand) == 0:
        return out
    # 先排名后过滤：day 内 (满仓优先, score 降序, code 升序) 取 top10
    cand['_lv'] = np.where(cand.level == '满仓猛干', 0, 1)
    cand = cand.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True])
    cand['rk_all'] = cand.groupby('sig_date').cumcount() + 1
    top = cand[cand.rk_all <= TOPN].copy()
    ok = ((top.vol_ratio >= SCREEN_VR_MIN) & (top.vol_ratio <= SCREEN_VR_MAX)
          & (top.pos_in_60d <= SCREEN_POS60_MAX)
          & (top.amt_pct >= SCREEN_AMT_PCT_MIN)
          & (top.ret60 <= SCREEN_RET60_MAX)
          & (top.verdict.isin(['出手', '谨慎出手'])))
    if SCREEN_ATR_PCT_MAX > 0:
        ok &= (top.atr_pct <= SCREEN_ATR_PCT_MAX)
    passed = top[ok].copy()
    passed['rk'] = passed.groupby('buy_date').cumcount() + 1
    # attach returns on all passed (all-signal stats) then rank1
    passed = attach_returns(passed)
    allsig = passed.copy()
    rk1 = passed[passed.rk == 1].copy().sort_values(['buy_date', 'sig_date'])
    out['all'] = allsig
    out['rk1'] = rk1
    metrics = {}
    for label, lo, hi in windows:
        mask_r = pd.Series(True, index=rk1.index)
        mask_a = pd.Series(True, index=allsig.index)
        if lo:
            mask_r &= rk1.sig_date >= lo
            mask_a &= allsig.sig_date >= lo
        if hi:
            mask_r &= rk1.sig_date <= hi
            mask_a &= allsig.sig_date <= hi
        s = rk1[mask_r]
        p = portfolio_rk1(s, start=lo or '2015-01-05', end=hi) if len(s) else {}
        metrics[label] = dict(
            trade=_trade_stats(s),
            all=_trade_stats(allsig[mask_a]),
            portfolio=p,
        )
    out['metrics'] = metrics
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=min(16, os.cpu_count() or 4))
    ap.add_argument('--universe', default='both', choices=['both', 'frozen', 'all'])
    ap.add_argument('--start', default='2015-01-01')
    ap.add_argument('--end', default='2026-12-18')
    ap.add_argument('--use-cache', action='store_true')
    a = ap.parse_args()
    t0 = time.time()
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    codes = [r[0] for r in con.execute(
        "select distinct code from kline where (code like '60%' or code like '00%') order by code")]
    con.close()
    print('[fast] DB kline codes=%d, start=%s end=%s, workers=%d' % (len(codes), a.start, a.end, a.workers), flush=True)
    rows = []
    cache_p = os.path.join(ROOT, 'research_opt', 'fast_candidates.pkl')
    if a.use_cache and os.path.exists(cache_p):
        cdf = pd.read_pickle(cache_p)
        print('[fast] loaded candidate cache %d rows, %.1fs' % (len(cdf), time.time() - t0), flush=True)
    else:
        if a.workers <= 1:
            _worker_init(a.start, a.end)
            for k, code in enumerate(codes):
                rows.extend(_process_code(code))
                if (k + 1) % 200 == 0:
                    print('[fast] %d/%d codes, rows=%d, %.1fs' % (k + 1, len(codes), len(rows), time.time() - t0), flush=True)
        else:
            with ProcessPoolExecutor(max_workers=a.workers, initializer=_worker_init, initargs=(a.start, a.end)) as ex:
                futs = {ex.submit(_process_code, c): c for c in codes}
                for k, fut in enumerate(as_completed(futs)):
                    try:
                        rows.extend(fut.result())
                    except Exception as e:
                        print('[fast] worker err', futs[fut], repr(e), flush=True)
                    if (k + 1) % 300 == 0:
                        print('[fast] %d/%d codes, rows=%d, %.1fs' % (k + 1, len(codes), len(rows), time.time() - t0), flush=True)
        print('[fast] candidates=%d, compute %.1fs' % (len(rows), time.time() - t0), flush=True)
        cdf = pd.DataFrame(rows, columns=COLS)
        cdf.to_pickle(cache_p)
        print('[fast] saved candidate cache; columns=', list(cdf.columns), flush=True)
    uni = None
    try:
        with open(UNIVERSE_FILE, encoding='utf-8') as f:
            uni = {ln.strip() for ln in f if ln.strip()}
    except Exception:
        uni = None
    windows = [('full', None, None), ('2015-2016', None, '2016-12-18'),
               ('train_2015_2021', None, '2021-12-31'), ('oos_2022_2026', '2022-01-01', None),
               ('2015_2019', None, '2019-12-31'), ('2020_2026', '2020-01-01', None),
               ('2024_2026', '2024-01-01', None)]
    summary = {}
    for name, ucodes in ([('frozen', uni)] if a.universe in ('both', 'frozen') else []) + ([('all', None)] if a.universe in ('both', 'all') else []):
        print('\n========== universe=%s (%s codes) ==========' % (name, len(ucodes) if ucodes else len(codes)), flush=True)
        res = select_and_eval(cdf, ucodes, windows)
        if not res:
            print('EMPTY'); continue
        rk1 = res['rk1']; allsig = res['all']
        rk1.to_csv(os.path.join(ROOT, 'research_opt', 'final_trades_fast_%s.csv' % name), index=False, encoding='utf-8-sig')
        summary[name] = res['metrics']
        for lab, lo, hi in windows:
            m = res['metrics'][lab]
            print('%-16s rank1 %s | portfolio %s' % (lab, m['trade'], m['portfolio']), flush=True)
        print('selected %s: rank1=%d all=%d, codes used=%d' % (name, len(rk1), len(allsig), rk1.code.nunique()), flush=True)
    with open(os.path.join(ROOT, 'research_opt', 'fast_backtest_summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
    print('\n[fast] DONE total %.1fs' % (time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
