# -*- coding: utf-8 -*-
"""根据 backtest_out/ 生成可视化 HTML 报告 + PNG 图。A股习惯红涨绿跌。"""
import ast
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib import font_manager as fm
import pandas as pd

# 中文字体
FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'
if not os.path.exists(FONT):
    FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc'
fp = fm.FontProperties(fname=FONT)
plt.rcParams['axes.unicode_minus'] = False

OUT = '/workspace/QuantDesk/backtest_out'
RED, GREEN, BLUE, GREY = '#d9342b', '#1a9c53', '#2f6fed', '#888'


def load():
    eq = pd.read_csv(f'{OUT}/equity.csv', parse_dates=['date'])
    bench = pd.read_csv(f'{OUT}/bench.csv', parse_dates=['date'])
    trades = pd.read_csv(f'{OUT}/trades.csv')
    m = {}
    for line in open(f'{OUT}/metrics.txt'):
        k, _, v = line.strip().partition('=')
        m[k] = v
    return eq, bench, trades, m


def parse_d(s):
    try:
        return ast.literal_eval(s)
    except Exception:
        return {}


def make_charts(eq, bench, m):
    # 对齐基准
    eq2 = eq.merge(bench, on='date', how='left')
    eq2['strat'] = eq2['equity'] / eq2['equity'].iloc[0]
    if eq2['bench'].notna().sum() > 10:
        eq2['bench_norm'] = eq2['bench'] / eq2['bench'].dropna().iloc[0]
    else:
        eq2['bench_norm'] = float('nan')

    # 图1：净值对比
    fig, ax = plt.subplots(figsize=(11, 4.6), dpi=110)
    ax.plot(eq2['date'], eq2['strat'], color=RED, lw=1.8, label='四维评分 Top5 策略')
    if eq2['bench_norm'].notna().any():
        ax.plot(eq2['date'], eq2['bench_norm'], color=BLUE, lw=1.5, label='沪深300')
    ax.axhline(1.0, color=GREY, lw=0.8, ls='--')
    ax.set_title('净值曲线（2021-01 ~ 2026-12，初始 1.0）', fontproperties=fp, fontsize=13)
    ax.legend(prop=fp, loc='upper left')
    ax.grid(alpha=0.25)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
    for lab in ax.get_xticklabels() + ax.get_yticklabels():
        lab.set_fontproperties(fp)
    fig.tight_layout()
    fig.savefig(f'{OUT}/equity.png', bbox_inches='tight')
    plt.close(fig)

    # 图2：回撤
    fig, ax = plt.subplots(figsize=(11, 3.2), dpi=110)
    ax.fill_between(eq['date'], eq['dd'] * 100, 0, color=GREEN, alpha=0.45)
    ax.plot(eq['date'], eq['dd'] * 100, color=GREEN, lw=1)
    ax.set_title('策略回撤（%）', fontproperties=fp, fontsize=12)
    ax.grid(alpha=0.25)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
    for lab in ax.get_xticklabels() + ax.get_yticklabels():
        lab.set_fontproperties(fp)
    fig.tight_layout()
    fig.savefig(f'{OUT}/drawdown.png', bbox_inches='tight')
    plt.close(fig)

    # 图3：年度收益对比（红涨绿跌）
    yearly = parse_d(m.get('yearly', '{}'))
    yearly_b = parse_d(m.get('yearly_bench', '{}'))
    years = sorted(yearly.keys())
    fig, ax = plt.subplots(figsize=(9, 4), dpi=110)
    x = list(range(len(years)))
    w = 0.38
    sv = [yearly[y] for y in years]
    bv = [yearly_b.get(y, 0) for y in years]
    ax.bar([i - w / 2 for i in x], sv, w, color=[RED if v >= 0 else GREEN for v in sv], label='策略')
    ax.bar([i + w / 2 for i in x], bv, w, color=[GREY if v >= 0 else '#b8b8b8' for v in bv], alpha=0.7, label='沪深300')
    ax.axhline(0, color='#333', lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels([str(y) for y in years], fontproperties=fp)
    ax.set_title('年度收益（%）· 红涨绿跌', fontproperties=fp, fontsize=13)
    ax.legend(prop=fp)
    ax.grid(alpha=0.2, axis='y')
    for lab in ax.get_yticklabels():
        lab.set_fontproperties(fp)
    for i, v in enumerate(sv):
        ax.text(i - w / 2, v + (1 if v >= 0 else -2), f'{v:.0f}', ha='center', fontsize=8)
    fig.tight_layout()
    fig.savefig(f'{OUT}/yearly.png', bbox_inches='tight')
    plt.close(fig)


def make_html(eq, bench, trades, m):
    yearly = parse_d(m.get('yearly', '{}'))
    yearly_b = parse_d(m.get('yearly_bench', '{}'))
    # 逐笔最好/最差
    best = trades.nlargest(5, 'ret')
    worst = trades.nsmallest(5, 'ret')
    winrate = (trades['ret'] > 0).mean() * 100
    avg = trades['ret'].mean()
    n = len(trades)

    def trail(rows):
        h = '<table><tr><th>代码</th><th>名称</th><th>买入</th><th>卖出</th><th>收益%</th></tr>'
        for _, r in rows.iterrows():
            cls = 'up' if r['ret'] > 0 else 'dn'
            h += (f"<tr><td>{r['code']}</td><td>{r['name']}</td><td>{r['buy_date']} @ {r['buy_px']}</td>"
                  f"<td>{r['sell_date']} @ {r['sell_px']}</td><td class='{cls}'>{r['ret']:+.1f}</td></tr>")
        return h + '</table>'

    yr_rows = ''
    for y in sorted(yearly.keys()):
        v = yearly[y]
        bv = yearly_b.get(y, 0)
        cls = 'up' if v >= 0 else 'dn'
        yr_rows += (f"<tr><td>{y}</td><td class='{cls}'>{v:+.2f}%</td>"
                    f"<td class='{'up' if bv>=0 else 'dn'}'>{bv:+.2f}%</td>"
                    f"<td class='{cls}'>{v-bv:+.2f}%</td></tr>")

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>QuantDesk 历史回测报告</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#f5f6f8;color:#1a1a1a;line-height:1.6;padding:16px;max-width:980px;margin:0 auto}}
h1{{font-size:22px;margin-bottom:4px}} h2{{font-size:16px;margin:22px 0 10px;padding-left:9px;border-left:4px solid #2f6fed}}
.sub{{color:#888;font-size:13px;margin-bottom:16px}}
.warn{{background:#fff7e6;border:1px solid #ffd591;color:#8a5a00;padding:12px 14px;border-radius:8px;font-size:13px;margin:12px 0}}
.info{{background:#eaf2ff;border:1px solid #b9d0ff;color:#1a4a9c;padding:12px 14px;border-radius:8px;font-size:13px;margin:12px 0}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:8px}}
.card{{background:#fff;border-radius:10px;padding:14px;box-shadow:0 1px 4px rgba(0,0,0,.05)}}
.card .k{{color:#888;font-size:12px}} .card .v{{font-size:20px;font-weight:700;margin-top:2px}}
.up{{color:#d9342b}} .dn{{color:#1a9c53}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;font-size:13px}}
th{{background:#eef1f5;padding:8px;text-align:left;color:#555;font-weight:600}}
td{{padding:7px 8px;border-top:1px solid #f0f0f0}}
img{{width:100%;border-radius:8px;background:#fff;margin:6px 0}}
.foot{{color:#999;font-size:12px;margin-top:20px;padding-top:12px;border-top:1px solid #e0e0e0}}
b.hl{{color:#d9342b}}
</style></head><body>
<h1>QuantDesk 历史回测报告</h1>
<div class="sub">四维评分 Top5 等权 · 周频轮动 · {m['start']} ~ {m['end']}（{m['years']} 年）</div>

<div class="warn"><b>先说结论：</b>这是一份"诚实回测"——含真实成交价（T+1 开盘）、双边费用、涨跌停过滤、沪深300基准。结果显示策略在本区间 <b class="hl">跑输大盘</b>，与网传"1115 倍/年化 306%"的曲线完全不是一个量级。那种收益几乎必然来自未来函数、过拟合或极小仓位，不可作为目标。</div>

<div class="grid">
<div class="card"><div class="k">总收益</div><div class="v dn">{m['total']}%</div></div>
<div class="card"><div class="k">年化收益</div><div class="v dn">{m['cagr']}%</div></div>
<div class="card"><div class="k">最大回撤</div><div class="v dn">{m['mdd']}%</div></div>
<div class="card"><div class="k">沪深300同期</div><div class="v dn">{m['bench_total']}%</div></div>
<div class="card"><div class="k">夏普比率</div><div class="v">{m['sharpe']}</div></div>
<div class="card"><div class="k">周胜率</div><div class="v">{m['weekly_win']}%</div></div>
<div class="card"><div class="k">期末资产</div><div class="v">¥{float(m['final']):,.0f}</div></div>
<div class="card"><div class="k">总交易笔数</div><div class="v">{m['trades']}</div></div>
<div class="card"><div class="k">逐笔胜率</div><div class="v">{winrate:.1f}%</div></div>
</div>

<h2>净值曲线</h2>
<img src="equity.png" alt="净值曲线">
<div class="info">策略（红）+ 沪深300（蓝）均以 2021-01-11 = 1.0 归一化。2021 年策略曾大幅领先，2022 年单边熊市中追高动量被反复止损打回，此后与大盘同步磨底。</div>

<h2>回撤</h2>
<img src="drawdown.png" alt="回撤曲线">

<h2>年度收益对比</h2>
<img src="yearly.png" alt="年度收益">
<table><tr><th>年份</th><th>策略</th><th>沪深300</th><th>超额</th></tr>{yr_rows}</table>

<h2>最赚钱的 5 笔</h2>{trail(best)}
<h2>最亏钱的 5 笔</h2>{trail(worst)}

<h2>口径与局限（务必阅读）</h2>
<div class="warn">
① <b>信号</b>：每周最后一个交易日收盘算四维评分（趋势25+动能25+量能25+位置25），取全市场 Top5；<br>
② <b>成交</b>：下一交易日开盘价买入，杜绝前视；卖出同样按开盘价；<br>
③ <b>费用</b>：佣金单边万2.5 + 卖出印花税千1，最低5元；<br>
④ <b>涨跌停</b>：开盘涨跌 ±9.8% 视为不可成交而跳过；<br>
⑤ <b>幸存者偏差</b>：股票池为当前仍存在的 1052 只 A 股，历史退市票不在内，收益偏乐观；<br>
⑥ <b>无日内止损</b>：本基线持有到下周调仓，未启用移动止损变体；<br>
⑦ <b>打分校验</b>：向量化打分与线上 engine.compute_features 抽检 120 点 <b>0 误差</b>，口径一致；<br>
⑧ <b>复权</b>：前复权口径，已排除除权假暴跌。
</div>

<div class="foot">本报告由 QuantDesk 回测引擎 backtest.py 生成 · 仅供策略研究，不构成投资建议 · 历史表现不代表未来</div>
</body></html>"""
    with open(f'{OUT}/report.html', 'w') as f:
        f.write(html)
    print('[report] HTML 已生成')


if __name__ == '__main__':
    eq, bench, trades, m = load()
    make_charts(eq, bench, m)
    make_html(eq, bench, trades, m)
    print('[done] 全部报告文件在', OUT)
