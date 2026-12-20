# -*- coding: utf-8 -*-
"""生成"归因+改进"最终 HTML 报告：方案对比表 + 归因图 + 最优方案净值对比。"""
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
import pandas as pd

FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'
fp = fm.FontProperties(fname=FONT)
plt.rcParams['axes.unicode_minus'] = False
RED, GREEN, BLUE = '#d9342b', '#1a9c53', '#2f6fed'
OUT = '/workspace/QuantDesk实盘模式回测报告'

# 方案对比数据（来自 compare_fast.py / compare_fast2.py 实测）
plans = [
    ('回踩 + 关移动止损', 1.3, -15.2, 26.0, 0.26, 308, True),
    ('回踩 + 宽止损2.5ATR', -15.0, -25.4, 27.2, -0.23, 357, False),
    ('回踩入场', -28.3, -37.2, 31.0, -0.39, 394, False),
    ('回踩 + 持有5日', -31.8, -38.3, 33.8, -0.39, 468, False),
    ('回踩 + 趋势强18', -33.8, -40.5, 29.9, -0.49, 394, False),
    ('回踩 + 拒过热', -50.7, -56.0, 28.7, -0.85, 383, False),
    ('基线：开盘直接追（实盘现状）', -76.4, -81.1, 31.6, -1.18, 708, False),
]

# 方案对比图：收益 vs 胜率（双轴散点/柱）
df = pd.DataFrame(plans, columns=['plan','total','mdd','win','avg','n','best'])
fig, axes = plt.subplots(1, 2, figsize=(14, 5.2), dpi=110)

colors = [RED if t >= 0 else GREEN for t in df['total']]
ax = axes[0]
y = range(len(df))
ax.barh(y, df['total'], color=colors, alpha=0.85)
ax.set_yticks(list(y)); ax.set_yticklabels(df['plan'], fontproperties=fp, fontsize=9)
ax.axvline(0, color='#333', lw=0.8)
ax.invert_yaxis()
ax.set_xlabel('总收益%', fontproperties=fp)
ax.set_title('各方案总收益（红正绿负）', fontproperties=fp, fontsize=12)
ax.grid(alpha=0.2, axis='x')
for i, v in enumerate(df['total']):
    ax.text(v + (1 if v >= 0 else -3), i, f'{v:+.1f}%', va='center', fontsize=8.5, fontproperties=fp)

ax = axes[1]
ax.scatter(df['win'], df['total'], s=120, c=colors, alpha=0.8, edgecolors='#333', linewidths=0.5)
for _, r in df.iterrows():
    ax.annotate(r['plan'].replace('回踩 + ','').replace('基线：',''),
                (r['win'], r['total']), fontproperties=fp, fontsize=8,
                xytext=(4, 4), textcoords='offset points')
ax.axhline(0, color='#333', lw=0.8, ls='--')
ax.set_xlabel('逐笔胜率%', fontproperties=fp)
ax.set_ylabel('总收益%', fontproperties=fp)
ax.set_title('胜率 vs 收益：胜率越高反而亏越多', fontproperties=fp, fontsize=12)
ax.grid(alpha=0.25)
for lab in ax.get_xticklabels()+ax.get_yticklabels():
    lab.set_fontproperties(fp)
fig.tight_layout()
fig.savefig(f'{OUT}/plans_compare.png', bbox_inches='tight')
print('[chart] plans_compare.png')

# HTML
rows = ''
for name, total, mdd, win, avg, n, best in plans:
    cls = 'up' if total >= 0 else 'dn'
    hl = ' ★最优' if best else ''
    rows += (f"<tr class='{'best' if best else ''}'><td>{name}{hl}</td>"
             f"<td class='{cls}'>{total:+.1f}%</td><td class='dn'>{mdd:.1f}%</td>"
             f"<td>{win:.1f}%</td><td class='{'up' if avg>=0 else 'dn'}'>{avg:+.2f}%</td><td>{n}</td></tr>")

html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>归因与胜率改进方案</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,"PingFang SC",sans-serif;background:#f5f6f8;color:#1a1a1a;line-height:1.65;padding:16px;max-width:980px;margin:0 auto}}
h1{{font-size:22px;margin-bottom:4px}} h2{{font-size:16px;margin:22px 0 10px;padding-left:9px;border-left:4px solid #2f6fed}}
.sub{{color:#888;font-size:13px;margin-bottom:16px}}
.box{{border-radius:8px;padding:13px 15px;font-size:13.5px;margin:12px 0}}
.key{{background:#fff1f0;border:1px solid #ffccc7;color:#8a1c1c}}
.good{{background:#f6ffed;border:1px solid #b7eb8f;color:#1a5c1a}}
.info{{background:#eaf2ff;border:1px solid #b9d0ff;color:#1a4a9c}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;font-size:12.5px}}
th{{background:#eef1f5;padding:9px;text-align:left;color:#555}} td{{padding:8px 9px;border-top:1px solid #f0f0f0}}
tr.best{{background:#fffbe6;font-weight:700}} .up{{color:#d9342b}} .dn{{color:#1a9c53}}
img{{width:100%;border-radius:8px;background:#fff;margin:8px 0}}
.foot{{color:#999;font-size:12px;margin-top:20px;border-top:1px solid #e0e0e0;padding-top:12px}}
b{{color:#c0392b}}
</style></head><body>
<h1>实盘策略：亏损归因 + 提高胜率的办法</h1>
<div class="sub">基于 2024-09 ~ 2026-12 实盘模式回测 · 708 笔逐笔归因 · 7 套方案实测对比</div>

<div class="box key"><b>先纠正一个直觉：胜率 ≠ 赚钱。</b>数据里胜率越高的方案亏得越多——"持有5日"胜率33.8%却亏31.8%，"开盘追"胜率31.6%亏76.4%；而唯一转正的方案胜率只有26%。原因是：止损把亏损单快速兑现（拉低胜率）但保住本金，追求高胜率等于延迟止损、累积单次大亏。<b>真正该提高的是"每笔期望"，不是胜率。</b></div>

<h2>一、归因：钱亏在哪里（708笔）</h2>
<div class="box info">所有分组的平均收益<b>全为负</b>——这不是某一类信号的问题，是<b>系统性追高</b>。三大亏损源：
① <b>持有1天就止损</b>217笔，占总亏损37%——T+1开盘直接追，第二天就破位；
② <b>趋势分12~18的弱信号</b>胜率仅16%，亏19.8万——趋势不够强就买；
③ 反直觉：<b>共振"三条全中"胜率29.7%，反而低于"两条"32.2%</b>——最完美的形态往往是高位追顶。</div>
<img src="attribution.png" alt="归因图">

<h2>二、方案对比：什么真的有用</h2>
<table><tr><th>方案</th><th>总收益</th><th>最大回撤</th><th>胜率</th><th>每笔期望</th><th>笔数</th></tr>{rows}</table>
<img src="plans_compare.png" alt="方案对比">

<div class="box good"><b>有效的是两个动作（都不是"提高胜率"）：</b><br>
① <b>改善入场价</b>：从"T+1开盘直接追"改为"等回踩买区下沿"——单这一项就把收益从 -76.4% 拉到 -28.3%，回撤从 -81% 砍到 -37%。<br>
② <b>放松移动止损</b>：关掉 ATR 跟踪止损后，配合回踩入场，收益转正 <b>+1.3%</b>、回撤仅 -15.2%。原来的 ATR 移动止损在震荡里反复把票扫在最低点，是最大的亏损放大器。<br>
③ <b>反证</b>：加过滤条件（拒过热 -50.7%、只要强趋势 -33.8%）<b>反而更差</b>——别再往策略上堆条件了。</div>

<h2>三、给你的可落地建议</h2>
<div class="box info">
1. <b>改买入方式</b>：别在信号次日开盘追，挂单等回踩到买区下沿（约 MA10 / −1.2ATR），5日不成交就放弃。<br>
2. <b>重新审视移动止损</b>：ATR跟踪止损在当前市场是负贡献。要么关掉、只用固定系统止损；要么把倍数从2.0放宽到2.5以上。<br>
3. <b>别再提高入场门槛</b>：分数/共振/过热过滤都试过，越滤越差。<br>
4. <b>接受30%左右的胜率</b>：这是右侧动量策略的固有属性，靠"小亏多次+少赚几次大"盈利，前提是把入场价和止损调对。<br>
5. <b>诚实提醒</b>：即使最优方案也只是 +1.3%（2.28年），且仍是当前在册票回测（有幸存者偏差）。这套信号需要的是结构性重构（加入均值回归/择时），不是微调参数。
</div>
<div class="foot">QuantDesk 归因与改进研究 · 仅供策略评估，不构成投资建议 · 历史不代表未来</div>
</body></html>"""
open(f'{OUT}/改进方案报告.html','w').write(html)
print('[report] 改进方案报告.html done')
