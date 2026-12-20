# -*- coding: utf-8 -*-
"""10:00 盘中重筛近似 + 用户滚动5仓打法回测（日K代理版）。

【近似口径（必须标注）】
- 无历史分钟/10:00 快照 → 以**当日开盘价**当 10:00 价（用户确认），构造 10:00 合成特征：
  今日 bar: open=昨收, close=开盘价, high=max(昨收,开盘), low=min(昨收,开盘)；
  EMA/RSI 用前一日真实值 + 今日开盘价更新一步；MA/ATR/高低点窗口把今日 bar 纳入；
  量比用当日全天量比近似（无盘中量能）；大盘因子 mkt=0 中性（盘中实时不可得）；
  温度用上一交易日收盘值；LLM 观点不建模，直接按 v3 研究回测的分数/档位门槛定档。
- 买入：“挂比现价略低、假设全都能买入” → 按 0.99×开盘代理价 成交（等权 20%/票，五仓满）。
- 复核：买入日算第 1 天，满 5 个交易日后（买入日+5 个交易日）每天复核：
  1) 开盘 < 昨收（水下，按 0%）→ 以开盘代理价卖出（割肉）；
  2) 日线 MACD 柱由正转绿（今日开盘重算 hist<0 且 昨 hist≥0，或昨已完成 bar 转绿），
     或昨完成 bar “冲高回落”（最高≥前收×1.02 且收盘≤最高×0.98）→ 以开盘代理价卖；
  3) 都不触发 → 保留，次日再复核。
  卖出后当天 10:00 重筛按分数降序取“轻仓/满仓”档补位（观望就空仓等；空位多则依次补）。
- 费用：佣金万1、最低5元/笔（买卖各）；卖出印花千1。份额=100股整数倍。
- 局限：日K代理无法还原真实 10 点价/分时冲高回落/10 点是否回到水上；卖出都用开盘代理价；
  用全天量比有轻微前视；结果只能作方向参考。
"""
import argparse
import math
import pickle
import sqlite3
import time

import numpy as np
import pandas as pd

import engine

DB = 'data/quant.db'
START = '2024-09-26'
END = '2026-12-18'
CAPITAL = 1_000_000.0
SLOTS = 5
COMM = 0.0001
COMM_MIN = 5.0
STAMP = 0.001
DISCOUNT = 0.99          # 挂低 1%，假设全成交


def get_day_data(db):
    rows = db.execute(
        "select code,date,open,high,low,close,volume from kline "
        "where (code like '60%' or code like '00%') order by code,date").fetchall()
    df = pd.DataFrame([dict(r) for r in rows])
    df['date'] = df['date'].astype(str).str[:10]
    return df


def build_picks(db, start, end, out_pickle='picks_10am.pkl', vol_mode='prev', prem=0.0, price_mode='open'):
    t0 = time.time()
    # 市场温度（沿用 v3 回测口径，用于温度封顶：用上一交易日收盘值）
    from backtest_auction import market_temp_history
    temp = market_temp_history(db)
    gdates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2019-12-01' order by date")]
    gpos = {d: i for i, d in enumerate(gdates)}

    rows = db.execute(
        "select code,date,open,high,low,close,volume from kline "
        "where (code like '60%' or code like '00%') order by code,date").fetchall()
    bycode = {}
    for r in rows:
        d = str(r['date'])[:10]
        if d < '2022-11-01':
            continue
        bycode.setdefault(r['code'], []).append(
            (d, float(r['open']), float(r['high']), float(r['low']), float(r['close']), float(r['volume'] or 0)))

    cands = []   # (date, code, score, fdict, px_open)
    n_rows_eval = 0
    for code, rows_c in bycode.items():
        if len(rows_c) < 70:
            continue
        dates_c = [x[0] for x in rows_c]
        o = np.array([x[1] for x in rows_c]); h = np.array([x[2] for x in rows_c])
        l = np.array([x[3] for x in rows_c]); c = np.array([x[4] for x in rows_c])
        v = np.array([x[5] for x in rows_c])
        n = len(c)
        s = pd.Series(c)
        px = c.copy() if price_mode == 'close' else o * (1.0 + prem)   # close=14:50/收盘代理
        prev = np.r_[np.nan, c[:-1]]
        with np.errstate(all='ignore'):
            pct = (px / prev - 1) * 100
            # 历史日线指标（截至前一日）
            ema12 = s.ewm(span=12, adjust=False).mean().values
            ema26 = s.ewm(span=26, adjust=False).mean().values
            dif_d = ema12 - ema26
            dea_d = pd.Series(dif_d).ewm(alpha=1 / 9, adjust=False).mean().values
            hist_d = (dif_d - dea_d) * 2
            e12p = np.r_[np.nan, ema12[:-1]]; e26p = np.r_[np.nan, ema26[:-1]]
            deap = np.r_[np.nan, dea_d[:-1]]; histp = np.r_[np.nan, hist_d[:-1]]
            histp2 = np.r_[np.nan, histp[:-1]]
            diffd = s.diff()
            rs = {}
            for nn in (6, 12, 24):
                up = diffd.clip(lower=0).ewm(alpha=1 / nn, adjust=False).mean()
                dn = (-diffd.clip(upper=0)).ewm(alpha=1 / nn, adjust=False).mean()
                rs[nn] = (np.r_[np.nan, up.values[:-1]], np.r_[np.nan, dn.values[:-1]])
            dlt = px - prev
            e12t = e12p + (px - e12p) * (2 / 13)
            e26t = e26p + (px - e26p) * (2 / 27)
            dift = e12t - e26t
            deat = deap + (dift - deap) * (2 / 10)
            histt = (dift - deat) * 2
            rsi = {}
            for nn in (6, 12, 24):
                up_p, dn_p = rs[nn]
                a = 1.0 / nn
                up_t = a * np.maximum(dlt, 0) + (1 - a) * up_p
                dn_t = a * np.maximum(-dlt, 0) + (1 - a) * dn_p
                rsi[nn] = 100 - 100 / (1 + up_t / np.where(dn_t > 0, dn_t, 1e-12))
            ma = {}
            for nn in (5, 10, 20, 60):
                ma[nn] = (s.shift(1).rolling(nn - 1).sum().values + px) / nn
            ma20_prev5 = s.rolling(20).mean().shift(5).values
            if price_mode == 'close':
                ht = h.copy(); lt = l.copy()
            else:
                ht = np.maximum(prev, px); lt = np.minimum(prev, px)
            hi20 = np.maximum(s.shift(1).rolling(19).max().values, ht)
            lo20 = np.minimum(s.shift(1).rolling(19).min().values, lt)
            hi60 = np.maximum(s.shift(1).rolling(59).max().values, ht)
            lo60 = np.minimum(s.shift(1).rolling(59).min().values, lt)
            hi250 = np.maximum(s.shift(1).rolling(249).max().values, ht)
            lo250 = np.minimum(s.shift(1).rolling(249).min().values, lt)
            trd = pd.Series(np.maximum.reduce([h - l, np.abs(h - prev), np.abs(l - prev)]))
            trt = np.maximum.reduce([ht - lt, np.abs(ht - prev), np.abs(lt - prev)])
            atr20 = (trd.shift(1).rolling(19).sum().values + trt) / 20
            vma5 = pd.Series(v).shift(1).rolling(5).mean().values
            vr_daily = v / vma5
            if vol_mode == 'full':
                vr = vr_daily               # 全天量比（含前视）
            elif vol_mode == 'prev':
                vr = np.r_[np.nan, vr_daily[:-1]]   # 昨日全天量比（PIT，无前视）
            else:
                vr = np.ones(n)
            chg20 = (px / s.shift(20).values - 1) * 100
            mean9 = (s.shift(1).rolling(8).sum().values + px) / 9
            prev_max19 = s.pct_change().shift(1).rolling(19).max().values
            big_day = (prev_max19 >= 0.05) | ((px / prev - 1) >= 0.05)
        # 日期筛选
        mask_date = np.array([start <= d <= end for d in dates_c])
        idxs = np.where(mask_date & (np.arange(n) >= 60))[0]
        for k in idxs:
            if not np.isfinite(px[k]) or not np.isfinite(prev[k]) or prev[k] <= 0 or px[k] <= 0:
                continue
            p = pct[k]
            if not np.isfinite(p) or abs(p) >= 9.75:
                continue
            if not bool(big_day[k]):
                continue
            if not (np.isfinite(ma[60][k]) and np.isfinite(hi60[k]) and np.isfinite(lo60[k])
                    and np.isfinite(atr20[k]) and np.isfinite(vr[k])):
                continue
            n_rows_eval += 1
            ma5, ma10, ma20, ma60 = (round(float(ma[x][k]), 2) for x in (5, 10, 20, 60))
            hi20_, lo20_, hi60_, lo60_ = (round(float(x[k]), 2) for x in (hi20, lo20, hi60, lo60))
            pos60 = round(max(0.0, min(1.0, (px[k] - lo60_) / max(1e-9, hi60_ - lo60_))), 3)
            pos250 = round((px[k] - lo250[k]) / max(1e-9, hi250[k] - lo250[k]), 3) if np.isfinite(hi250[k]) else 0.0
            f = dict(
                date=dates_c[k], close=round(float(px[k]), 2),
                ma5=ma5, ma10=ma10, ma20=ma20, ma60=ma60,
                ma20_slope5=(round((ma20 / round(float(ma20_prev5[k]), 2) - 1) * 100, 2)
                             if np.isfinite(ma20_prev5[k]) and ma20_prev5[k] > 0 else 0.0),
                ma_bull=bool(ma5 > ma10 > ma20 > ma60),
                dif=round(float(dift[k]), 3), dea=round(float(deat[k]), 3),
                macd_hist=round(float(histt[k]), 3), hist_prev=round(float(histp[k]), 3),
                hist_expand=bool(histt[k] > histp[k]),
                rsi6=round(float(rsi[6][k]), 1), rsi12=round(float(rsi[12][k]), 1),
                rsi24=round(float(rsi[24][k]), 1),
                vol_ratio=round(float(vr[k]), 2), pct_chg=round(float(p), 2),
                day_close_pos=(round(float((c[k] - l[k]) / max(h[k] - l[k], 1e-9)), 3)
                               if price_mode == 'close' else (1.0 if px[k] >= prev[k] else 0.0)),
                hi20=hi20_, lo20=lo20_, hi60=hi60_, lo60=lo60_,
                pos_in_60d=pos60, pos_in_250d=round(float(pos250), 3),
                ma20_dev=round((px[k] / ma20 - 1) * 100, 2) if ma20 > 0 else 0.0,
                atr20=round(float(atr20[k]), 3), atr_pct=round(float(atr20[k]) / px[k] * 100, 2),
                chg20=round(float(chg20[k]), 2) if np.isfinite(chg20[k]) else 0.0,
                hi20_fresh=False, mean9_prev=round(float(mean9[k]), 3),
            )
            sc, _det = engine.quant_score(f)
            f['score'] = sc
            f['_hist_prev'] = float(histp[k]); f['_hist_prev2'] = float(histp2[k])
            f['_open'] = float(px[k]); f['_prevc'] = float(prev[k])
            cands.append((dates_c[k], code, sc, f))

    print(f"[picks] scored rows {n_rows_eval}, candidates {len(cands)}, elapsed {time.time()-t0:.1f}s")
    # 按日排序，计算档位
    byday = {}
    for d, code, sc, f in cands:
        byday.setdefault(d, []).append((code, sc, f))
    day_picks = {}
    n_days = 0
    for d, arr in byday.items():
        arr.sort(key=lambda x: (-x[1], x[0]))
        picks = []
        di = gpos.get(d, 0)
        temp_prev = temp.get(gdates[di - 1]) if di > 0 and di - 1 < len(gdates) else 50.0
        for code, sc, f in arr[:40]:
            try:
                z = engine.price_zones(f)
                ab = engine.allowed_bands(f)
                bh = ab['hi']
                over, _ = engine.is_overheat(f)
                full = (sc >= 82 and bh >= 85 and z['rr_now'] >= 1.4)
                light = (sc >= 60 and bh >= 40 and (z['rr_now'] >= 0.9 or z['rr_zone'] >= 2.0))
                lvl = '满仓猛干' if full else ('轻仓尝试' if light else '观望')
                if lvl == '满仓猛干' and f['atr_pct'] > 6.0:
                    lvl = '轻仓尝试'
                if over and lvl == '满仓猛干':
                    lvl = '轻仓尝试'
                elif over and lvl == '轻仓尝试':
                    lvl = '观望'
                if lvl == '满仓猛干' and temp_prev is not None and temp_prev < 50:
                    lvl = '轻仓尝试'
            except Exception:
                continue
            picks.append(dict(code=code, score=sc, level=lvl, px=f['_open'],
                              sl=z['sl'], tp1=z['tp1'], histp=f['_hist_prev'],
                              histp2=f['_hist_prev2'], prevc=f['_prevc']))
        day_picks[d] = picks
        n_days += 1
    print(f"[picks] days {n_days}, elapsed {time.time()-t0:.1f}s, "
          f"days with buyable: {sum(1 for v in day_picks.values() if any(p['level'] in ('满仓猛干','轻仓尝试') for p in v))}")
    with open(out_pickle, 'wb') as fh:
        pickle.dump(day_picks, fh)
    return day_picks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--build', action='store_true')
    ap.add_argument('--start', default=START)
    ap.add_argument('--end', default=END)
    a = ap.parse_args()
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    if a.build:
        build_picks(db, a.start, a.end)


if __name__ == '__main__':
    main()


# ===========================================================================
# 模拟：5 仓滚动（每天10:00重筛；买入后第5个交易日起每日复核；卖出后当天补位）
# ===========================================================================
def _load_sim_prices(db, codes, start):
    out = {}
    for code in codes:
        rows = db.execute(
            "select date,open,high,low,close from kline where code=? and date>=? order by date",
            (code, '2022-01-01')).fetchall()
        if not rows:
            continue
        dates = [str(r['date'])[:10] for r in rows]
        o = np.array([float(r['open']) for r in rows]); h = np.array([float(r['high']) for r in rows])
        l = np.array([float(r['low']) for r in rows]); c = np.array([float(r['close']) for r in rows])
        s = pd.Series(c)
        e12 = s.ewm(span=12, adjust=False).mean().values
        e26 = s.ewm(span=26, adjust=False).mean().values
        dif = e12 - e26
        dea = pd.Series(dif).ewm(alpha=1 / 9, adjust=False).mean().values
        hist = (dif - dea) * 2
        out[code] = dict(dates=dates, pos={d: i for i, d in enumerate(dates)},
                         o=o, h=h, l=l, c=c, e12=e12, e26=e26, dea=dea, hist=hist)
    return out


def simulate(db, day_picks, start, end, tag='', discount=0.99, fill_mode='assume'):
    gdates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2019-12-01' order by date")]
    sim_dates = [d for d in gdates if start <= d <= end]
    codes = set()
    for d in sim_dates:
        for p in day_picks.get(d, []):
            codes.add(p['code'])
    print(f'[sim] {tag} 交易日 {len(sim_dates)}, 价格标的 {len(codes)}')
    pc = _load_sim_prices(db, sorted(codes), start)
    # 股票池全A等权日收益（基准，一次查询建日映射）
    from collections import defaultdict
    cur_by_date = defaultdict(dict)
    for r in db.execute(
            "select code,date,close from kline where date>=? and date<=? "
            "and (code like '60%' or code like '00%')", (sim_dates[0], sim_dates[-1])):
        cur_by_date[str(r[1])[:10]][r[0]] = float(r[2]) if r[2] else 0.0
    ew = []
    prev_map = {}
    for i, d in enumerate(sim_dates):
        cur = cur_by_date.get(d, {})
        if i == 0:
            ew.append(0.0)
        else:
            vals = [cur[c] / prev_map[c] - 1 for c in cur if prev_map.get(c, 0) > 0 and cur[c] > 0]
            ew.append(float(np.mean(vals)) if len(vals) > 50 else 0.0)
        prev_map = cur
    hs = {str(r['date'])[:10]: float(r['hs300']) for r in db.execute(
        "select date,hs300 from emo_daily where hs300 is not null")}

    cash = CAPITAL
    holdings = {}   # code -> dict(shares, buy_idx, buy_date, entry, cost)
    last_close = {}
    trades = []
    eq, expo, nhold = [], [], []

    for i, d in enumerate(sim_dates):
        # 0) 估权益（用上一收盘）
        eq_pre = cash + sum(h['shares'] * last_close.get(c, h['entry']) for c, h in holdings.items())
        # 1) 复核到期持仓（买入日+5 个交易日起）
        to_sell = []
        for code, h in holdings.items():
            if i - h['buy_idx'] < 5:
                continue
            pdata = pc.get(code)
            if not pdata or d not in pdata['pos']:
                continue
            j = pdata['pos'][d]
            if j < 2:
                continue
            op = pdata['o'][j]; prevc = pdata['c'][j - 1]
            # 水下（按 0%）：开盘 < 昨收
            if op < prevc:
                to_sell.append((code, op, '水下割肉'))
                continue
            # MACD 转绿：昨完成bar转绿 或 以今开重算柱转绿
            hist_prev, hist_prev2 = pdata['hist'][j - 1], pdata['hist'][j - 2]
            e12p, e26p, deap = pdata['e12'][j - 1], pdata['e26'][j - 1], pdata['dea'][j - 1]
            e12t = e12p + (op - e12p) * (2 / 13)
            e26t = e26p + (op - e26p) * (2 / 27)
            dift = e12t - e26t
            deat = deap + (dift - deap) * (2 / 10)
            hist_open = 2 * (dift - deat)
            macd_green = (hist_prev < 0 <= hist_prev2) or (hist_open < 0 <= hist_prev)
            # 昨完成 bar 冲高回落
            hi_prev, cl_prev, op_prev, cl_prev2 = pdata['h'][j - 1], pdata['c'][j - 1], pdata['o'][j - 1], pdata['c'][j - 2]
            spike_fade = bool(hi_prev >= max(op_prev, cl_prev2) * 1.02 and cl_prev <= hi_prev * 0.98)
            if macd_green or spike_fade:
                to_sell.append((code, op, 'MACD转绿' if macd_green else '冲高回落'))
        for code, spx, why in to_sell:
            h = holdings.pop(code)
            gross = h['shares'] * spx
            sell_fee = max(gross * COMM, COMM_MIN) + gross * STAMP
            net_proceeds = gross - sell_fee
            cash += net_proceeds
            pl = net_proceeds - h['cost']
            trades.append(dict(code=code, buy_date=h['buy_date'], sell_date=d,
                               entry=round(h['entry'], 3), sell=round(spx, 3),
                               hold_days=i - h['buy_idx'], reason=why,
                               ret_gross=round((spx / h['entry'] - 1) * 100, 2),
                               ret_net=round(pl / h['cost'] * 100, 2), pnl=round(pl, 2),
                               level=h['level']))
        # 2) 今日 10:00 重筛补位
        picks = day_picks.get(d, [])
        if len(holdings) < SLOTS and picks and picks[0]['level'] in ('满仓猛干', '轻仓尝试'):
            for p in picks:
                if len(holdings) >= SLOTS:
                    break
                if p['level'] not in ('满仓猛干', '轻仓尝试'):
                    continue
                code = p['code']
                if code in holdings:
                    continue
                pdata = pc.get(code)
                if not pdata or d not in pdata['pos']:
                    continue
                fill = round(p['px'] * discount, 2)  # 挂低1%
                if fill_mode == 'low' and pdata['l'][pdata['pos'][d]] > fill:
                    continue   # 当日最低价没到挂单价 → 未成交，不管
                target = 0.2 * eq_pre
                budget = min(target, cash)
                shares = int(budget / (fill * 100)) * 100
                if shares <= 0:
                    continue
                gross = shares * fill
                fee = max(gross * COMM, COMM_MIN)
                if gross + fee > cash:
                    continue
                cash -= gross + fee
                holdings[code] = dict(shares=shares, buy_idx=i, buy_date=d,
                                      entry=fill, cost=gross + fee, level=p['level'])
        # 3) 盯市
        for code, h in holdings.items():
            pdata = pc.get(code)
            if pdata and d in pdata['pos']:
                last_close[code] = pdata['c'][pdata['pos'][d]]
        mv = sum(h['shares'] * last_close.get(c, h['entry']) for c, h in holdings.items())
        eq.append(cash + mv)
        expo.append(mv / (cash + mv) if cash + mv > 0 else 0)
        nhold.append(len(holdings))
    # 期末清仓
    end_eq = eq[-1]
    for code, h in list(holdings.items()):
        spx = last_close.get(code, h['entry'])
        gross = h['shares'] * spx
        sell_fee = max(gross * COMM, COMM_MIN) + gross * STAMP
        pl = gross - sell_fee - h['cost']
        trades.append(dict(code=code, buy_date=h['buy_date'], sell_date=sim_dates[-1],
                           entry=round(h['entry'], 3), sell=round(spx, 3),
                           hold_days=len(sim_dates) - 1 - h['buy_idx'], reason='期末平仓',
                           ret_gross=round((spx / h['entry'] - 1) * 100, 2),
                           ret_net=round(pl / h['cost'] * 100, 2), pnl=round(pl, 2),
                           level=h['level']))
    out = pd.DataFrame({'date': sim_dates, 'equity': eq, 'expo': expo, 'nhold': nhold})
    out['ret'] = out['equity'].pct_change().fillna(0.0)
    tr = pd.DataFrame(trades)

    def met(eqser, rser):
        r = rser.iloc[1:]
        n = len(r); sd = r.std(ddof=1)
        ann = (eqser.iloc[-1] / CAPITAL) ** (252.0 / n) - 1
        vol = sd * math.sqrt(252)
        peak = eqser.cummax(); dd = (eqser / peak - 1).min()
        return dict(total=round((eqser.iloc[-1] / CAPITAL - 1) * 100, 2),
                    ann=round(ann * 100, 2), vol=round(vol * 100, 2),
                    sharpe=round(r.mean() / sd * math.sqrt(252), 2) if sd > 0 else None,
                    sharpe_rf=round((r.mean() - 0.015 / 252) / sd * math.sqrt(252), 2) if sd > 0 else None,
                    mdd=round(dd * 100, 2),
                    calmar=round(ann / abs(dd), 2) if dd < 0 else None,
                    expo=round(out['expo'].mean() * 100, 1), t=round(r.mean() / (sd / math.sqrt(n)), 2))

    print(f'\n===== {tag} {start} ~ {end} =====')
    print('信号日(有可买档):', sum(1 for d in sim_dates if day_picks.get(d) and day_picks[d][0]['level'] in ('满仓猛干','轻仓尝试')),
          ' 全部交易日:', len(sim_dates))
    m = met(out['equity'], out['ret'])
    print('组合：', m)
    if len(tr):
        tr['ret_net'] = pd.to_numeric(tr['ret_net'])
        print(f"交易 {len(tr)} 笔 净胜率{(tr.ret_net>0).mean()*100:.1f}% 净均{tr.ret_net.mean():+.2f}% "
              f"净中位{tr.ret_net.median():+.2f}% 毛均{tr.ret_gross.mean():+.2f}% 均持{tr.hold_days.mean():.1f}日")
        print('  exit:', tr.reason.value_counts().to_dict())
        print('  level:', tr.level.value_counts().to_dict())
    # 基准
    ews = np.array(ew)
    ew_eq = pd.Series((1 + ews).cumprod() * CAPITAL)
    hs_p = pd.Series([hs.get(d) for d in sim_dates]).ffill().bfill().pct_change().fillna(0).values
    hs_eq = pd.Series((1 + hs_p).cumprod() * CAPITAL)
    print('  基准 全A等权:', met(ew_eq, pd.Series(ew)))
    print('  基准 沪深300 :', met(hs_eq, pd.Series(hs_p)))
    out.to_csv(f'strategy_10am_equity_{tag}.csv', index=False)
    if len(tr):
        tr.to_csv(f'strategy_10am_trades_{tag}.csv', index=False)
    return out, tr, m
