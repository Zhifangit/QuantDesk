# -*- coding: utf-8 -*-
"""结构性重构探索报告：均值回归 vs 追涨。"""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
import pandas as pd

FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'
fp = fm.FontProperties(fname=FONT)
plt.rcParams['axes.unicode_minus'] = False
OUT = '/workspace/QuantDesk实盘模式回测报告'
RED, GREEN = '#d9342b', '#1a9c53'

rows = [
    ('基线：开盘追（实盘现状）', -76.4, -81.1, 31.6, -1.18, 708),
    ('回踩 + 关移动止损（上一轮最优）', 1.3, -15.2, 26.0, 0.26, 308),
    ('A1 回踩+关止损+HS300>MA20', 9.8, -14.8, 28.4, 0.45, 194),
    ('A2 回踩+关止损+HS300>MA60', 10.2, -10.0, 28.9, 0.81, 197),
    ('B2 均值回归：rsi6≤20 & 破布林下轨', 14.8, -13.3, 42.2, 0.67, 249),
    ('B3 均值回归：pos60≤0.2 & rsi6≤35', 17.9, -11.8, 42.0, 0.71, 283),
    ('B3 回踩买', 19.7, -6.2, 34.4, 0.84, 247),
    ('B3∪B2 超跌反弹双条件', 23.8, -12.4, 43.4, 0.92, 286),
    ('B3 + HS300>MA20 择时', 16.4, -13.2, 44.3, 1.04, 174),
]
df = pd.DataFrame(rows, columns=['plan', 'total', 'mdd', 'win', 'avg', 'n'])

fig, ax = plt.subplots(figsize=(12, 5.5), dpi=110)
y = range(len(df))
colors = [RED if t >= 0 else GREEN for t in df['total']]
ax.barh(y, df['total'], color=colors, alpha=0.85)
ax.set_yticks(list(y)); ax.set_yticklabels(df['plan'], fontproperties=fp, fontsize=9)
ax.invert_yaxis()
ax.axvline(0, color='#333', lw=0.8)
ax.set_xlabel('总收益%', fontproperties=fp)
ax.set_title('结构性重构：均值回归 vs 追涨（2024-09 ~ 2026-12）', fontproperties=fp, fontsize=13)
ax.grid(alpha=0.2, axis='x')
for i, (v, w) in enumerate(zip(df['total'], df['win'])):
    ax.text(v + (1 if v >= 0 else -3), i, f'{v:+.1f}%  胜{w:.0f}%',
            va='center', fontsize=8.5, fontproperties=fp)
fig.tight_layout()
fig.savefig(f'{OUT}/struct_compare.png', bbox_inches='tight')
print('[chart] struct_compare.png')

tr = ''
for _, r in df.iterrows():
    cls = 'up' if r['total'] >= 0 else 'dn'
    tr += (f"<tr><td>{r['plan']}</td><td class='{cls}'>{r['total']:+.1f}%</td>"
           f"<td class='dn'>{r['mdd']:.1f}%</td><td>{r['win']:.1f}%</td>"
           f"<td class='{'up' if r['avg']>=0 else 'dn'}'>{r['avg']:+.2f}%</td><td>{int(r['n'])}</td></tr>")

html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>结构性重构探索</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,"PingFang SC",sans-serif;background:#f5f6f8;color:#1a1a1a;line-height:1.65;padding:16px;max-width:980px;margin:0 auto}}
h1{{font-size:22px;margin-bottom:4px}} h2{{font-size:16px;margin:22px 0 10px;padding-left:9px;border-left:4px solid #2f6fed}}
.sub{{color:#888;font-size:13px;margin-bottom:16px}}
.box{{border-radius:8px;padding:13px 15px;font-size:13.5px;margin:12px 0}}
.good{{background:#f6ffed;border:1px solid #b7eb8f;color:#1a5c1a}}
.info{{background:#eaf2ff;border:1px solid #b9d0ff;color:#1a4a9c}}
.warn{{background:#fff7e6;border:1px solid #ffd591;color:#8a5a00}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;font-size:12.5px}}
th{{background:#eef1f5;padding:9px;text-align:left;color:#555}} td{{padding:8px 9px;border-top:1px solid #f0f0f0}}
.up{{color:#d9342b}} .dn{{color:#1a9c53}}
img{{width:100%;border-radius:8px;background:#fff;margin:8px 0}}
.foot{{color:#999;font-size:12px;margin-top:20px;border-top:1px solid #e0e0e0;padding-top:12px}}
b{{color:#c0392b}}
</style></head><body>
<h1>结构性重构探索：把"追涨"换成"超跌反弹"</h1>
<div class="sub">2024-09 ~ 2026-12 · 方向A 大盘择时 · 方向B 均值回归 · 已含回踩/关移动止损等前序改造</div>

<div class="box good"><b>核心突破：均值回归（超跌反弹）把胜率从 26% 拉回到 42~43%、总收益从 +1.3% 拉到 +23.8%。</b><br>
两条最简单、最机械的超跌规则——① 60日位置≤0.2 且 RSI6≤35；② RSI6≤20 且收盘跌破布林下轨——取并集（B3∪B2），就是本次最优：<b>+23.8% / 回撤 -12.4% / 胜率 43.4% / 每笔期望 +0.92%</b>，2.28 年约合年化 10%。对比实盘现状 -76.4% 是天翻地覆。</div>

<h2>全部方案对照</h2>
<table><tr><th>方案</th><th>总收益</th><th>最大回撤</th><th>胜率</th><th>每笔期望</th><th>笔数</th></tr>{tr}</table>
<img src="struct_compare.png" alt="结构对比">

<h2>结论怎么读</h2>
<div class="box info">
① <b>方向B（均值回归）是主菜</b>：B3/B2 两条规则单独各自都好（+17.9%/+14.8%），并集 +23.8%，胜率 42~43%，比追涨方案高一整档。且参数邻域（pos60≤0.1、rsi6 放宽到 30）结果依然正——不是孤立过拟合点。<br>
② <b>方向A（大盘择时）是配菜</b>：加 HS300&gt;MA60 到追涨策略上有效（+1.3%→+10.2%、回撤 -15%→-10%）；但和均值回归叠加会互相打架（B3+MA60 变成 -1.7%）。所以择时不要硬叠在反转上；B3+MA20 胜率最高（44.3%）但笔数降到 174。<br>
③ <b>"回踩买"配合均值回归</b>：B3 回踩买回撤只有 <b>-6.2%</b>（全表最低），代价是成交笔数 247&lt;283、胜率 34.4%。追求平滑曲线可选它。<br>
④ <b>仓位</b>：反转信号等级统一按"轻仓尝试"（单票 10%、最多 5 票 = 最多 50% 仓位），还有一半现金没动用——上限空间还很大。<br>
⑤ 选股：选出来的是超跌股，但止盈止损仍沿用原策略的 ATR 口径（sl=1.6ATR，tp=min(close+2.4ATR, +15%)），说明<b>不用改风控，换信号方向就有效</b>。
</div>

<h2>风险与后续</h2>
<div class="box warn">
① <b>样本内风险</b>：这些参数是在 2024-09~2026-12 上比较出来的，虽做了邻域检查，仍需另做样本外/滚动验证；<br>
② <b>幸存者偏差</b>：股票池仍为当前在册 1052 只；<br>
③ <b>容量与成交</b>：反转股超跌时可能流动性差、跌停买不到（回测已过滤涨跌停/一字，但盘口冲击未计）；<br>
④ <b>建议落地路径</b>：先做影子盘（纸上跟踪）1~2 个月，再考虑进实盘；策略建议：保留原四维评分做趋势确认、把"超跌"作为新信号池并行观察。
</div>
<div class="foot">QuantDesk 结构探索 · 仅供策略评估，不构成投资建议 · 历史不代表未来</div>
</body></html>"""
open(f'{OUT}/结构性重构报告.html', 'w').write(html)
print('[report] 结构性重构报告.html done')
