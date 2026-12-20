# -*- coding: utf-8 -*-
"""共享数据加载，多方案快速对比（提高胜率）。"""
import sqlite3
from collections import defaultdict
import pandas as pd
import backtest_live as bl

# 复用同一个已加载实例的数据，避免重复 _load
db = sqlite3.connect('data/quant.db')
base = bl.LiveBacktester(db, '2024-09-01', '2026-12-15')
print("加载基础数据一次...")
# 手动加载（跳过 run）
base.db.row_factory = sqlite3.Row
base._load()

PLANS = {
    '回踩入场(基准)': {'buy_mode': 'pullback'},
    '回踩+宽止损2.5': {'buy_mode': 'pullback', 'atr_mult': 2.5},
    '回踩+关移动止损': {'buy_mode': 'pullback', 'trail_on': False},
    '回踩+持有5日': {'buy_mode': 'pullback', 'sell_mode': 'hold5'},
}

results = []
for name, params in PLANS.items():
    bt = bl.LiveBacktester.__new__(bl.LiveBacktester)
    # 共享已加载数据
    bt.db, bt.start, bt.end = db, base.start, base.end
    bt.dates, bt.date_pos = base.dates, base.date_pos
    bt.temp, bt.hs300, bt.names = base.temp, base.hs300, base.names
    bt.price, bt.feat = base.price, base.feat
    bt.trades, bt.daily, bt.signals = [], [], defaultdict(list)
    P = dict(score_full=82, score_light=60, band_full=85, band_light=40,
             rr_full=1.4, rr_light=0.9, temp_ban=30, temp_full=50,
             pos60_max=None, rsi6_max=None, atr_mult=2.0, trail_on=True,
             buy_mode='open', sell_mode='sl_tp', trend_min=0, reject_over=False)
    P.update(params)
    bt.P = P
    # 覆盖 _level 加入 trend_min / reject_over
    orig_level = bt._level
    def make_level(P):
        def level(code, date):
            lv = orig_level(code, date)
            if not lv:
                return None
            if P.get('trend_min') and lv.get('trend', 0) < P['trend_min']:
                return None
            if P.get('reject_over') and lv.get('over'):
                return None
            return lv
        return level
    bt._level = make_level(P)
    bt.run()
    td = pd.DataFrame(bt.trades); eq = pd.DataFrame(bt.daily)
    if not len(td):
        results.append(dict(plan=name, n=0))
        continue
    tot = (eq['equity'].iloc[-1]/eq['equity'].iloc[0]-1)*100
    mdd = ((eq['equity']/eq['equity'].cummax()-1).min())*100
    win = (td['ret']>0).mean()*100
    results.append(dict(plan=name, total=round(tot,1), mdd=round(mdd,1),
                        win=round(win,1), avg=round(td['ret'].mean(),2),
                        n=len(td)))
    print(f"  {name}: 总{tot:.1f}% 回撤{mdd:.1f}% 胜率{win:.1f}% 期望{td['ret'].mean():.2f}% 笔数{len(td)}")

df = pd.DataFrame(results).set_index('plan')
df.to_csv('compare_fast_results.csv')
print("\n" + "="*80)
print(df.sort_values('total', ascending=False).to_string())
db.close()
