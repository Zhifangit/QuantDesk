# -*- coding: utf-8 -*-
"""从已导出的 attr_base_trades.csv 做归因（不重跑回测）。"""
import pandas as pd
import numpy as np

pd.set_option('display.width', 220)
pd.set_option('display.max_columns', 60)
td = pd.read_csv('attr_base_trades.csv')

print(f"总体：{len(td)}笔 胜率{(td['ret']>0).mean()*100:.1f}% "
      f"平均{td['ret'].mean():.2f}% 总盈亏{td['pnl'].sum():,.0f}\n")


def grp(col, bins=None, labels=None):
    s = td[col]
    if bins is not None:
        s = pd.cut(s, bins=bins, labels=labels, include_lowest=True)
    g = td.groupby(s, observed=True).agg(
        n=('ret', 'size'), win=('ret', lambda x: (x>0).mean()*100),
        avg=('ret','mean'), total=('pnl','sum')).round(2)
    g['贡献%'] = (g['total']/td['pnl'].sum()*100).round(1)
    return g.sort_values('total')


dims = [
    ('入场分数', 'f_score', [0,65,70,75,80,100], ['<65','65-70','70-75','75-80','80+']),
    ('共振档band_hi', 'f_band_hi', [0,84,101], ['84(两条)','100(三条全中)']),
    ('60日位置', 'f_pos60', [0,0.5,0.7,0.85,0.95,1.01], ['<0.5','0.5-0.7','0.7-0.85','0.85-0.95','>0.95']),
    ('RSI6', 'f_rsi6', [0,50,65,80,101], ['<50','50-65','65-80','>80']),
    ('量比', 'f_vol_ratio', [0,0.8,1.0,1.5,2.5,100], ['<0.8','0.8-1','1-1.5','1.5-2.5','>2.5']),
    ('20日涨幅', 'f_chg20', [-100,0,10,20,30,1000], ['<0','0-10','10-20','20-30','>30']),
    ('温度', 'f_temp', [0,40,50,60,70,101], ['<40','40-50','50-60','60-70','>70']),
    ('现价赔率rr', 'f_rr_now', [0,0.9,1.4,2,3,100], ['<0.9','0.9-1.4','1.4-2','2-3','>3']),
    ('档位', 'f_level', None, None),
    ('过热标记', 'f_over', None, None),
    ('多头排列', 'f_ma_bull', None, None),
    ('持有天数', 'hold_days', [0,1,2,3,5,100], ['1天','2天','3天','4-5天','>5天']),
    ('四维-趋势', 'f_trend', [0,8,12,18,25.1], ['<8','8-12','12-18','18-25']),
    ('四维-动能', 'f_mom', [0,8,15,20,25.1], ['<8','8-15','15-20','20-25']),
    ('四维-量能', 'f_vol', [0,8,15,20,25.1], ['<8','8-15','15-20','20-25']),
    ('四维-位置', 'f_pos', [0,8,15,20,25.1], ['<8','8-15','15-20','20-25']),
]
for title, col, bins, labels in dims:
    print(f"\n{'='*60}\n■ {title}")
    print(grp(col, bins, labels).to_string())
