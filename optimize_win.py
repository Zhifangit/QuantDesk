# -*- coding: utf-8 -*-
"""胜率最大化网格搜索（均值回归框架）。
约束：期望为正（avg>0）、总收益>0、样本 n>=60，避免"小止盈+大止损"刷胜率。
"""
import math
import pandas as pd
import numpy as np
import struct_test as st
import backtest_live as bl

TOPN = 5
CAPITAL = bl.CAPITAL


def simulate2(bt, sig_df, plan, start_date=None, end_date=None):
    """可调止损/止盈/持有期的快速模拟。信号为 T 日收盘特征，T+1 开盘买。"""
    tp_mult = plan.get('tp_mult')       # ATR 倍数（None=用 sig 自带 rev_tp）
    tp_pct = plan.get('tp_pct')         # 固定百分比止盈（相对信号日close）
    sl_mult = plan.get('sl_mult')       # ATR 倍数（None=用 sig 自带 sl）
    sl_pct = plan.get('sl_pct')         # 固定百分比止损
    sl_mode = plan.get('sl_mode', 'low')    # low=盘中触及 / close=收盘跌破
    tp_mode = plan.get('tp_mode', 'high')
    max_hold = plan.get('max_hold')     # 持有N日后收盘卖（None=不止期）
    be_trigger = plan.get('be_trigger')  # 涨幅达x%后止损抬到成本（None=关）
    trail_on = plan.get('trail_on', False)
    buy_mode = plan.get('buy_mode', 'open')

    dates = [d for d in bt.dates
             if (start_date is None or d >= start_date) and (end_date is None or d <= end_date)]
    dpos_all = bt.date_pos

    sig = sig_df.copy()
    if start_date:
        sig = sig[sig['date'] >= start_date]
    if end_date:
        sig = sig[sig['date'] <= end_date]
    if sig.empty or not dates:
        return dict(total=0, mdd=0, win=0, avg=0, n=0), pd.DataFrame(), pd.DataFrame()
    sig['prio'] = 0
    sig = sig.sort_values(['date', 'prio', 'score', 'code'], ascending=[True, True, False, True])
    _topn = int(plan.get('topn', TOPN))
    daily_sigs = {d: g.head(_topn).to_dict('records') for d, g in sig.groupby('date')}

    cash = CAPITAL
    holdings, pending = {}, {}
    trades, daily = [], []
    price = bt.price
    date_pos = {d: i for i, d in enumerate(dates)}

    def px(code, date):
        p = price.get(code)
        if p is None or date not in p.index:
            return None
        return p.loc[date]

    def try_buy(c, fill_px, date):
        nonlocal cash
        code = c['code']
        if code in holdings or fill_px <= 0:
            return False
        spend = min(CAPITAL * bl.POS_LIGHT, cash)
        shares = math.floor(spend / fill_px / 100) * 100
        if shares <= 0:
            return False
        gross = shares * fill_px
        fee = max(gross * bl.COMM, bl.MIN_FEE)
        if gross + fee > cash:
            return False
        cash -= gross + fee
        close0 = c['close']
        atr = c['atr']
        if tp_pct is not None:
            tp = round(close0 * (1 + tp_pct / 100), 3)
        elif tp_mult is not None:
            tp = round(min(close0 + tp_mult * atr, close0 * 1.15), 3)
        else:
            tp = c['rev_tp']
        if sl_pct is not None:
            sl = round(close0 * (1 - sl_pct / 100), 3)
        elif sl_mult is not None:
            sl = round(close0 - sl_mult * atr, 3)
        else:
            sl = c['sl']
        holdings[code] = dict(shares=shares, buy_px=fill_px, buy_date=date,
                              sl0=sl, tp1=tp, atr=atr, high=fill_px, eff_sl=sl,
                              level='轻仓尝试', cost=gross + fee, feat=dict(c))
        return True

    for di, date in enumerate(dates):
        # 1) 卖出
        to_sell = []
        for code, h in list(holdings.items()):
            pr = px(code, date)
            if pr is None:
                continue
            hi, lo, op, cl = float(pr['high']), float(pr['low']), float(pr['open']), float(pr['close'])
            h['high'] = max(h['high'], hi)
            eff_sl = h['sl0']
            if trail_on:
                eff_sl = max(eff_sl, h['high'] - 2.0 * h['atr'])
            if be_trigger is not None and h['high'] >= h['buy_px'] * (1 + be_trigger / 100):
                eff_sl = max(eff_sl, h['buy_px'])
            h['eff_sl'] = eff_sl
            held = date_pos[date] - date_pos[h['buy_date']]
            # 止损
            if sl_mode == 'low':
                if lo <= eff_sl > 0:
                    to_sell.append((code, min(op, eff_sl) if op > 0 else eff_sl, '止损'))
                    continue
            else:  # close 模式：收盘跌破才走（避免盘中假破）
                if cl <= eff_sl > 0:
                    to_sell.append((code, cl, '止损'))
                    continue
            # 止盈
            if h['tp1'] > 0:
                if tp_mode == 'high':
                    if hi >= h['tp1']:
                        to_sell.append((code, max(op, h['tp1']), '止盈'))
                        continue
                else:
                    if cl >= h['tp1']:
                        to_sell.append((code, cl, '止盈'))
                        continue
            # 到期
            if max_hold is not None and held >= max_hold:
                to_sell.append((code, cl, '到期'))
        for code, spx, reason in to_sell:
            h = holdings.pop(code)
            gross = h['shares'] * spx
            fee = max(gross * (bl.COMM + bl.STAMP), bl.MIN_FEE)
            cash += gross - fee
            trades.append(dict(code=code, buy_date=h['buy_date'], buy_px=round(h['buy_px'], 3),
                               sell_date=date, sell_px=round(spx, 3), reason=reason,
                               hold_days=date_pos[date] - date_pos[h['buy_date']],
                               pnl=round(gross - fee - h['cost'], 2),
                               ret=round((spx / h['buy_px'] - 1) * 100, 2),
                               f_rsi6=h['feat'].get('rsi6'), f_pos60=h['feat'].get('pos60'),
                               f_chg20=h['feat'].get('chg20'), f_vol_ratio=h['feat'].get('vol_ratio'),
                               f_temp=h['feat'].get('temp'), f_pct_chg=h['feat'].get('pct_chg')))

        # 2a) pullback 挂单
        if buy_mode == 'pullback':
            for code in list(pending.keys()):
                c = pending[code]
                pr = px(code, date)
                if pr is None:
                    continue
                if float(pr['low']) <= c['buy_lo']:
                    try_buy(c, min(float(pr['open']), c['buy_lo']), date)
                    del pending[code]
                elif di >= c['expire_di']:
                    del pending[code]
        # 2b) 昨日信号今日成交
        if di > 0:
            cands = daily_sigs.get(dates[di - 1], [])
            slots = _topn - len(holdings) - len(pending)
            for c in cands:
                if slots <= 0:
                    break
                code = c['code']
                if code in holdings or code in pending:
                    continue
                pr = px(code, date)
                if pr is None:
                    continue
                op = float(pr['open'])
                p = price[code]
                pos = p.index.get_loc(date)
                if pos > 0:
                    pc = float(p['close'].iloc[pos - 1])
                    if pc > 0 and op / pc - 1 >= bl.LIMIT_UP:
                        continue
                    gap_up = plan.get('max_open_gap_up')
                    if gap_up is not None and pc > 0 and (op / pc - 1) * 100 > gap_up:
                        continue
                if buy_mode == 'pullback':
                    pending[code] = dict(c, expire_di=di + 5)
                    slots -= 1
                else:
                    if try_buy(c, op, date):
                        slots -= 1

        mv = cash
        for code, h in holdings.items():
            pr = px(code, date)
            if pr is not None:
                mv += h['shares'] * float(pr['close'])
        daily.append(dict(date=date, equity=mv))
    eq = pd.DataFrame(daily)
    td = pd.DataFrame(trades)
    if eq.empty:
        return dict(total=0, mdd=0, win=0, avg=0, n=0), td, eq
    tot = (eq['equity'].iloc[-1] / eq['equity'].iloc[0] - 1) * 100
    mdd = ((eq['equity'] / eq['equity'].cummax() - 1).min()) * 100
    n = len(td)
    win = (td['ret'] > 0).mean() * 100 if n else 0
    avg = td['ret'].mean() if n else 0
    return dict(total=round(tot, 1), mdd=round(mdd, 1), win=round(win, 1),
                avg=round(avg, 2), n=n), td, eq


def build_sig(t, rule='union', rsi_max=35, pos_max=0.2, chg20_max=None,
              close_gt_ma60=False, temp_min=None, vol_ratio_max=None,
              use_pct_chg=None, hs_map=None, mkt_gate=None):
    """均值回归信号（可加过滤）。排序分 = 100 - rsi6（越超卖越前）。"""
    r1 = (t['pos60'] <= pos_max) & (t['rsi6'] <= rsi_max)
    r2 = (t['rsi6'] <= 20) & (t['close'] <= t['boll_dn'])
    if rule == 'b3':
        m = r1
    elif rule == 'b2':
        m = r2
    else:
        m = r1 | r2
    if chg20_max is not None:
        m &= (t['chg20'] <= chg20_max)
    if close_gt_ma60:
        m &= (t['close'] > t['ma60'])
    if temp_min is not None:
        m &= (t['temp'] >= temp_min)
    if vol_ratio_max is not None:
        m &= (t['vol_ratio'] <= vol_ratio_max)
    if use_pct_chg is not None:
        m &= (t['pct_chg'] <= use_pct_chg)
    s = t[m].copy()
    if mkt_gate and hs_map:
        def ok(d):
            v = hs_map.get(d)
            if not v or v[1] is None or pd.isna(v[1]):
                return False
            if mkt_gate == 'ma20':
                return v[0] > v[1]
            return v[0] > (v[2] if v[2] is not None and not pd.isna(v[2]) else v[1])
        s = s[s['date'].isin({d for d in t['date'].unique() if ok(d)})]
    s['score'] = (100 - s['rsi6']).round(1)
    s['level'] = '轻仓尝试'
    return s


def main():
    bt, t, hs_map = st.load_all()
    print("加载完成, 表:", t.shape)

    # -------- 阶段1：入场过滤网格 --------
    base_plan = dict(buy_mode='open', trail_on=False)
    rows = []
    for rule in ['b3', 'b2', 'union']:
        for rsi_max in [40, 35, 30, 25, 20]:
            for pos_max in ([0.30, 0.20, 0.15, 0.10] if rule != 'b2' else [0.0]):
                for extra in [dict(), dict(chg20_max=-10), dict(close_gt_ma60=True),
                              dict(temp_min=50), dict(vol_ratio_max=1.0),
                              dict(use_pct_chg=-3)]:
                    if rule != 'b2' and pos_max < 0.2 and 'pos_max' not in str(extra):
                        pass
                    sig = build_sig(t, rule=rule, rsi_max=rsi_max, pos_max=pos_max, **extra)
                    if sig.empty:
                        continue
                    res, td, eq = simulate2(bt, sig, base_plan)
                    if res['n'] < 60:
                        continue
                    rows.append(dict(rule=rule, rsi_max=rsi_max, pos_max=pos_max,
                                     extra=str(extra), **res))
    df = pd.DataFrame(rows).sort_values('win', ascending=False)
    df.to_csv('win_grid_stage1.csv', index=False)
    print("\n=== 阶段1 胜率TOP20（n>=60）===")
    print(df.head(20).to_string())

    # 同时看"胜率>40 且 期望>0.5"的稳健候选中，总收益最高的
    good = df[(df['win'] >= 40) & (df['avg'] > 0.5)].sort_values('total', ascending=False)
    print("\n=== 胜率≥40 且 期望>0.5 的TOP15（按总收益）===")
    print(good.head(15).to_string())


if __name__ == '__main__':
    main()
