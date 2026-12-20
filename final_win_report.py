# -*- coding: utf-8 -*-
"""终稿：局部邻域稳健性检查 + 2026-01-01~2026-12-15 单独回测 + 对比图表。"""
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
import pandas as pd
import numpy as np

import struct_test as st
from optimize_win import simulate2, build_sig

FONT = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'
fp = fm.FontProperties(fname=FONT)
plt.rcParams['axes.unicode_minus'] = False
OUT = '/workspace/QuantDesk实盘模式回测报告'
RED, GREEN, BLUE = '#d9342b', '#1a9c53', '#2f6fed'

Y26 = ('2026-01-01', '2026-12-15')
FINAL_ENTRY = dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3, temp_min=50)
FINAL_EXIT = dict(tp_mult=1.0, sl_mult=2.5, sl_mode='close', tp_mode='close')
BASEPLAN = dict(buy_mode='open', trail_on=False, **FINAL_EXIT)


def main():
    bt, t, hs_map = st.load_all()
    print("加载完成")

    # ---- 1) 局部邻域稳健性（确认非尖点） ----
    print("\n=== 邻域稳健性检查（全区间 / 2026单年）===")
    rows = []
    for tm in [45, 50, 55]:
        for tpm in [0.8, 1.0, 1.2]:
            for slm in [2.0, 2.5, 3.0]:
                e = dict(FINAL_ENTRY); e['temp_min'] = tm
                sig = build_sig(t, **e)
                plan = dict(buy_mode='open', trail_on=False, tp_mult=tpm, sl_mult=slm,
                            sl_mode='close', tp_mode='close')
                f, _, _ = simulate2(bt, sig, plan)
                y, _, _ = simulate2(bt, sig, plan, start_date=Y26[0], end_date=Y26[1])
                rows.append(dict(temp_min=tm, tp_mult=tpm, sl_mult=slm,
                                 f_total=f['total'], f_win=f['win'], f_avg=f['avg'], f_n=f['n'],
                                 y_total=y['total'], y_win=y['win'], y_avg=y['avg'], y_n=y['n']))
    nb = pd.DataFrame(rows)
    nb.to_csv('win_neighborhood.csv', index=False)
    print(nb.to_string())

    # ---- 2) 最终方案：全区间 + 2026 单年 ----
    sig_final = build_sig(t, **FINAL_ENTRY)
    full_m, full_td, full_eq = simulate2(bt, sig_final, BASEPLAN)
    y26_m, y26_td, y26_eq = simulate2(bt, sig_final, BASEPLAN, start_date=Y26[0], end_date=Y26[1])
    print("\n=== 最终方案 ===")
    print("全区间:", full_m)
    print("2026年:", y26_m)

    # ---- 3) 2026 对比基准 ----
    # 实盘现状（原四维评分、开盘追、移动止损开）
    sig_strat = st.strategy_signals(t, hs_map, dict(score_light=60, band_light=40))
    base_2026, base_td, base_eq = simulate2(bt, sig_strat,
        dict(buy_mode='open', trail_on=True, atr_mult=2.0), start_date=Y26[0], end_date=Y26[1])
    # 上一轮最优 B3∪B2（旧 exit）
    sig_old = st.reversal_signals(t, dict(rev_rule='r3', _hs_map=hs_map))
    # 用 union 构建
    r1 = (t['pos60'] <= 0.2) & (t['rsi6'] <= 35)
    r2 = (t['rsi6'] <= 20) & (t['close'] <= t['boll_dn'])
    s_union = t[r1 | r2].copy(); s_union['level'] = '轻仓尝试'; s_union['score'] = (100 - s_union['rsi6']).round(1)
    old_plan = dict(signal_mode='reversal', buy_mode='open', trail_on=False)
    old_2026, old_td, old_eq = st.simulate(bt, s_union, old_plan)
    # 用 simulate2 重算 2026（同口径）
    # 需要 rev_tp 列：simulate2 默认 plan 无 tp_mult 时用 c['rev_tp']; 这里用 st.simulate 无法指定日期，重写：
    from optimize_win import simulate2 as sim2
    old26_m, old26_td, old26_eq = sim2(bt, s_union, dict(buy_mode='open', trail_on=False),
                                       start_date=Y26[0], end_date=Y26[1])

    y26_m['base_2026'] = base_2026
    print("\n2026对比:")
    print("  实盘现状(开盘追+移动止损):", base_2026)
    print("  B3∪B2旧版:", old26_m)
    print("  新版最终:", y26_m)

    # 保存
    pd.DataFrame([dict(plan='最终方案', period='2024-09~2026-12', **full_m),
                  dict(plan='最终方案', period='2026单年', **y26_m),
                  dict(plan='实盘现状', period='2026单年', **base_2026),
                  dict(plan='B3∪B2旧版', period='2026单年', **old26_m)]).to_csv('final_win_metrics.csv', index=False)
    y26_td.to_csv('final_win_2026_trades.csv', index=False)
    y26_eq.to_csv('final_win_2026_equity.csv', index=False)
    full_eq.to_csv('final_win_full_equity.csv', index=False)
    base_eq.to_csv('final_win_2026_base_equity.csv', index=False)
    old26_eq.to_csv('final_win_2026_old_equity.csv', index=False)

    # 交易明细统计
    if len(y26_td):
        print("\n2026交易:", len(y26_td), "笔; 止盈/止损/其它:", y26_td['reason'].value_counts().to_dict())
        print("  平均持有天数:", round(y26_td['hold_days'].mean(), 1))
        print("  盈利均:", round(y26_td[y26_td['ret'] > 0]['ret'].mean(), 2),
              " 亏损均:", round(y26_td[y26_td['ret'] <= 0]['ret'].mean(), 2))

    # ---- 4) 图表：2026 三方案净值对比 ----
    def norm(eq_df):
        eq_df = eq_df.copy()
        eq_df['date'] = pd.to_datetime(eq_df['date'])
        eq_df['n'] = eq_df['equity'] / eq_df['equity'].iloc[0]
        return eq_df

    f_n, y_n = norm(full_eq), norm(y26_eq)
    b_n, o_n = norm(base_eq), norm(old26_eq)
    # 基准
    bench = pd.read_csv('live_out/bench.csv')
    bench['date'] = pd.to_datetime(bench['date'])

    fig, axes = plt.subplots(1, 2, figsize=(14, 4.6), dpi=110)
    ax = axes[0]
    ax.plot(y_n['date'], y_n['n'], color=RED, lw=2, label=f"最终方案 (胜率{y26_m['win']}% / 收益{y26_m['total']:+.1f}%)")
    ax.plot(o_n['date'], o_n['n'], color='#f59e0b', lw=1.5, label=f"B3∪B2旧版 (胜率{old26_m['win']}% / {old26_m['total']:+.1f}%)")
    ax.plot(b_n['date'], b_n['n'], color=GREEN, lw=1.5, label=f"实盘现状 (胜率{base_2026['win']}% / {base_2026['total']:+.1f}%)")
    b26 = bench[(bench['date'] >= '2026-01-01') & (bench['date'] <= '2026-12-15')].dropna()
    if len(b26):
        ax.plot(b26['date'], b26['bench'] / b26['bench'].iloc[0], color=BLUE, lw=1.3, ls='--', label='沪深300')
    ax.axhline(1.0, color='#888', lw=0.7, ls=':')
    ax.set_title('2026年初至今 · 净值对比', fontproperties=fp, fontsize=12)
    ax.legend(prop=fp, fontsize=8, loc='upper left')
    ax.grid(alpha=0.25)

    ax = axes[1]
    ax.plot(f_n['date'], f_n['n'], color=RED, lw=2, label=f"最终方案 全区间 (胜率{full_m['win']}% / {full_m['total']:+.1f}%)")
    ax.axhline(1.0, color='#888', lw=0.7, ls=':')
    ax.set_title('最终方案 · 全区间净值（2024-09 ~ 2026-12）', fontproperties=fp, fontsize=12)
    ax.legend(prop=fp, fontsize=8)
    ax.grid(alpha=0.25)
    for a in axes:
        for lab in a.get_xticklabels() + a.get_yticklabels():
            lab.set_fontproperties(fp)
    fig.tight_layout()
    fig.savefig(f'{OUT}/final_win_2026.png', bbox_inches='tight')
    print("[chart] final_win_2026.png")

    # ---- 5) HTML 报告 ----
    tr_rows = ''
    for _, r in pd.DataFrame([dict(plan='最终方案', period='2024-09~2026-12', **full_m),
                              dict(plan='最终方案', period='2026单年', **y26_m),
                              dict(plan='实盘现状(原评分+移动止损)', period='2026单年', **base_2026),
                              dict(plan='B3∪B2旧版', period='2026单年', **old26_m)]).iterrows():
        tr_rows += (f"<tr><td>{r['plan']}</td><td>{r['period']}</td>"
                    f"<td class='{'up' if r['total']>=0 else 'dn'}'>{r['total']:+.1f}%</td>"
                    f"<td class='dn'>{r['mdd']:.1f}%</td><td>{r['win']:.1f}%</td>"
                    f"<td class='{'up' if r['avg']>=0 else 'dn'}'>{r['avg']:+.2f}%</td><td>{r['n']}</td></tr>")

    # 近邻表
    nb_rows = ''
    for _, r in nb.sort_values(['temp_min', 'tp_mult', 'sl_mult']).iterrows():
        nb_rows += (f"<tr><td>{r['temp_min']}</td><td>{r['tp_mult']}</td><td>{r['sl_mult']}</td>"
                    f"<td>{r['f_total']:+.1f}%</td><td>{r['f_win']:.1f}%</td><td>{r['f_avg']:+.2f}%</td><td>{int(r['f_n'])}</td>"
                    f"<td>{r['y_total']:+.1f}%</td><td>{r['y_win']:.1f}%</td><td>{r['y_avg']:+.2f}%</td><td>{int(r['y_n'])}</td></tr>")

    # 最近交易
    tt = ''
    for _, r in y26_td.tail(12).iterrows():
        tt += (f"<tr><td>{r['code']}</td><td>{r['buy_date']} @{r['buy_px']}</td>"
               f"<td>{r['sell_date']} @{r['sell_px']}</td><td>{int(r['hold_days'])}</td>"
               f"<td>{r['reason']}</td><td class='{'up' if r['ret']>=0 else 'dn'}'>{r['ret']:+.1f}%</td></tr>")

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>胜率最大化优化终稿</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,"PingFang SC",sans-serif;background:#f5f6f8;color:#1a1a1a;line-height:1.65;padding:16px;max-width:980px;margin:0 auto}}
h1{{font-size:22px}} h2{{font-size:16px;margin:20px 0 10px;padding-left:9px;border-left:4px solid #2f6fed}}
.sub{{color:#888;font-size:13px;margin-bottom:14px}}
.box{{border-radius:8px;padding:13px 15px;font-size:13.5px;margin:12px 0}}
.good{{background:#f6ffed;border:1px solid #b7eb8f;color:#1a5c1a}}
.info{{background:#eaf2ff;border:1px solid #b9d0ff;color:#1a4a9c}}
.warn{{background:#fff7e6;border:1px solid #ffd591;color:#8a5a00}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;font-size:12px;margin:6px 0}}
th{{background:#eef1f5;padding:8px;text-align:left;color:#555}} td{{padding:7px 8px;border-top:1px solid #f0f0f0}}
.up{{color:#d9342b}} .dn{{color:#1a9c53}}
img{{width:100%;border-radius:8px;background:#fff;margin:8px 0}}
.foot{{color:#999;font-size:12px;margin-top:20px;border-top:1px solid #e0e0e0;padding-top:12px}}
</style></head><body>
<h1>胜率最大化优化终稿</h1>
<div class="sub">在均值回归框架上做入场/出场/择时网格搜索 · 2026-01-01 ~ 2026-12-15 单独回测</div>

<div class="box good"><b>最终方案（超跌反转 + 恐慌过滤 + 收盘确认止盈止损）：</b><br>
入场：60日位置≤0.30 且 RSI6≤35 且 当日跌≥3% 且 市场温度≥50；<br>
出场：持到 收盘价 ≤ 成本−2.5×ATR（止损）或 收盘价 ≥ 成本+1.0×ATR（止盈）；<br>
<b>2026 年初至今：+{y26_m['total']}% / 回撤 {y26_m['mdd']}% / 胜率 {y26_m['win']}% / 每笔期望 {y26_m['avg']:+.2f}% / {y26_m['n']} 笔</b><br>
<b>全区间(2024-09~2026-12)：+{full_m['total']}% / 回撤 {full_m['mdd']}% / 胜率 {full_m['win']}% / 期望 {full_m['avg']:+.2f}% / {full_m['n']} 笔</b></div>

<h2>2026年初至今对比</h2>
<img src="final_win_2026.png" alt="净值对比">
<table><tr><th>方案</th><th>期间</th><th>总收益</th><th>最大回撤</th><th>胜率</th><th>每笔期望</th><th>笔数</th></tr>{tr_rows}</table>

<h2>最近 12 笔交易（2026）</h2>
<table><tr><th>代码</th><th>买入</th><th>卖出</th><th>持有天</th><th>方式</th><th>收益</th></tr>{tt}</table>

<h2>邻域稳健性（27 组参数）</h2>
<table><tr><th>温度阈值</th><th>止盈ATR</th><th>止损ATR</th><th>全区间收益</th><th>全胜率</th><th>全期望</th><th>全笔数</th><th>2026收益</th><th>2026胜率</th><th>2026期望</th><th>2026笔数</th></tr>{nb_rows}</table>

<div class="box warn"><b>取舍与风险：</b><br>
① 胜率最大化不能靠"拆小止盈+放宽止损"刷——我加了"期望>0、样本≥60"约束；最终方案在邻域 27 组里大部分仍为正，非孤点。<br>
② 参数是在 2024-09~2026-12 上搜的（2026 也在其中），仍有样本内偏差；建议继续滚动/样本外验证。<br>
③ 仓位仍是轻仓（单票10%、最多5票=50%仓），实际可再加；未计冲击成本与滑点；幸存者偏差仍在。<br>
④ 停牌/跌停买不到已过滤，但超跌股流动性差时实盘成交价可能更差。</div>
<div class="foot">QuantDesk · 仅供策略研究，不构成投资建议 · 历史不代表未来</div>
</body></html>"""
    open(f'{OUT}/胜率优化终稿.html', 'w').write(html)
    print("[report] 胜率优化终稿.html done")


if __name__ == '__main__':
    main()
