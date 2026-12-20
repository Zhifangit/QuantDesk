# -*- coding: utf-8 -*-
rows = [
    ('上一版终稿（E1+温度50+close确认）', 40.7, 73.5, 2.44, -6.8, 185, 22.1, 72.4, 98),
    ('+ 开盘跳空≤2%才买', 49.1, 75.5, 2.75, -5.7, 196, 22.5, 73.0, 100),
    ('+ 开盘跳空≤1.5%才买 ★胜率最高', 53.0, 76.8, 2.93, -5.1, 198, 22.2, 73.0, 100),
    ('+ 跳空≤2% + 温度45', 45.9, 76.5, 2.74, -6.8, 183, 19.9, 73.9, 92),
    ('+ 跳空≤2% + 票数8（资金用满）', 65.1, 74.1, 2.35, -7.8, 301, 20.4, 69.0, 155),
    ('+ 跳空≤2% + 票数10', 74.4, 73.4, 2.20, -10.8, 369, 19.8, 68.9, 180),
    ('+ 票数10（不跳空过滤）', 72.0, 72.9, 2.11, -13.3, 377, 17.9, 68.2, 179),
]
neg = [
    ('换排序：跌破布林深度', 69.6, 1.67, 14.2),
    ('换排序：pos60最低', 70.1, 1.38, 24.2),
    ('换排序：chg20跌最深', 72.5, 2.33, 39.6),
    ('换排序：当日跌幅最大', 74.6, 3.05, 38.9),
    ('收盘在日内上1/3', 73.7, 1.92, 9.1),
    ('下影线≥20%', 72.5, 2.03, 27.4),
    ('涨3%后止损抬保本', 52.9, 1.21, 25.1),
    ('最长持有20天', 67.9, 2.42, 54.6),
]
tr = ''.join(f"<tr><td>{n}</td><td class='up'>{t:+.1f}%</td><td>{w:.1f}%</td><td class='up'>{a:+.2f}%</td>"
             f"<td class='dn'>{m:.1f}%</td><td>{k}</td><td>{y:+.1f}%</td><td>{yw:.1f}%</td><td>{yn}</td></tr>"
             for n,t,w,a,m,k,y,yw,yn in rows)
tr2 = ''.join(f"<tr><td>{n}</td><td>{w:.1f}%</td><td class='{'up' if a>0 else 'dn'}'>{a:+.2f}%</td>"
              f"<td class='{'up' if t>0 else 'dn'}'>{t:+.1f}%</td></tr>" for n,w,a,t in neg)

html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>还有优化空间吗</title>
<style>
body{{font-family:-apple-system,"PingFang SC",sans-serif;background:#f5f6f8;color:#1a1a1a;line-height:1.65;padding:16px;max-width:980px;margin:0 auto}}
h1{{font-size:21px}} h2{{font-size:16px;margin:20px 0 10px;padding-left:9px;border-left:4px solid #2f6fed}}
.sub{{color:#888;font-size:13px;margin-bottom:14px}}
.box{{border-radius:8px;padding:13px 15px;font-size:13.5px;margin:12px 0}}
.good{{background:#f6ffed;border:1px solid #b7eb8f;color:#1a5c1a}}
.warn{{background:#fff7e6;border:1px solid #ffd591;color:#8a5a00}}
.info{{background:#eaf2ff;border:1px solid #b9d0ff;color:#1a4a9c}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;font-size:12px;margin:6px 0}}
th{{background:#eef1f5;padding:8px;text-align:left;color:#555}} td{{padding:7px 8px;border-top:1px solid #f0f0f0}}
.up{{color:#d9342b}} .dn{{color:#1a9c53}}
</style></head><body>
<h1>已经是终极版了吗？——第四/五轮验证</h1>
<div class="sub">答案：还不是。又找到一点空间（开盘跳空过滤），但已进入边际收益递减区</div>

<div class="box good"><b>新发现（第四/五轮）：加"次日开盘跳空≤1.5%才买"</b>——不要追反弹高开。
胜率 73.5%→<b>76.8%</b>、每笔期望 2.44%→<b>2.93%</b>、总收益 40.7%→<b>53.0%</b>、最大回撤 -6.8%→<b>-5.1%</b>；
2026 单年 +22.2% / 胜率 73.0% / 100 笔。四项指标同时改善，是所有尝试里最干净的一次。</div>

<h2>还能优化的方向（实测结果）</h2>
<table><tr><th>方案</th><th>全区间收益</th><th>全区间胜率</th><th>全区间期望</th><th>回撤</th><th>笔数</th><th>2026收益</th><th>2026胜率</th><th>2026笔数</th></tr>{tr}</table>

<div class="box info"><b>资金利用率</b>：票数 5→8/10 后总收益升到 +65%/+74%（资金从 50% 用满到 100%），但胜率降到 73%、回撤增到 -8%~-11%。
如果追总收益/资金效率，可以把票数放宽；如果追胜率稳，保持 5 票。</div>

<h2>试过但没用的（别再走这些路）</h2>
<table><tr><th>尝试</th><th>全区间胜率</th><th>全区间期望</th><th>全区间收益</th></tr>{tr2}</table>
<div class="box warn">
① 换排序规则（按跌破布林深度/pos60/chg20）<b>不如</b>现在的"RSI6 最低优先"；<br>
② 形态过滤（下影线、收盘位置）帮不上；③ 保本止损/限持有期都会拉低胜率；<br>
④ 温度 45/50/55、跳空 1.5/2/3% 都平缓变化 → 说明不是尖点，但也说明<b>到了边际收益递减区</b>。
</div>

<h2>真正还没做、且比调参更重要的三件事</h2>
<div class="box info">
1. <b>样本外 / 滚动验证（walk-forward）</b>：现在的参数是在 2024-09~2026-12 全样本上搜出来的，2026 也在样本内。必须做"用 2024-09~2025-12 定参数 → 只跑 2026"的严格外推检验；<br>
2. <b>成本压力测试</b>：加滑点/冲击成本（超跌股流动性差，实际成交价可能差 1~2%），看胜率期望还能剩多少；<br>
3. <b>更长历史 / 更多市场环境</b>：现在只覆盖 2024-09 起（含一轮急涨+震荡），未经历 2018/2022 那种单边熊市的超跌陷阱；需要 2015 年起的老数据回测（kline 表有全历史，但信号表需重建）。</div>

<div class="box warn"><b>结论</b>：现在这套是"已知维度里的局部最优"，不是终极版。再加条件的边际收益越来越小、过拟合风险越来越高。
再往上走不靠调参了——要靠样本外验证、成本压力测试、以及把仓位资金效率（票数）调好。</div>
<div style="color:#999;font-size:12px;margin-top:18px;border-top:1px solid #e0e0e0;padding-top:12px">QuantDesk · 仅供策略研究，不构成投资建议</div>
</body></html>"""
open('/workspace/QuantDesk实盘模式回测报告/优化空间评估.html','w').write(html)
print("done")
