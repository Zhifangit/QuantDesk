# -*- coding: utf-8 -*-
"""原打法（四维评分+主升档位）2015-2026 回测，与均值回归族对比。"""
import sqlite3
import numpy as np
import pandas as pd

import struct_test as st
import rolling_long as rl

OUT_TBL = 'sigtable_strat_long.pkl'


def load_bt():
    bt = rl.load_price()
    db = sqlite3.connect('data/quant.db')
    names = {}
    for r in db.execute("select code,name from concept_member union select code,name from ind_member"):
        names[r[0]] = r[1]
    db.close()
    bt.names = names
    return bt


def build_levels(t):
    """按 backtest_live._level 的原始口径生成每日信号（LLM观点用机器band_hi代理，同前）。"""
    base = (t['big_day'] == 1) & (t['temp'] >= 30) & (t['band_hi'] >= 40)
    full = (base & (t['score'] >= 82) & (t['band_hi'] >= 85) & (t['rr_now'] >= 1.4)
            & (t['mkt'] > -6) & (t['over'] == 0) & (t['temp'] >= 50))
    light = base & (t['score'] >= 60) & ((t['rr_now'] >= 0.9) | (t['rr_zone'] >= 2.0))
    s = t[full | light].copy()
    s['level'] = np.where(full[s.index], '满仓猛干', '轻仓尝试')
    return s


def year_stats(bt, sig, plan, start, end):
    m, td, eq = st.simulate(bt, sig, plan) if (start is None) else (None, None, None)
    return m


def main():
    t = pd.read_pickle(OUT_TBL)
    print("原打法长表:", t.shape, t['date'].min(), t['date'].max())
    bt = load_bt()
    sig = build_levels(t)
    print("信号数:", len(sig), "日均:", round(len(sig) / t['date'].nunique(), 1),
          "满仓:", int((sig['level'] == '满仓猛干').sum()),
          "轻仓:", int((sig['level'] == '轻仓尝试').sum()))

    plans = {
        '原打法_移动止损开(ATR2.0)': dict(buy_mode='open', trail_on=True, atr_mult=2.0),
        '原打法_移动止损关': dict(buy_mode='open', trail_on=False),
    }
    for pname, plan in plans.items():
        m, td, eq = st.simulate(bt, sig, plan)
        print(f"\n=== {pname} 2015-2026 全段 ===")
        print(m)
        # 分年
        eq2 = eq.copy()
        eq2['date'] = pd.to_datetime(eq2['date'])
        eq2 = eq2.set_index('date')['equity']
        yr = eq2.resample('YE').last()
        yr_ret = yr.pct_change() * 100
        yr_ret.iloc[0] = (yr.iloc[0] / 1000000 - 1) * 100
        td2 = td.copy()
        td2['year'] = pd.to_datetime(td2['buy_date']).dt.year
        print("分年:")
        for y in sorted(set(eq2.index.year)):
            r = yr_ret[yr_ret.index.year == y].iloc[-1] if (yr_ret.index.year == y).any() else np.nan
            ty = td2[td2['year'] == y]
            w = (ty['ret'] > 0).mean() * 100 if len(ty) else 0
            a = ty['ret'].mean() if len(ty) else 0
            print(f"  {y}: 收益{r:+.1f}% 胜{w:.1f}% 期{a:+.2f}% n={len(ty)}")
        td.to_csv(f'orig_{pname}.trades.csv', index=False)

        # 子区间对照：2024-09~2026-12
        if '移动止损开' in pname:
            from types import SimpleNamespace
            sub = sig[(sig['date'] >= '2024-09-01') & (sig['date'] <= '2026-12-15')]
            # struct_test.simulate 不支持日期过滤，临时截取 bt.dates
            import copy
            bt2 = copy.copy(bt)
            bt2.dates = [d for d in bt.dates if '2024-09-01' <= d <= '2026-12-15']
            bt2.date_pos = {d: i for i, d in enumerate(bt2.dates)}
            ms, _, _ = st.simulate(bt2, sub, plan)
            print("  子区间 2024-09~2026-12:", ms)

    # 直接拿之前的 reversal 结果对比（从 rolling_static_yearly.csv）
    try:
        sy = pd.read_csv('rolling_static_yearly.csv')
        print("\n=== 均值回归族 yearly（前次结果）===")
        print(sy.pivot_table(index='year', columns='static', values='ret').round(1).to_string())
    except Exception as e:
        print("(静态对比加载失败)", e)


if __name__ == '__main__':
    main()
