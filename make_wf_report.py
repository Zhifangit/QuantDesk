# -*- coding: utf-8 -*-
rows = [
    ('严格样本外(训练只用24-09~25-12) 选中：b3 r40 p0.3 ma60 + tp1/sl3 close确认', '训练 24-09~25-12', 35.1, 81.2, 5.92, 64),
    ('↑ 同一冻结参数 → 2026 外推', '2026 (样本外)', -28.8, 35.0, -9.02, 20),
    ('全样本选参(B) union rsi25 pos0.3 pct-3 t50 + tp1.0/sl2.5 low确认', '全样本', 53.4, 75.0, 2.88, 200),
    ('↑ 同一参数（子区间1）', '2024-09~2025-12', 24.1, 78.1, 2.73, 96),
    ('↑ 同一参数（子区间2）', '2026', 28.4, 71.0, 3.06, 100),
    ('全样本选参(C) 同上入场 + tp0.8/sl2.5 close确认 + gap≤2', '全样本', 51.1, 77.7, 2.70, 206),
    ('↑ 同一参数（子区间1）', '2024-09~2025-12', 27.3, 82.1, 3.12, 95),
    ('↑ 同一参数（子区间2）', '2026', 23.8, 73.1, 2.55, 104),
    ('旧终稿(E) b3 r35 pos0.3 pct-3 t50 + tp1.0/sl2.5 close + gap≤1.5', '全样本', 53.0, 76.8, 2.93, 198),
    ('↑ 同一参数（子区间1）', '2024-09~2025-12', 29.2, 79.6, 3.39, 93),
    ('↑ 同一参数（子区间2）', '2026', 22.2, 73.0, 2.53, 100),
]
tr = ''.join(f"<tr><td>{n}</td><td>{p}</td><td class='{'up' if t>=0 else 'dn'}'>{t:+.1f}%</td>"
             f"<td>{w:.1f}%</td><td class='{'up' if a>=0 else 'dn'}'>{a:+.2f}%</td><td>{k}</td></tr>"
             for n,p,t,w,a,k in rows)
html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>样本外验证结论</title>
<style>
body{{font-family:-apple-system,"PingFang SC",sans-serif;background:#f5f6f8;color:#1a1a1a;line-height:1.65;padding:16px;max-width:980px;margin:0 auto}}
h1{{font-size:21px}} h2{{font-size:16px;margin:20px 0 10px;padding-left:9px;border-left:4px solid #2f6fed}}
.sub{{color:#888;font-size:13px;margin-bottom:14px}}
.box{{border-radius:8px;padding:13px 15px;font-size:13.5px;margin:12px 0}}
.good{{background:#f6ffed;border:1px solid #b7eb8f;color:#1a5c1a}}
.warn{{background:#fff7e6;border:1px solid #ffd591;color:#8a5a00}}
.info{{background:#eaf2ff;border:1px solid #b9d0ff;color:#1a4a9c}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;font-size:12px}}
th{{background:#eef1f5;padding:8px;text-align:left;color:#555}} td{{padding:7px 8px;border-top:1px solid #f0f0f0}}
.up{{color:#d9342b}} .dn{{color:#1a9c53}}
</style></head><body>
<h1>样本外验证：短窗口选参会过拟合，按你的意见改用 24-09 至今全样本</h1>
<div class="sub">严格 walk-forward（训练 24-09~25-12 / 外推 2026） vs 全样本选参（24-09~26-12，n≥100 约束）</div>

<div class="box warn"><b>1）严格样本外（训练集只有 24-09~25-12）暴露了过拟合：</b>
训练集选出的最优（b3 r40 pos0.3 ma60 + tp1/sl3）训练胜率 81.2%、期望 5.92%，但 2026 外推
<b>-28.8%、胜率 35%（20 笔）</b>。训练集只有 64 笔样本，选出了小样本尖点。</div>

<div class="box good"><b>2）你的判断是对的：用 2024-09 至今全样本 + n≥100 约束选参更稳。</b>
同一套网格、加上"样本量≥100"约束后，胜出的是一族相近配置（入场统一是"超跌：rsi≤25 或 35、pos60≤0.30、当日跌≥3%、温度≥50"），
在 2024-09~2025-12 与 2026 两个子区间都站得住：
<table style="margin-top:8px"><tr><th>配置 / 区间</th><th>区间</th><th>总收益</th><th>胜率</th><th>期望</th><th>笔数</th></tr>{tr}</table>
</div>

<div class="box info"><b>推荐（两个都属同一族，任选其一）：</b><br>
· <b>追平衡</b>：入场 union(rsi≤25 / pos60≤0.30 / 当日跌≥3% / 温度≥50) + 出场 tp1.0ATR / sl2.5ATR（盘中触及）+ 收盘确认止盈 → 全样本 +53.4% / 胜率75.0% / 期望2.88% / 200笔；两个子区间 78.1%→71.0% 胜率、+24.1%→+28.4%。<br>
· <b>追胜率</b>：同上入场 + tp0.8ATR / sl2.5ATR 收盘确认 + 开盘跳空≤2%才买 → 全样本 +51.1% / <b>胜率77.7%</b> / 期望2.70% / 206笔；两个子区间 82.1%→73.1%。<br>
· 旧终稿（E）也仍在这一族里：+53.0% / 76.8% / 2.93% / 198笔。</div>

<div class="box warn"><b>但必须说清：</b>全样本选参意味着 <b>2026 不再是样本外</b>，73% 的胜率带有样本内乐观偏差。
两个子区间的一致性（2024-09~2025-12 约 80% 胜率 → 2026 约 71~73%）算是给了些信心——有衰减但没崩。
要得到真正的"外推证据"，下一步应把信号表拉到 2015 年起，做多段 rolling 验证。</div>
<div style="color:#999;font-size:12px;margin-top:18px;border-top:1px solid #e0e0e0;padding-top:12px">QuantDesk · 仅供策略研究，不构成投资建议</div>
</body></html>"""
open('/workspace/QuantDesk实盘模式回测报告/样本外验证结论.html','w').write(html)
print("done")
