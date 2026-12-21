# -*- coding: utf-8 -*-
"""2021–2026 fmv≥100 亿主板票池：只读重建“公式可买档前候选”特征面板。

只用于研究校验，不修改 app/engine/screener 等业务代码。
- 票池：spot 00/60 非 ST、ext_quote.float_mv≥100 亿（当前快照，和正式回测同一近似）；
- 窗口：信号日 2021-01-01..2026-12-18；T+1 开盘买；T+2 收盘卖（T+2 不足的信号保留但会在统计中剔除）；
- 特征：T 日及以前；T+1 开盘只用于竞价判定/入场，不参与选股；
- 产出：research_opt/validate_2021/panel.pkl（仅公式可买档 pre-overheat 候选，保留
  level_pre/level_base/rsi6/chg20/pos60/ret60/vol_ratio/atr_pct/amt_pct/gap/verdict 等）。
"""
import os
import sys
import json
import time
import sqlite3
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import engine  # noqa: E402
import signals  # noqa: E402
from backtest import compute_features_frame, _f  # noqa: E402
from market_regime import market_temp_history, mkt_history  # noqa: E402
from backtest_strategy import _amt_pct_map  # noqa: E402

DB = os.path.join(ROOT, 'data', 'quant.db')
OUT_DIR = os.path.join(ROOT, 'research_opt', 'validate_2021')
START, END = '2021-01-01', '2026-12-18'
W = {}


def _worker_init(start, end, codes_universe):
    db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    W['db'] = db
    dates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
    W['dates'] = [d for d in dates if start <= d <= end]
    W['temp'] = market_temp_history(db)
    W['mkt'] = mkt_history(db)
    W['amt'] = _amt_pct_map(db)
    W['codes_universe'] = codes_universe


def _process_code(code):
    db = W['db']; dates = W['dates']; temps = W['temp']; mkts = W['mkt']; amts = W['amt']
    need_from = (pd.to_datetime(START) - pd.Timedelta(days=520)).strftime('%Y-%m-%d')
    kl = db.execute(
        'select date,open,high,low,close,volume,amount from kline where code=? and date>=? and date<=? order by date',
        (code, need_from, END)).fetchall()
    if len(kl) < 260:
        return []
    df = pd.DataFrame([dict(r) for r in kl])
    ff = compute_features_frame(df)
    if ff is None or len(ff) < 60:
        return []
    ff = ff.copy()
    ff['ret60'] = (ff['close'] / ff['close'].shift(60) - 1) * 100
    price = df.assign(date=df['date'].astype(str).str[:10]).set_index('date')[['open', 'close']]
    out = []
    for i in range(1, len(dates)):
        sig_date = dates[i - 1]
        buy_date = dates[i]
        if sig_date < START or buy_date > END:
            continue
        if sig_date not in ff.index or sig_date not in price.index or buy_date not in price.index:
            continue
        fr = ff.loc[sig_date]
        if not bool(fr.get('big_day_20', False)):
            continue
        temp = float(temps.get(sig_date, 50.0))
        if temp < 30:
            continue
        fscore = _f(fr.get('score'), 0)
        band_hi = _f(engine.allowed_bands(fr).get('hi'), 0)
        if band_hi < 40 or fscore < 60:
            continue
        z = engine.price_zones(fr)
        rr_now = _f(z.get('rr_now'), 0); rr_zone = _f(z.get('rr_zone'), 0)
        mkt = float(mkts.get(sig_date, 0.0))
        pre = None
        if (fscore >= 82 and band_hi >= 85 and rr_now >= 1.4 and mkt > -6 and temp >= 50):
            pre = '满仓猛干'
        elif fscore >= 60 and (rr_now >= 0.9 or rr_zone >= 2.0):
            pre = '轻仓尝试'
        if pre is None:
            continue
        close_ = _f(fr.get('close'), 0)
        atr_pct = round(_f(fr.get('atr20'), 0) / close_ * 100, 2) if close_ > 0 else 0.0
        over_bool, _ = engine.is_overheat(fr)
        level = pre
        dg = ''
        if level == '满仓猛干' and atr_pct > 6.0:
            level = '轻仓尝试'; dg = 'atr'
        if level == '满仓猛干' and over_bool:
            level = '轻仓尝试'; dg = (dg + '+overheat').strip('+')
        elif level == '轻仓尝试' and over_bool:
            level = None
        if level is None:
            # 仍保留为 raw 行，供“放宽过热阈值”等校验；verdict 仅对当前 base 规则无效
            verdict = ''; tag = ''
        else:
            px = _f(price.loc[buy_date, 'open'], 0)
            pc = _f(price.loc[sig_date, 'close'], 0)
            if px <= 0 or pc <= 0:
                continue
            gap = (px / pc - 1) * 100
            gates_ok = bool(fscore >= 82 and band_hi >= 85 and mkt > -6 and temp >= 50)
            r = signals.price_verdict(level, px, z['buy_lo'], z['buy_hi'], z['sl'], z['tp1'],
                                      pct=gap, vr=0.01, vr_ok=0.01, vr_strong=0.015,
                                      rr=rr_now, gates_ok=gates_ok, is_holding=False,
                                      max_chase_px=z.get('max_chase'), cur_level=level, overheat=False)
            tag = r['tag']
            verdict = ('出手' if tag == 'zone_full' else
                       '谨慎出手' if (tag == 'zone_light' or (tag == 'over_buy' and r['verdict'] == '轻仓尝试')) else
                       '观望')
        # 只有能被 T+1 开盘竞价买入的行才需要 gap/竞价；保留无有效 base 的 raw 行时也要能算
        px = _f(price.loc[buy_date, 'open'], 0); pc = _f(price.loc[sig_date, 'close'], 0)
        if px <= 0 or pc <= 0:
            continue
        gap = (px / pc - 1) * 100
        out.append(dict(
            sig_date=sig_date, buy_date=buy_date, code=code, level_pre=pre, level=level or '',
            downgrade=dg, score=float(fscore), band_hi=float(band_hi), rr_now=float(rr_now),
            rr_zone=float(rr_zone), atr_pct=float(atr_pct), temp=float(temp), mkt=float(mkt),
            rsi6=float(_f(fr.get('rsi6'), 0)), chg20=float(_f(fr.get('chg20'), 0)),
            pos_in_60d=(float(fr.get('pos_in_60d')) if pd.notna(fr.get('pos_in_60d')) else np.nan),
            pos_in_250d=(float(fr.get('pos_in_250d')) if pd.notna(fr.get('pos_in_250d')) else np.nan),
            vol_ratio=float(_f(fr.get('vol_ratio'), 0)), ret60=(float(fr.get('ret60')) if pd.notna(fr.get('ret60')) else None),
            amt_pct=(float(amts.get(sig_date)) if amts.get(sig_date) is not None else None),
            gap=float(gap), tag=tag, verdict=verdict,
            buy_lo=float(z['buy_lo']), buy_hi=float(z['buy_hi']), sl=float(z['sl']), tp1=float(z['tp1']),
            max_chase=float(z.get('max_chase', 0)), gates_ok=bool(fscore >= 82 and band_hi >= 85 and mkt > -6 and temp >= 50),
            px_open=float(px), prev_close=float(pc)))
    return out


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    # 票池：00/60、非ST、当前快照流通市值≥100亿
    rows = con.execute(
        "select s.code,s.name,e.float_mv,e.turnover from spot s join ext_quote e on e.code=s.code "
        "where (s.code like '00%' or s.code like '60%') and e.float_mv>=100 and e.float_mv<=99999").fetchall()
    uni = {r['code'] for r in rows if not any(k in (r['name'] or '') for k in ('ST', '退', 'S'))}
    meta = {r['code']: dict(name=r['name'], fmv=float(r['float_mv'] or 0), turnover=float(r['turnover'] or 0)) for r in rows}
    con.close()
    codes = sorted(uni)
    print('[panel] universe=%d, window=%s..%s' % (len(codes), START, END), flush=True)
    t0 = time.time(); rows_out = []
    with ProcessPoolExecutor(max_workers=16, initializer=_worker_init, initargs=(START, END, codes)) as ex:
        futs = {ex.submit(_process_code, c): c for c in codes}
        for k, fut in enumerate(as_completed(futs)):
            try:
                rows_out.extend(fut.result())
            except Exception as e:
                print('[panel] worker err', futs[fut], repr(e), flush=True)
            if (k + 1) % 200 == 0:
                print('[panel] %d/%d codes rows=%d %.1fs' % (k + 1, len(codes), len(rows_out), time.time() - t0), flush=True)
    df = pd.DataFrame(rows_out)
    df['fmv'] = df.code.map({k: v['fmv'] for k, v in meta.items()})
    df['name'] = df.code.map({k: v['name'] for k, v in meta.items()})
    df.to_pickle(os.path.join(OUT_DIR, 'panel.pkl'))
    df.to_csv(os.path.join(OUT_DIR, 'panel.csv.gz'), index=False, encoding='utf-8-sig', compression='gzip')
    summary = dict(universe=len(codes), rows=len(df), start=START, end=END,
                   dates=int(df.sig_date.nunique()) if len(df) else 0,
                   sig_min=str(df.sig_date.min()) if len(df) else None,
                   sig_max=str(df.sig_date.max()) if len(df) else None,
                   pre_levels=df.level_pre.value_counts().to_dict() if len(df) else {},
                   base_levels=df.level.value_counts().to_dict() if len(df) else {},
                   base_buy_verdicts=df[df.verdict.isin(['出手', '谨慎出手'])].groupby(['sig_date']).size().describe().to_dict() if len(df) else {},
                   elapsed=round(time.time() - t0, 1))
    with open(os.path.join(OUT_DIR, 'panel_summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
    print('[panel] DONE rows=%d %.1fs' % (len(df), time.time() - t0), flush=True)
    print(json.dumps(summary, ensure_ascii=False, default=str), flush=True)


if __name__ == '__main__':
    main()
