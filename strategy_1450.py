# -*- coding: utf-8 -*-
"""14:50 盘中重筛 → 尾盘买入当日最高分买入档票 → 固定 T+1 / T+5 回测。

近似（与 10:00 版同法）：14:50 价格≈收盘价、14:50 累计量≈全天量 → 直接用当日收盘价/全天量比
构造评分（与线上 14:50 重筛只差最后 10 分钟价格/量能）。其余口径同 strategy_10am：
v3 主榜特征（20日大阳、非涨跌停等）、分数>=60、按分数降序取第一只“轻仓/满仓”档（观望跳过），
温度用上一交易日、mkt 记 0、LLM 不建模（直接阈值），等权 5 仓（20%/只）、实际费用（万一不免五+千1）。
买入=当日收盘价（尾盘）；T+1=买入次日收盘卖；T+5=买入后第 5 个交易日收盘卖。
"""
import math
import pickle
import sqlite3

import numpy as np
import pandas as pd

DB = 'data/quant.db'
CAPITAL = 1_000_000.0
SLOTS = 5
COMM = 0.0001
COMM_MIN = 5.0
STAMP = 0.001
NOTIONAL = 36667.0   # 台账默认单笔金额（费用按实际最低5元）


def net_ret_pct(entry, exitp, A=NOTIONAL):
    if not (entry > 0 and exitp > 0):
        return np.nan
    sell_val = A * exitp / entry
    bf = max(A * COMM, COMM_MIN)
    sf = max(sell_val * COMM, COMM_MIN)
    st = sell_val * STAMP
    return (sell_val - bf - sf - st - A) / A * 100


def main():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    day_picks = pickle.load(open('picks_1450_2024.pkl', 'rb'))
    gdates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2024-01-01' order by date")]
    sim_dates = [d for d in gdates if '2024-09-26' <= d <= '2026-12-18']
    dpos = {d: i for i, d in enumerate(gdates)}

    # 每日最高分买入档（观望自动跳到下一只）
    sigs = []
    for d in sim_dates:
        picks = day_picks.get(d, [])
        for p in picks:
            if p['level'] in ('满仓猛干', '轻仓尝试'):
                sigs.append(dict(date=d, code=p['code'], score=p['score'], level=p['level'],
                                 entry=p['px']))
                break
    print('交易日', len(sim_dates), '有买入信号日', len(sigs))
    sg = pd.DataFrame(sigs)
    codes = sorted(sg.code.unique())
    # 收盘价
    closes = {}
    for c in codes:
        rows = db.execute("select date,close from kline where code=? and date>='2024-09-01' order by date",
                          (c,)).fetchall()
        closes[c] = {str(r['date'])[:10]: float(r['close']) for r in rows if r['close']}
    # 全A等权基准矩阵
    all_codes = [r[0] for r in db.execute(
        "select distinct code from kline where code like '60%' or code like '00%'")]
    cidx = {c: i for i, c in enumerate(all_codes)}
    # 按 sim_dates 列索引
    sidx = {d: i for i, d in enumerate(sim_dates)}
    mat = np.full((len(all_codes), len(sim_dates)), np.nan, dtype='float32')
    for r in db.execute(
            "select code,date,close from kline where date>=? and date<=? "
            "and (code like '60%' or code like '00%')", (sim_dates[0], sim_dates[-1])):
        d = str(r[1])[:10]
        i = cidx.get(r[0]); j = sidx.get(d)
        if i is None or j is None:
            continue
        try:
            mat[i, j] = float(r[2]) if r[2] else np.nan
        except Exception:
            pass

    def bench(d, h):
        j = sidx.get(d)
        if j is None or j + h >= len(sim_dates):
            return np.nan
        c0 = mat[:, j]; c1 = mat[:, j + h]
        m = (c0 > 0) & (c1 > 0) & np.isfinite(c0) & np.isfinite(c1)
        return float(np.mean(c1[m] / c0[m] - 1) * 100) if m.sum() > 50 else np.nan

    out = {}
    for h, name in ((1, 'T+1'), (5, 'T+5')):
        rets = []
        for r in sg.itertuples(index=False):
            i = dpos.get(r.date)
            d2 = gdates[i + h] if i is not None and i + h < len(gdates) else None
            c = closes.get(r.code, {})
            c1 = c.get(d2) if d2 else None
            g = ((c1 / r.entry - 1) * 100) if (c1 and r.entry) else np.nan
            n = net_ret_pct(r.entry, c1) if c1 else np.nan
            rets.append((g, n, bench(r.date, h)))
        g = np.array([x[0] for x in rets], dtype=float)
        n = np.array([x[1] for x in rets], dtype=float)
        b = np.array([x[2] for x in rets], dtype=float)
        ok = np.isfinite(g) & np.isfinite(n)
        okb = ok & np.isfinite(b)
        exc = n[okb] - b[okb]

        def st(x):
            x = x[np.isfinite(x)]
            if len(x) < 2:
                return {}
            sd = x.std(ddof=1)
            return dict(n=len(x), win=round((x > 0).mean() * 100, 1), avg=round(x.mean(), 2),
                        med=round(float(np.median(x)), 2),
                        t=round(x.mean() / (sd / math.sqrt(len(x))), 2) if sd > 0 else None)
        print(f"\n===== {name} =====  可计算 {ok.sum()}/{len(sg)}")
        print('  gross:', st(g))
        print('  net  :', st(n))
        print('  excess(net-bench):', st(exc), 'bench mean %.2f%%' % (b[okb].mean() if okb.any() else np.nan))
        out[name] = dict(gross=st(g), net=st(n), excess=st(exc))

        # ------- 5 仓等权组合（20%/笔） -------
        sig_map = {r.date: r for r in sg.itertuples(index=False)}
        cash = CAPITAL; holdings = {}; last = {}
        eq, expo = [], []
        trades = []
        for i, d in enumerate(sim_dates):
            # 尾盘先卖到期
            for code in [c for c, hh in holdings.items() if hh['ei'] <= i]:
                hh = holdings.pop(code)
                spx = closes.get(code, {}).get(d)
                if spx is None:
                    spx = last.get(code, hh['entry'])
                gross = hh['shares'] * spx
                fee = max(gross * COMM, COMM_MIN) + gross * STAMP
                cash += gross - fee
                pl = gross - fee - hh['cost']
                trades.append(dict(code=code, buy_date=hh['bd'], sell_date=d, entry=hh['entry'],
                                   sell=round(spx, 3), share=hh['shares'],
                                   ret_net=round(pl / hh['cost'] * 100, 2),
                                   level=hh['level'], hold=h - hh['bi']))
            # 尾盘买今日信号
            r = sig_map.get(d)
            if r is not None and len(holdings) < SLOTS and r.code not in holdings:
                spx = closes.get(r.code, {}).get(d)
                if spx and spx > 0:
                    eq_pre = cash + sum(hh['shares'] * last.get(c, hh['entry']) for c, hh in holdings.items())
                    target = 0.2 * eq_pre
                    spend = min(target, cash)
                    shares = int(spend / (spx * 100)) * 100
                    if shares > 0:
                        gross = shares * spx
                        fee = max(gross * COMM, COMM_MIN)
                        if gross + fee <= cash:
                            cash -= gross + fee
                            holdings[r.code] = dict(shares=shares, entry=spx, cost=gross + fee,
                                                     ei=i + h, bi=i, bd=d, level=r.level)
            for c, hh in holdings.items():
                cpx = closes.get(c, {}).get(d)
                if cpx:
                    last[c] = cpx
            mv = sum(hh['shares'] * last.get(c, hh['entry']) for c, hh in holdings.items())
            eq.append(cash + mv); expo.append(mv / (cash + mv) if cash + mv > 0 else 0)
        # 期末平
        for code, hh in list(holdings.items()):
            spx = last.get(code, hh['entry']); gross = hh['shares'] * spx
            fee = max(gross * COMM, COMM_MIN) + gross * STAMP
            pl = gross - fee - hh['cost']
            trades.append(dict(code=code, buy_date=hh['bd'], sell_date=sim_dates[-1], entry=hh['entry'],
                               sell=round(spx, 3), share=hh['shares'], ret_net=round(pl / hh['cost'] * 100, 2),
                               level=hh['level'], hold=len(sim_dates) - 1 - hh['bi']))
        eqs = pd.Series(eq); rets_d = eqs.pct_change().fillna(0.0)
        n_d = len(rets_d) - 1; sd = rets_d.iloc[1:].std(ddof=1)
        ann = (eqs.iloc[-1] / CAPITAL) ** (252.0 / n_d) - 1
        mdd = (eqs / eqs.cummax() - 1).min()
        tr = pd.DataFrame(trades)
        print(f"  组合(5仓等权): 总收益{(eqs.iloc[-1]/CAPITAL-1)*100:+.2f}% 年化{ann*100:+.2f}% "
              f"波动{sd*math.sqrt(252)*100:.2f}% 夏普{rets_d.iloc[1:].mean()/sd*math.sqrt(252):+.2f} "
              f"夏普rf1.5:{((rets_d.iloc[1:].mean()-0.015/252)/sd*math.sqrt(252)):+.2f} "
              f"MDD{mdd*100:+.2f}% 平均仓位{np.mean(expo)*100:.1f}% 交易{len(tr)}笔 "
              f"净胜率{(tr.ret_net>0).mean()*100:.1f}% 净均{tr.ret_net.mean():+.2f}%")
        eqdf = pd.DataFrame({'date': sim_dates, 'equity': eq, 'expo': expo})
        eqdf['ret'] = eqdf['equity'].pct_change().fillna(0)
        eqdf.to_csv(f'strategy_1450_equity_2024_{name.replace("+","")}.csv', index=False)
        pd.DataFrame([dict(date=r.date, code=r.code, score=r.score, level=r.level, entry=r.entry,
                           g=g_, n=n_, b=b_) for r, (g_, n_, b_) in zip(sg.itertuples(index=False), rets)]
                     ).to_csv(f'strategy_1450_trades_2024_{name.replace("+","")}.csv', index=False)


if __name__ == '__main__':
    main()
