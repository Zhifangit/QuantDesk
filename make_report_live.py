# -*- coding: utf-8 -*-
"""实盘模式回测报告：事件驱动（止盈止损就跑 + 档位控仓）。A股红涨绿跌。"""
import ast
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib import font_manager as fm
import pandas as pd

FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'
if not os.path.exists(FONT):
    FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc'
fp = fm.FontProperties(fname=FONT)
plt.rcParams['axes.unicode_minus'] = False

OUT = '/workspace/QuantDesk/live_out'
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


def charts(eq, bench, m):
    e = eq.merge(bench, on='date', how='left')
    e['strat'] = e['equity'] / e['equity'].iloc[0]
    if e['bench'].notna().sum() > 10:
        e['bench_norm'] = e['bench'] / e['bench'].dropna().iloc[0]

    fig, ax = plt.subplots(figsize=(11, 4.6), dpi=110)
    ax.plot(e['date'], e['strat'], color=RED, lw=1.8, label='实盘模式（止盈止损就跑+档位控仓）')
    if e['bench_norm'].notna().any():
        ax.plot(e['date'], e['bench_norm'], color=BLUE, lw=1.5, label='沪深300')
    ax.axhline(1.0, color=GREY, lw=0.8, ls='--')
    ax.set_title(f"净值曲线（{m['start']} ~ {m['end']}，初始 1.0）", fontproperties=fp, fontsize=13)
    ax.legend(prop=fp, loc='upper left', fontsize=9)
    ax.grid(alpha=0.25)
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
    for lab in ax.get_xticklabels() + ax.get_yticklabels():
        lab.set_fontproperties(fp)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(f'{OUT}/equity.png', bbox_inches='tight')
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(11, 3.0), dpi=110)
    dd = e['equity'] / e['equity'].cummax() - 1
    ax.fill_between(e['date'], dd * 100, 0, color=GREEN, alpha=0.45)
    ax.plot(e['date'], dd * 100, color=GREEN, lw=1)
    ax.set_title('策略回撤（%）', fontproperties=fp, fontsize=12)
    ax.grid(alpha=0.25)
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
    for lab in ax.get_xticklabels() + ax.get_yticklabels():
        lab.set_fontproperties(fp)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(f'{OUT}/drawdown.png', bbox_inches='tight')
    plt.close(fig)

    # 止盈 vs 止损 逐笔收益分布
    fig, ax = plt.subplots(figsize=(9, 3.6), dpi=110)
    for reason, color in [('止盈', RED), ('止损', GREEN)]:
        sub = trades[trades['reason'] == reason]['ret']
        ax.hist(sub, bins=30, alpha=0.6, color=color, label=f'{reason} (n={len(sub)})')
    ax.axvline(0, color='#333', lw=0.8)
    ax.set_title('平仓收益分布 · 红=止盈 绿=止损', fontproperties=fp, fontsize=12)
    ax.legend(prop=fp)
    ax.grid(alpha=0.2)
    for lab in ax.get_xticklabels() + ax.get_yticklabels():
        lab.set_fontproperties(fp)
    fig.tight_layout()
    fig.savefig(f'{OUT}/distribution.png', bbox_inches='tight')
    plt.close(fig)


def html(eq, bench, trades, m):
    by_reason = parse_d(m.get('by_reason', '{}'))
    n_tp = int((trades['reason'] == '止盈').sum())
    n_sl = int((trades['reason'] == '止损').sum())
    tp_avg = trades[trades['reason'] == '止盈']['ret'].mean() if n_tp else 0
    sl_avg = trades[trades['reason'] == '止损']['ret'].mean() if n_sl else 0

    def trail(rows):
        h = '<table><tr><th>代码</th><th>名称</th><th>买入→卖出</th><th>持有天</th><th>方式</th><th>收益%</th></tr>'
        for _, r in rows.iterrows():
            cls = 'up' if r['ret'] > 0 else 'dn'
            h += (f"<tr><td>{r['code']}</td><td>{r['name']}</td>"
                  f"<td>{r['buy_date']} @{r['buy_px']} → {r['sell_date']} @{r['sell_px']}</td>"
                  f"<td>{int(r['hold_days'])}</td><td>{r['reason']}</td>"
                  f"<td class='{cls}'>{r['ret']:+.1f}</td></tr>")
        return h + '</table>'

    best = trades.nlargest(6, 'ret')
    worst = trades.nsmallest(6, 'ret')

    cards = [
        ('总收益', f"{m['total']}%", 'up' if float(m['total']) >= 0 else 'dn'),
        ('年化收益', f"{m['cagr']}%", 'up' if float(m['cagr']) >= 0 else 'dn'),
        ('最大回撤', f"{m['mdd']}%", 'dn'),
        ('沪深300同期', f"{m['bench_total']}%", 'up' if float(m['bench_total']) >= 0 else 'dn'),
        ('夏普比率', m['sharpe'], ''),
        ('逐笔胜率', f"{m['win']}%", ''),
        ('止盈均收益', f"{tp_avg:+.1f}%", 'up'),
        ('止损均亏损', f"{sl_avg:+.1f}%", 'dn'),
        ('平均持有', f"{m['avg_hold']}天", ''),
        ('总笔数', m['trades'], ''),
        ('止盈/止损', f"{n_tp}/{n_sl}", ''),
        ('期末资产', f"¥{float(m['final']):,.0f}", ''),
    ]
    card_html = ''.join(f"<div class='card'><div class='k'>{k}</div><div class='v {c}'>{v}</div></div>"
                        for k, v, c in cards)

    h = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>实盘模式回测报告</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#f5f6f8;color:#1a1a1a;line-height:1.6;padding:16px;max-width:980px;margin:0 auto}}
h1{{font-size:22px;margin-bottom:4px}} h2{{font-size:16px;margin:22px 0 10px;padding-left:9px;border-left:4px solid #2f6fed}}
.sub{{color:#888;font-size:13px;margin-bottom:16px}}
.warn{{background:#fff7e6;border:1px solid #ffd591;color:#8a5a00;padding:12px 14px;border-radius:8px;font-size:13px;margin:12px 0}}
.info{{background:#eaf2ff;border:1px solid #b9d0ff;color:#1a4a9c;padding:12px 14px;border-radius:8px;font-size:13px;margin:12px 0}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
.card{{background:#fff;border-radius:10px;padding:14px;box-shadow:0 1px 4px rgba(0,0,0,.05)}}
.card .k{{color:#888;font-size:12px}} .card .v{{font-size:19px;font-weight:700;margin-top:2px}}
.up{{color:#d9342b}} .dn{{color:#1a9c53}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;font-size:12px}}
th{{background:#eef1f5;padding:8px;text-align:left;color:#555}} td{{padding:7px 8px;border-top:1px solid #f0f0f0}}
img{{width:100%;border-radius:8px;background:#fff;margin:6px 0}}
.foot{{color:#999;font-size:12px;margin-top:20px;padding-top:12px;border-top:1px solid #e0e0e0}}
</style></head><body>
<h1>实盘模式回测报告</h1>
<div class="sub">到止盈止损就跑 · 满仓单票20%/轻仓单票10% · 最多5票 · {m['start']} ~ {m['end']}</div>

<div class="info"><b>本次口径</b>：直接复现线上策略——每日收盘出档位，T+1 开盘按档位开仓；持仓每日盯盘，
最低价跌破有效止损（系统止损 or ATR移动止损，只上移）即止损离场，最高价触及 tp1 即止盈落袋；
含温度封顶（&lt;30 禁开仓、&lt;50 满仓降轻仓）、大盘否决、佣金印花税、涨停过滤。</div>

<div class="grid">{card_html}</div>

<h2>净值曲线</h2><img src="equity.png" alt="净值">
<h2>回撤</h2><img src="drawdown.png" alt="回撤">
<h2>平仓收益分布</h2><img src="distribution.png" alt="分布">
<div class="info">止盈 {n_tp} 笔平均 <b class="up">{tp_avg:+.1f}%</b>，止损 {n_sl} 笔平均 <b class="dn">{sl_avg:+.1f}%</b>。
这是"截断亏损、让利润奔跑"是否成立的直接证据。</div>

<h2>最赚钱的 6 笔</h2>{trail(best)}
<h2>最亏钱的 6 笔</h2>{trail(worst)}

<h2>口径与代理项（务必阅读）</h2>
<div class="warn">
① <b>信号</b>：四维评分 + 主榜过滤（20日大阳/涨跌停±9.75%/价格2~200元），档位用 engine.final_level 四道闸；<br>
② <b>LLM 观点的代理</b>：实盘满仓需 LLM 判"乐观+信心≥70"，历史无法还原 → 用机器共振档 band_hi≥85（三共振全中+位置&lt;70%+RSI6&lt;80）代理，这是满仓最严格条件；<br>
③ <b>开仓</b>：信号日收盘定级 → 次交易日开盘价买入，涨停跳过；满仓档单票20%、轻仓档单票10%；<br>
④ <b>止损</b>：max(系统止损 sl, 持仓最高价−2×ATR)，只上移；<b>止盈</b>：price_zones 的 tp1；<br>
⑤ <b>成交</b>：止损取 min(开盘,止损价)、止盈取 max(开盘,tp1)，防跳空；同日双触按先止损保守处理；<br>
⑥ <b>温度</b>：用 emo_daily 历史分位近似（真实温度含 eypai 外部数据，无法历史还原）；<br>
⑦ <b>其他代理</b>：市值/换手/EPS/RS 因子快照无法还原，用价格区间近似；盘中量比归一无历史数据，用收盘口径；<br>
⑧ <b>幸存者偏差</b>：股票池为当前在册 1052 只，退市票不在内，偏乐观；<br>
⑨ <b>费用</b>：佣金单边万1(最低5元) + 卖出印花税千1。
</div>
<div class="foot">QuantDesk 实盘模式回测 · 仅供策略研究，不构成投资建议 · 历史表现不代表未来</div>
</body></html>"""
    open(f'{OUT}/report.html', 'w').write(h)
    print('[report] HTML done')


if __name__ == '__main__':
    eq, bench, trades, m = load()
    charts(eq, bench, m)
    html(eq, bench, trades, m)
    print('[done]', OUT)
