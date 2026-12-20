# -*- coding: utf-8 -*-
"""方案对比：在实盘基线上测试多种提高胜率的改进，输出统一对比表。"""
import sqlite3
import pandas as pd
import numpy as np
import backtest_live as bl

PLANS = {
    'base_基线': {},
    'p1_高入场分75': {'score_light': 75, 'score_full': 85},
    'p2_拒高位pos60<0.85': {'pos60_max': 0.85},
    'p3_拒高RSI6<70': {'rsi6_max': 70},
    'p4_紧移动止损1.2ATR': {'atr_mult': 1.2},
    'p5_宽移动止损2.5ATR': {'atr_mult': 2.5},
    'p6_关移动止损': {'trail_on': False},
    'p7_回踩买区入场': {'buy_mode': 'pullback'},
    'p8_持有5日(不盯止盈)': {'sell_mode': 'hold5'},
    'p9_回踩+高入场分70': {'buy_mode': 'pullback', 'score_light': 70},
    'p10_回踩+拒高位0.88': {'buy_mode': 'pullback', 'pos60_max': 0.88},
    'p11_回踩+宽止损2.5': {'buy_mode': 'pullback', 'atr_mult': 2.5},
}


def summarize(bt, td, eq):
    total = (eq['equity'].iloc[-1] / eq['equity'].iloc[0] - 1) * 100
    peak = eq['equity'].cummax()
    mdd = ((eq['equity'] / peak - 1).min()) * 100
    years = (eq['date'].iloc[-1] - eq['date'].iloc[0]).days / 365.25 if 'date' in eq and pd.api.types.is_datetime64_any_dtype(eq['date']) else 2.28
    cagr = ((eq['equity'].iloc[-1] / eq['equity'].iloc[0]) ** (1 / years) - 1) * 100 if years > 0 else 0
    win = (td['ret'] > 0).mean() * 100 if len(td) else 0
    avg = td['ret'].mean() if len(td) else 0
    tp = td[td['reason'] == '止盈']['ret']
    sl = td[td['reason'] == '止损']['ret']
    return dict(total=round(total,1), cagr=round(cagr,1), mdd=round(mdd,1),
                win=round(win,1), avg=round(avg,2), n=len(td),
                tp_avg=round(tp.mean(),1) if len(tp) else 0,
                sl_avg=round(sl.mean(),1) if len(sl) else 0)


def main():
    db = sqlite3.connect('data/quant.db')
    rows = []
    for name, params in PLANS.items():
        print(f"\n>>> {name} {params}")
        bt = bl.LiveBacktester(db, '2024-09-01', '2026-12-15', params=params).run()
        td = pd.DataFrame(bt.trades)
        eq = pd.DataFrame(bt.daily)
        eq['date'] = pd.to_datetime(eq['date'])
        s = summarize(bt, td, eq)
        s['plan'] = name
        rows.append(s)
        print(f"    总收益{s['total']}% 胜率{s['win']}% 期望{s['avg']}% "
              f"回撤{s['mdd']}% 笔数{s['n']}")
    df = pd.DataFrame(rows).set_index('plan')
    df.to_csv('compare_results.csv')
    print("\n" + "=" * 100)
    print("方案对比（按总收益排序）")
    print("=" * 100)
    print(df.sort_values('total', ascending=False).to_string())
    db.close()


if __name__ == '__main__':
    main()
