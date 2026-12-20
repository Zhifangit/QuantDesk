# -*- coding: utf-8 -*-
"""同一批「竞价确认」v3 信号，三种退出规则对照（控制变量：同信号、同入场价、同费用）。

信号集：v3 回测 `backtest_auction_2020_trades.csv`（盘后筛出 → T+1 竞价验真 → T+1 开盘价买入）
入场价：T+1 开盘价（与信号集 px 一致）；费用：双边 0.15%/笔（万2.5×2 + 千1 印花税）
卖出检查：从买入日的下一个交易日起（A 股 T+1 不可当日卖）

三种退出规则：
  A 盘中触价止盈止损（v3 原 backtest_live 口径）：
      有效止损 = max(系统 sl, 持仓以来最高价 − 2.0×ATR)；最低价 <= 有效止损 → 卖在 min(开盘, 止损)；
      最高价 >= tp1 → 卖在 max(开盘, tp1)；同日双触按止损优先；无止盈/止损则持有到样本末收盘。
  B 收盘确认止盈止损（同一 sl / tp1，只看收盘价确认）：
      收盘 <= sl → 当日收盘卖；收盘 >= tp1 → 当日收盘卖（无移动止损，避免盘中假破）。
  B2 收盘确认 + 移动止损（A 的移动止损、但收盘确认）：用于拆开 "盘中 vs 收盘" 与 "移动止损" 两个差异。
  C 固定持有 T+5（不止盈不止损）：买入后第 5 个交易日收盘卖。
"""
import sqlite3
import numpy as np
import pandas as pd

import engine
from backtest import compute_features_frame

DB = 'data/quant.db'
TRADES = 'backtest_auction_2020_trades.csv'
TRAIL_MULT = 2.0          # v3 backtest_live 默认 atr_mult=2.0
FEE = 0.15                # %，双边费用（与报告口径一致）


def fmt(s):
    s = pd.Series(s).dropna().astype(float)
    if len(s) == 0:
        return dict(n=0)
    return dict(n=len(s), win=round((s > 0).mean() * 100, 1), avg=round(s.mean(), 2),
                med=round(s.median(), 2), net=round(s.mean() - FEE, 2),
                p90=round(s.quantile(0.9), 2), p10=round(s.quantile(0.1), 2),
                std=round(s.std(ddof=1), 2))


def main():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    gdates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2019-12-01' order by date")]
    gpos = {d: i for i, d in enumerate(gdates)}
    t = pd.read_csv(TRADES, dtype={'code': str})
    t['code'] = t['code'].str.zfill(6)
    t = t.sort_values(['buy_date', 'code']).reset_index(drop=True)

    rows = []
    for code, grp in t.groupby('code'):
        kl = db.execute(
            "select date,open,high,low,close,volume,amount from kline "
            "where code=? and date>='2018-10-01' order by date", (code,)).fetchall()
        df = pd.DataFrame([dict(r) for r in kl])
        if len(df) < 60:
            continue
        ff = compute_features_frame(df)
        if ff is None:
            continue
        bars = {}
        for r in df.itertuples(index=False):
            bars[str(r.date)[:10]] = (float(r.open), float(r.high), float(r.low), float(r.close))

        for tr in grp.itertuples(index=False):
            sig_date, buy_date = str(tr.sig_date)[:10], str(tr.buy_date)[:10]
            if sig_date not in ff.index or buy_date not in bars or buy_date not in gpos:
                continue
            fr = ff.loc[sig_date]
            z = engine.price_zones(fr)
            sl0, tp1, atrN = float(z['sl']), float(z['tp1']), float(z['atr_N'])
            entry = bars[buy_date][0]
            if entry <= 0 or sl0 <= 0 or tp1 <= 0 or atrN <= 0:
                continue
            i = gpos[buy_date]

            res = {}
            # ---- A / B / B2 / C 同时跑，避免重复遍历 ----
            outA = outB = outB2 = outC = None
            hiA = hiB2 = entry
            last_close = None
            last_k = i
            for k in range(i + 1, len(gdates)):
                bar = bars.get(gdates[k])
                if bar is None:
                    continue
                op, hi, lo, cl = bar
                last_close = cl
                last_k = k
                # C 固定 T+5（严格按第 5 个交易日，当日无 bar 则 None）
                if outC is None and k - i == 5:
                    outC = (cl, 5, '到期')
                # A 盘中触价
                if outA is None:
                    hiA = max(hiA, hi)
                    eff = max(sl0, hiA - TRAIL_MULT * atrN)
                    if lo <= eff:
                        px = min(op, eff) if op > 0 else eff
                        outA = (px, k - i, '止损')
                    elif hi >= tp1:
                        px = max(op, tp1)
                        outA = (px, k - i, '止盈')
                # B 收盘确认（固定 sl/tp，无移动止损）
                if outB is None:
                    if cl <= sl0:
                        outB = (cl, k - i, '收盘止损')
                    elif cl >= tp1:
                        outB = (cl, k - i, '收盘止盈')
                # B2 收盘确认 + 移动止损
                if outB2 is None:
                    hiB2 = max(hiB2, hi)
                    eff2 = max(sl0, hiB2 - TRAIL_MULT * atrN)
                    if cl <= eff2:
                        outB2 = (cl, k - i, '收盘止损')
                    elif cl >= tp1:
                        outB2 = (cl, k - i, '收盘止盈')
                if outA and outB and outB2 and outC:
                    break
            # 期末未平仓：按样本最后可得收盘标记
            for name, o in (('A', outA), ('B', outB), ('B2', outB2), ('C', outC)):
                if o is None:
                    if name == 'C':
                        res[name] = (np.nan, np.nan, '')   # 与 _ret_after 一样记为 None
                        continue
                    o = (last_close, last_k - i, '期末未平') if last_close else None
                if o is None:
                    res[name] = (np.nan, np.nan, '')
                else:
                    spx, hold, reason = o
                    res[name] = ((spx / entry - 1) * 100, hold, reason)
            rec = dict(sig_date=sig_date, buy_date=buy_date, code=code, level=tr.level,
                       entry=round(entry, 3), sl=round(sl0, 3), tp1=round(tp1, 3),
                       atrN=round(atrN, 3))
            for name in ('A', 'B', 'B2', 'C'):
                rec[f'ret{name}'] = round(res[name][0], 2) if res[name][0] == res[name][0] else np.nan
                rec[f'hold{name}'] = res[name][1]
                rec[f'why{name}'] = res[name][2]
            rows.append(rec)

    out = pd.DataFrame(rows)
    out.to_csv('exit_rules_compare_trades.csv', index=False)

    for label, sub in (('全区间 2020-01-01~2026-12-18',
                        out), ('2024-09-26~2026-12-18', out[out.sig_date >= '2024-09-26'])):
        print('\n================', label, 'n=', len(sub))
        for name, desc in (('A', 'A 盘中触价止盈止损(含移动止损)'),
                           ('B', 'B 收盘确认止盈止损(固定sl/tp)'),
                           ('B2', 'B2 收盘确认+移动止损'),
                           ('C', 'C 固定持有T+5')):
            col = f'ret{name}'
            st = fmt(sub[col])
            hold = sub[f'hold{name}'].dropna().mean()
            why = sub[f'why{name}'].value_counts().to_dict()
            print(f"{name:2s} {desc:32s} | n={st.get('n')} 胜率{st.get('win')}% 均{st.get('avg'):+.2f}% "
                  f"扣费{st.get('net'):+.2f}% 中位{st.get('med'):+.2f}% 均持有{hold:.1f}日 | {why}")
        # 按年（仅主要三种）
        sub2 = sub.copy()
        sub2['year'] = sub2.sig_date.str[:4]
        print('  分年 T+5 / A / B 均值:')
        for y, g in sub2.groupby('year'):
            print(f"   {y} n={len(g):4d}  A均值{g.retA.mean():+.2f}%  B均值{g.retB.mean():+.2f}%  "
                  f"B2均值{g.retB2.mean():+.2f}%  C(T+5)均值{g.retC.mean():+.2f}%")


if __name__ == '__main__':
    main()
