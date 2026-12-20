# -*- coding: utf-8 -*-
"""归因可视化：各维度分组的胜率/期望贡献。A股红涨绿跌。"""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
import pandas as pd

FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'
fp = fm.FontProperties(fname=FONT)
plt.rcParams['axes.unicode_minus'] = False
RED, GREEN = '#d9342b', '#1a9c53'
td = pd.read_csv('attr_base_trades.csv')
OUT = '/workspace/QuantDesk实盘模式回测报告'


def series(col, bins, labels):
    s = pd.cut(td[col], bins=bins, labels=labels, include_lowest=True)
    g = td.groupby(s, observed=True).agg(
        n=('ret', 'size'), win=('ret', lambda x: (x > 0).mean() * 100),
        avg=('ret', 'mean'), total=('pnl', 'sum'))
    return g


panels = [
    ('持有天数（1日止损占37%亏损）', series('hold_days', [0,1,2,3,5,100], ['1天','2天','3天','4-5天','>5天'])),
    ('趋势分（12-18胜率仅16%）', series('f_trend', [0,12,18,25.1], ['<12','12-18','18-25'])),
    ('RSI6（65-80是主力亏损区）', series('f_rsi6', [0,50,65,80,101], ['<50','50-65','65-80','>80'])),
    ('60日位置', series('f_pos60', [0,0.5,0.7,0.85,0.95,1.01], ['<0.5','0.5-0.7','0.7-0.85','0.85-0.95','>0.95'])),
    ('温度', series('f_temp', [0,40,50,60,70,101], ['<40','40-50','50-60','60-70','>70'])),
    ('共振档（三条全中反而更差）', series('f_band_hi', [0,84,101], ['84两条','100全中'])),
]

fig, axes = plt.subplots(3, 2, figsize=(13, 12), dpi=105)
for ax, (title, g) in zip(axes.flat, panels):
    colors = [RED if v >= 0 else GREEN for v in g['avg']]
    bars = ax.bar(range(len(g)), g['avg'], color=colors, alpha=0.85)
    ax.axhline(0, color='#333', lw=0.7)
    ax.set_xticks(range(len(g)))
    ax.set_xticklabels([f"{x}\n(n={int(n)})" for x, n in zip(g.index, g['n'])], fontproperties=fp, fontsize=9)
    ax.set_title(title, fontproperties=fp, fontsize=11)
    ax.set_ylabel('平均单笔收益%', fontproperties=fp, fontsize=9)
    ax.grid(alpha=0.2, axis='y')
    for i, (v, w) in enumerate(zip(g['avg'], g['win'])):
        ax.text(i, v + (0.1 if v >= 0 else -0.25), f'{v:.1f}%\n胜{w:.0f}%',
                ha='center', fontsize=7.5, fontproperties=fp)
    for lab in ax.get_yticklabels():
        lab.set_fontproperties(fp)
fig.suptitle('实盘模式回测 · 亏损来源归因（708笔）', fontproperties=fp, fontsize=15, y=0.995)
fig.tight_layout(rect=[0, 0, 1, 0.98])
fig.savefig(f'{OUT}/attribution.png', bbox_inches='tight')
print('[chart] attribution.png done')
