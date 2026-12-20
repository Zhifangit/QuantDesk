# -*- coding: utf-8 -*-
"""结构性重构探索：预计算信号表 + 快速事件模拟。
方向 A：大盘择时开关（沪深300均线/温度门槛）
方向 B：均值回归入场（超跌反弹，与追涨相反）
"""
import os
import pickle
import sqlite3
import math
from collections import defaultdict

import numpy as np
import pandas as pd

import engine
from backtest import _f
import backtest_live as bl

TABLE_PATH = 'sigtable.pkl'


# ---------------------------------------------------------------------------
# 1) 预计算信号表（全部日期 × 全部票，不含任何门槛过滤，只做基础价格/涨跌停过滤）
# ---------------------------------------------------------------------------
def build_signal_table():
    db = sqlite3.connect('data/quant.db')
    bt = bl.LiveBacktester(db, '2024-09-01', '2026-12-15')
    print("[table] 数据已加载，开始扫描...")
    # 大盘均线（沪深300）
    hs = pd.Series(bt.hs300).sort_index()
    hs.index = pd.to_datetime(hs.index)
    hs = hs[~hs.index.duplicated()].sort_index()
    hs_ma20 = hs.rolling(20).mean()
    hs_ma60 = hs.rolling(60).mean()
    hs_map = {d.strftime('%Y-%m-%d'): (v, hs_ma20.get(d), hs_ma60.get(d))
              for d, v in hs.items()}

    rows = []
    for di, date in enumerate(bt.dates):
        for code, ff in bt.feat.items():
            if date not in ff.index:
                continue
            p = bt.price.get(code)
            if p is None or date not in p.index:
                continue
            fr = ff.loc[date]
            pr = p.loc[date]
            close = float(pr['close'])
            if not (2.0 <= close <= 200.0):
                continue
            pct = _f(fr.get('pct_chg'), 0)
            if abs(pct) >= 9.75:
                continue
            f = fr.to_dict()
            band = engine.allowed_bands(f)
            over, _ = engine.is_overheat(f)
            z = engine.price_zones(f)
            N = z['atr_N']
            rows.append(dict(
                date=date, code=code, close=close,
                score=f['score'], band_hi=band['hi'], over=int(bool(over)),
                rr_now=z['rr_now'], rr_zone=z['rr_zone'],
                sl=z['sl'], tp1=z['tp1'], atr=N, buy_lo=z['buy_lo'],
                rev_tp=round(min(close + 2.4 * N, close * 1.15), 3),
                temp=round(float(bt.temp.get(date, 50.0)), 1),
                mkt=round(bt._mkt_adj(date), 2),
                trend=f.get('score_trend', 0), mom=f.get('score_mom', 0),
                vol=f.get('score_vol', 0), pos=f.get('score_pos', 0),
                pos60=round(_f(f.get('pos_in_60d'), 0), 3),
                pos250=round(_f(f.get('pos_in_250d'), 0), 3),
                rsi6=_f(f.get('rsi6'), 0), rsi12=_f(f.get('rsi12'), 0),
                vol_ratio=_f(f.get('vol_ratio'), 1), pct_chg=pct,
                chg20=_f(f.get('chg20'), 0), ma_bull=int(bool(f.get('ma_bull'))),
                big_day=int(bool(f.get('big_day_20'))),
                ma20=_f(f.get('ma20'), 0), ma60=_f(f.get('ma60'), 0),
                boll_dn=_f(f.get('boll_dn'), 0), hi20=_f(f.get('hi20'), 0),
            ))
        if di % 60 == 0:
            print(f"  [{di+1}/{len(bt.dates)}] {date} rows={len(rows)}")
    t = pd.DataFrame(rows)
    t.to_pickle(TABLE_PATH)
    print(f"[table] 完成 {len(t)} 行 -> {TABLE_PATH}")
    return bt, t, hs_map


def load_all():
    if not os.path.exists(TABLE_PATH):
        return build_signal_table()
    db = sqlite3.connect('data/quant.db')
    bt = bl.LiveBacktester(db, '2024-09-01', '2026-12-15')
    t = pd.read_pickle(TABLE_PATH)
    hs = pd.Series(bt.hs300).sort_index()
    hs.index = pd.to_datetime(hs.index)
    hs = hs[~hs.index.duplicated()].sort_index()
    ma20, ma60 = hs.rolling(20).mean(), hs.rolling(60).mean()
    hs_map = {d.strftime('%Y-%m-%d'): (v, ma20.get(d), ma60.get(d)) for d, v in hs.items()}
    return bt, t, hs_map


# ---------------------------------------------------------------------------
# 2) 方案过滤 → 每日信号表
# ---------------------------------------------------------------------------
def strategy_signals(t, hs_map, plan):
    """原策略（四维评分）信号 + 可选大盘择时/温度门槛"""
    m = (t['big_day'] == 1)
    m &= (t['score'] >= plan.get('score_light', 60))
    m &= (t['band_hi'] >= plan.get('band_light', 40))
    m &= (t['temp'] >= plan.get('temp_ban', 30))
    if plan.get('pos60_max') is not None:
        m &= t['pos60'] <= plan['pos60_max']
    if plan.get('rsi6_max') is not None:
        m &= t['rsi6'] <= plan['rsi6_max']
    if plan.get('trend_min'):
        m &= t['trend'] >= plan['trend_min']
    if plan.get('reject_over'):
        m &= t['over'] == 0
    # 满仓闸
    full = (m & (t['score'] >= plan.get('score_full', 82)) & (t['band_hi'] >= plan.get('band_full', 85))
            & (t['rr_now'] >= plan.get('rr_full', 1.4)) & (t['mkt'] > -6)
            & (t['over'] == 0) & (t['temp'] >= plan.get('temp_full', 50)))
    light = (m & (t['score'] >= plan.get('score_light', 60))
             & ((t['rr_now'] >= plan.get('rr_light', 0.9)) | (t['rr_zone'] >= 2.0)))
    s = t[full | light].copy()
    s['level'] = np.where(full[s.index], '满仓猛干', '轻仓尝试')
    # 大盘择时开关
    gate = plan.get('mkt_gate')
    if gate:
        def ok(d):
            v = hs_map.get(d)
            if not v or v[1] is None or pd.isna(v[1]):
                return False
            if gate == 'ma20':
                return v[0] > v[1]
            if gate == 'ma60':
                return v[0] > (v[2] if v[2] is not None and not pd.isna(v[2]) else v[1])
            return True
        dates_ok = {d for d in t['date'].unique() if ok(d)}
        s = s[s['date'].isin(dates_ok)]
    return s


def reversal_signals(t, plan):
    """均值回归信号：超跌反弹。"""
    m = pd.Series(True, index=t.index)
    rule = plan.get('rev_rule', 'r1')
    if rule == 'r1':     # 趋势内深调：长趋势向上 + 短线超卖
        m &= (t['close'] > t['ma60']) & (t['rsi6'] <= plan.get('rsi_max', 30))
    elif rule == 'r2':   # 极端超跌：破布林下轨 + RSI 极低
        m &= (t['rsi6'] <= plan.get('rsi_max', 20)) & (t['close'] <= t['boll_dn'])
    elif rule == 'r3':   # 中低位超卖
        m &= (t['pos60'] <= plan.get('pos_max', 0.2)) & (t['rsi6'] <= plan.get('rsi_max', 35))
    s = t[m].copy()
    s['level'] = '轻仓尝试'
    s['score'] = (100 - s['rsi6']).round(1)     # 越超卖排序越前
    if plan.get('mkt_gate'):
        hs_map = plan['_hs_map']
        def ok(d):
            v = hs_map.get(d)
            if not v or v[1] is None or pd.isna(v[1]):
                return False
            if plan['mkt_gate'] == 'ma20':
                return v[0] > v[1]
            return v[0] > (v[2] if v[2] is not None and not pd.isna(v[2]) else v[1])
        s = s[s['date'].isin({d for d in t['date'].unique() if ok(d)})]
    return s


# ---------------------------------------------------------------------------
# 3) 快速事件模拟（与 LiveBacktester.run 同逻辑，信号从表中来）
# ---------------------------------------------------------------------------
def simulate(bt, sig_df, plan):
    TOPN = 5
    CAPITAL = bl.CAPITAL
    buy_mode = plan.get('buy_mode', 'pullback')
    trail_on = plan.get('trail_on', False)
    atr_mult = plan.get('atr_mult', 2.0)
    sell_mode = plan.get('sell_mode', 'sl_tp')
    use_rev = plan.get('signal_mode') == 'reversal'
    tp_col = 'rev_tp' if use_rev else 'tp1'

    # 每日信号：排序（满仓优先，然后 score 降序）取前 5
    sig_df = sig_df.copy()
    sig_df['prio'] = (sig_df['level'] != '满仓猛干').astype(int)
    sig_df = sig_df.sort_values(['date', 'prio', 'score', 'code'], ascending=[True, True, False, True])
    daily_sigs = {d: g.head(TOPN).to_dict('records') for d, g in sig_df.groupby('date')}

    cash = CAPITAL
    holdings, pending = {}, {}
    trades, daily = [], []
    dates = bt.dates
    dpos = bt.date_pos

    def px(code, date):
        p = bt.price.get(code)
        if p is None or date not in p.index:
            return None
        return p.loc[date]

    def try_buy(c, fill_px, date):
        nonlocal cash
        code = c['code']
        if code in holdings or fill_px <= 0:
            return False
        w = bl.POS_FULL if c['level'] == '满仓猛干' else bl.POS_LIGHT
        spend = min(CAPITAL * w, cash)
        shares = math.floor(spend / fill_px / 100) * 100
        if shares <= 0:
            return False
        gross = shares * fill_px
        fee = max(gross * bl.COMM, bl.MIN_FEE)
        if gross + fee > cash:
            return False
        cash -= gross + fee
        holdings[code] = dict(shares=shares, buy_px=fill_px, buy_date=date,
                              sl0=c['sl'], tp1=c[tp_col], atr=c['atr'],
                              high=fill_px, eff_sl=c['sl'], level=c['level'],
                              cost=gross + fee, feat=dict(c))
        return True

    for di, date in enumerate(dates):
        # 1) 卖出检测
        to_sell = []
        for code, h in list(holdings.items()):
            pr = px(code, date)
            if pr is None:
                continue
            hi, lo, op = float(pr['high']), float(pr['low']), float(pr['open'])
            h['high'] = max(h['high'], hi)
            eff_sl = max(h['sl0'], h['high'] - atr_mult * h['atr']) if trail_on else h['sl0']
            h['eff_sl'] = eff_sl
            if sell_mode == 'hold5' and dpos[date] - dpos[h['buy_date']] >= 5:
                to_sell.append((code, float(pr['close']), '到期'))
                continue
            if eff_sl > 0 and lo <= eff_sl:
                to_sell.append((code, min(op, eff_sl) if op > 0 else eff_sl, '止损'))
                continue
            if h['tp1'] > 0 and hi >= h['tp1']:
                to_sell.append((code, max(op, h['tp1']), '止盈'))
        for code, spx, reason in to_sell:
            h = holdings.pop(code)
            gross = h['shares'] * spx
            fee = max(gross * (bl.COMM + bl.STAMP), bl.MIN_FEE)
            cash += gross - fee
            rec = dict(code=code, name=bt.names.get(code, ''),
                       buy_date=h['buy_date'], buy_px=round(h['buy_px'], 3),
                       sell_date=date, sell_px=round(spx, 3), reason=reason,
                       hold_days=dpos[date] - dpos[h['buy_date']],
                       pnl=round(gross - fee - h['cost'], 2),
                       ret=round((spx / h['buy_px'] - 1) * 100, 2))
            for k in ('score', 'band_hi', 'trend', 'mom', 'vol', 'pos', 'pos60',
                      'rsi6', 'rsi12', 'vol_ratio', 'pct_chg', 'chg20', 'rr_now',
                      'temp', 'mkt', 'level', 'ma_bull', 'over', 'close'):
                rec['f_' + k] = h['feat'].get(k)
            trades.append(rec)

        # 2a) pullback 挂单触发
        if buy_mode == 'pullback':
            for code in list(pending.keys()):
                c = pending[code]
                pr = px(code, date)
                if pr is None:
                    continue
                if float(pr['low']) <= c['buy_lo']:
                    fill = min(float(pr['open']), c['buy_lo'])
                    try_buy(c, fill, date)
                    del pending[code]
                elif di >= c['expire_di']:
                    del pending[code]

        # 2b) 昨日信号 → 今日成交
        if di > 0:
            cands = daily_sigs.get(dates[di - 1], [])
            slots = TOPN - len(holdings) - len(pending)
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
                p = bt.price[code]
                pos = p.index.get_loc(date)
                if pos > 0:
                    pc = float(p['close'].iloc[pos - 1])
                    if pc > 0 and op / pc - 1 >= bl.LIMIT_UP:
                        continue
                if buy_mode == 'pullback':
                    pending[code] = dict(c, expire_di=di + 5)
                    slots -= 1
                else:
                    if try_buy(c, op, date):
                        slots -= 1

        # 3) 净值
        mv = cash
        for code, h in holdings.items():
            pr = px(code, date)
            if pr is not None:
                mv += h['shares'] * float(pr['close'])
        daily.append(dict(date=date, equity=mv, cash=cash, n_hold=len(holdings)))

    eq = pd.DataFrame(daily)
    eq['date'] = pd.to_datetime(eq['date'])
    td = pd.DataFrame(trades)
    tot = (eq['equity'].iloc[-1] / eq['equity'].iloc[0] - 1) * 100
    mdd = ((eq['equity'] / eq['equity'].cummax() - 1).min()) * 100
    win = (td['ret'] > 0).mean() * 100 if len(td) else 0
    avg = td['ret'].mean() if len(td) else 0
    return dict(total=round(tot, 1), mdd=round(mdd, 1), win=round(win, 1),
                avg=round(avg, 2), n=len(td)), td, eq


def main():
    bt, t, hs_map = load_all()
    print("表行数:", len(t), "日期:", t['date'].min(), t['date'].max())

    plans = {
        '0_基线(开盘追)': dict(signal_mode='strategy', buy_mode='open', trail_on=True),
        '1_回踩+关移动止损': dict(signal_mode='strategy', buy_mode='pullback', trail_on=False),
        '2_A1_回踩+关止损+HS300>MA20': dict(signal_mode='strategy', buy_mode='pullback', trail_on=False, mkt_gate='ma20'),
        '3_A2_回踩+关止损+HS300>MA60': dict(signal_mode='strategy', buy_mode='pullback', trail_on=False, mkt_gate='ma60'),
        '4_A3_回踩+关止损+温度>=50': dict(signal_mode='strategy', buy_mode='pullback', trail_on=False, temp_ban=50),
        '5_B1_反转(rsi6<=30&close>ma60)开盘买': dict(signal_mode='reversal', rev_rule='r1', buy_mode='open', trail_on=False),
        '6_B1_反转+HS300>MA20': dict(signal_mode='reversal', rev_rule='r1', buy_mode='open', trail_on=False, mkt_gate='ma20'),
        '7_B2_反转(rsi6<=20&破布林下轨)': dict(signal_mode='reversal', rev_rule='r2', buy_mode='open', trail_on=False),
        '8_B3_反转(pos60<=0.2&rsi6<=35)': dict(signal_mode='reversal', rev_rule='r3', buy_mode='open', trail_on=False),
    }

    out = []
    for name, plan in plans.items():
        if plan.get('signal_mode') == 'reversal':
            plan['_hs_map'] = hs_map
            sig = reversal_signals(t, plan)
        else:
            sig = strategy_signals(t, hs_map, plan)
        res, td, eq = simulate(bt, sig, plan)
        res['plan'] = name
        out.append(res)
        print(f"{name}: 总{res['total']}% 回撤{res['mdd']}% 胜率{res['win']}% 期望{res['avg']}% 笔数{res['n']}")
        td.to_csv(f'struct_{name}.csv', index=False)

    df = pd.DataFrame(out).set_index('plan')
    df.to_csv('struct_results.csv')
    print("\n" + "=" * 90)
    print(df.sort_values('total', ascending=False).to_string())


if __name__ == '__main__':
    main()
