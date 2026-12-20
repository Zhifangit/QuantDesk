# -*- coding: utf-8 -*-
"""归因分析：找出实盘模式回测中负期望集中的信号类别。"""
import sqlite3
import sys
import pandas as pd
import numpy as np
import backtest_live as bl

pd.set_option('display.width', 200)
pd.set_option('display.max_columns', 50)


def run_baseline(db, params=None, tag='base'):
    bt = bl.LiveBacktester(db, '2024-09-01', '2026-12-15', params=params).run()
    td = pd.DataFrame(bt.trades)
    td.to_csv(f'attr_{tag}_trades.csv', index=False)
    eq = pd.DataFrame(bt.daily)
    eq.to_csv(f'attr_{tag}_equity.csv', index=False)
    return bt, td, eq


def group_report(td, col, bins=None, labels=None, top=False):
    """按列分组统计胜率/期望/贡献"""
    s = td[col].copy()
    if bins is not None:
        s = pd.cut(s, bins=bins, labels=labels, include_lowest=True)
    g = td.groupby(s, observed=True).agg(
        n=('ret', 'size'),
        win=('ret', lambda x: (x > 0).mean() * 100),
        avg=('ret', 'mean'),
        total_pnl=('pnl', 'sum'),
    ).round(2)
    g['contrib'] = (g['total_pnl'] / td['pnl'].sum() * 100).round(1)
    g = g.sort_values('total_pnl')
    return g


def main():
    db = sqlite3.connect('data/quant.db')
    print("=" * 70)
    print("跑完整区间基线（带入场特征）...")
    bt, td, eq = run_baseline(db, tag='base')
    print(f"基线完成：{len(td)}笔, 总收益 {(eq['equity'].iloc[-1]/eq['equity'].iloc[0]-1)*100:.1f}%")
    print("=" * 70)

    # 总体
    print(f"\n总体：胜率 {(td['ret']>0).mean()*100:.1f}% 平均 {td['ret'].mean():.2f}% "
          f"总盈亏 {td['pnl'].sum():,.0f}")

    # ==== 维度归因 ====
    dims = [
        ('入场分数 f_score', 'f_score', [0,60,65,70,75,80,100],
         ['<60','60-65','65-70','70-75','75-80','80+']),
        ('机器共振档 f_band_hi', 'f_band_hi', [0,40,70,85,100],
         ['40-69','70-84','85+']),
        ('60日位置 f_pos60', 'f_pos60', [0,0.5,0.7,0.85,0.95,1.01],
         ['<0.5','0.5-0.7','0.7-0.85','0.85-0.95','>0.95']),
        ('RSI6 f_rsi6', 'f_rsi6', [0,50,65,80,101],
         ['<50','50-65','65-80','>80']),
        ('量比 f_vol_ratio', 'f_vol_ratio', [0,0.8,1.0,1.5,2.5,100],
         ['<0.8','0.8-1.0','1.0-1.5','1.5-2.5','>2.5']),
        ('20日涨幅 f_chg20', 'f_chg20', [-100,0,10,20,30,1000],
         ['<0','0-10','10-20','20-30','>30']),
        ('温度 f_temp', 'f_temp', [0,30,50,70,101],
         ['<30','30-50','50-70','>70']),
        ('赔率 f_rr_now', 'f_rr_now', [0,0.9,1.4,2,3,100],
         ['<0.9','0.9-1.4','1.4-2','2-3','>3']),
        ('档位 f_level', 'f_level', None, None),
        ('持有天数', 'hold_days', [0,1,2,3,5,100],
         ['1天','2天','3天','4-5天','>5天']),
    ]
    for title, col, bins, labels in dims:
        print(f"\n{'='*70}\n■ {title}")
        print(group_report(td, col, bins, labels).to_string())

    # 四维分维度
    print(f"\n{'='*70}\n■ 四维分（越低/越高哪维在亏）")
    for col in ['f_trend','f_mom','f_vol','f_pos']:
        r = group_report(td, col, [0,5,10,15,20,25.1], ['0-5','5-10','10-15','15-20','20-25'])
        print(f"\n-- {col} --")
        print(r.to_string())

    db.close()


if __name__ == '__main__':
    main()
