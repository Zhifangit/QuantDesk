# -*- coding: utf-8 -*-
"""从结果 CSV 生成 REPORT.md 用的 Markdown 表（_tables_report.md）与完整网格附录（APPENDIX_full_grid.md）。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import engine as E

OUT = E.OUT
d = pd.read_csv(f'{OUT}\\rules_all_results.csv')
c = pd.read_csv(f'{OUT}\\candidate_summary.csv').set_index('rule')
yl = pd.read_csv(f'{OUT}\\candidate_yearly_linear.csv').set_index('rule')
yc = pd.read_csv(f'{OUT}\\candidate_yearly_close.csv').set_index('rule')
b = d[d.rule == 'fixed_h3'].iloc[0]

L = []
def sec(t): L.append('\n### ' + t + '\n')

def fmt(x, nd=2):
    if pd.isna(x): return 'NA'
    return f'{x:.{nd}f}'

# ---------------- 1 fixed hold
sec('表1 固定持有 T+1..T+10：逐笔净收益（357 笔，费 0.127%）')
L.append('| 持有到 | n | 全样本均值% | 中位% | 胜率% | 盈亏比 | PF | Train均值% | Train胜率% | Train PF | OOS均值% | OOS胜率% | OOS PF |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
for h in range(1, 11):
    r = d[d.rule == f'fixed_h{h}'].iloc[0]
    L.append(f'| T+{h} | {int(r.all_n)} | {r.all_mean:.3f} | {r.all_median:.3f} | {r.all_win:.1f} | {r.all_pl:.2f} | {r.all_pf:.2f} | {r.train_mean:.3f} | {r.train_win:.1f} | {r.train_pf:.2f} | {r.oos_mean:.3f} | {r.oos_win:.1f} | {r.oos_pf:.2f} |')

sec('表2 固定持有 T+1..T+10：rk1 组合（50%资金/最多5仓，线性盯市＝原基准口径）')
L.append('| 持有到 | 年化% | MDD% | Sharpe | Calmar | Train年化% | Train MDD% | Train Sharpe | OOS年化% | OOS MDD% | OOS Sharpe |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|')
for h in range(1, 11):
    r = d[d.rule == f'fixed_h{h}'].iloc[0]
    L.append(f'| T+{h} | {r.pf_lin_full_cagr:.2f} | {r.pf_lin_full_mdd:.2f} | {r.pf_lin_full_sharpe:.2f} | {r.pf_lin_full_calmar:.2f} | {r.pf_lin_train_cagr:.2f} | {r.pf_lin_train_mdd:.2f} | {r.pf_lin_train_sharpe:.2f} | {r.pf_lin_oos_cagr:.2f} | {r.pf_lin_oos_mdd:.2f} | {r.pf_lin_oos_sharpe:.2f} |')

sec('表2b 固定持有 T+1..T+10：rk1 组合真实收盘盯市（不插值）')
L.append('| 持有到 | 全样本年化% | MDD% | Sharpe | Calmar | OOS年化% | OOS MDD% | OOS Sharpe |')
L.append('|---|---|---|---|---|---|---|---|')
for h in range(1, 11):
    r = d[d.rule == f'fixed_h{h}'].iloc[0]
    L.append(f'| T+{h} | {r.pf_cls_full_cagr:.2f} | {r.pf_cls_full_mdd:.2f} | {r.pf_cls_full_sharpe:.2f} | {r.pf_cls_full_calmar:.2f} | {r.pf_cls_oos_cagr:.2f} | {r.pf_cls_oos_mdd:.2f} | {r.pf_cls_oos_sharpe:.2f} |')

# ---------------- family best
sec('表3 各规则族训练段最优（按 Train 逐笔均值）')
L.append('| 族 | 规则 | 参数 | Train均值 | Train胜率 | Train PF | OOS均值 | OOS胜率 | OOS PF | 全样本均值 | 全样本胜率 | 全样本PF | 全样本年化%(lin) | 全样本MDD%(lin) | Sharpe(lin) | Sharpe(close) |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
for fam, g in d.groupby('family'):
    r = g.sort_values('train_mean', ascending=False).iloc[0]
    L.append(f"| {fam} | {r.rule} | {r.params} | {r.train_mean:.3f} | {r.train_win:.1f} | {r.train_pf:.2f} | {r.oos_mean:.3f} | {r.oos_win:.1f} | {r.oos_pf:.2f} | {r.all_mean:.3f} | {r.all_win:.1f} | {r.all_pf:.2f} | {r.pf_lin_full_cagr:.2f} | {r.pf_lin_full_mdd:.2f} | {r.pf_lin_full_sharpe:.2f} | {r.pf_cls_full_sharpe:.2f} |")

# ---------------- train top
sec('表4 预注册网格 Train 均值前 15（展示样本内最优的 OOS 表现）')
L.append('| 排名 | 规则 | Train均值 | Train胜率 | Train PF | OOS均值 | OOS胜率 | OOS PF | 全样本均值 | 全样本PF | 全样本年化%(lin) | 全样本MDD%(lin) | Sharpe(lin) | Sharpe(close) |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
top = d.sort_values('train_mean', ascending=False).head(15)
for i, r in enumerate(top.itertuples(), 1):
    L.append(f"| {i} | {r.rule} | {r.train_mean:.3f} | {r.train_win:.1f} | {r.train_pf:.2f} | {r.oos_mean:.3f} | {r.oos_win:.1f} | {r.oos_pf:.2f} | {r.all_mean:.3f} | {r.all_pf:.2f} | {r.pf_lin_full_cagr:.2f} | {r.pf_lin_full_mdd:.2f} | {r.pf_lin_full_sharpe:.2f} | {r.pf_cls_full_sharpe:.2f} |")

sec('表4b 预注册网格中同时通过 Train 与 OOS 门槛的规则（均值、PF、组合年化、MDD、两种盯市 Sharpe 均不劣于/优于基准）')
g_train = ((d.train_mean > b.train_mean) & (d.train_pf > b.train_pf) & (d.pf_lin_train_cagr > b.pf_lin_train_cagr) &
           (d.pf_lin_train_mdd >= b.pf_lin_train_mdd) & (d.pf_lin_train_sharpe >= b.pf_lin_train_sharpe) &
           (d.pf_cls_train_cagr > b.pf_cls_train_cagr) & (d.pf_cls_train_sharpe >= b.pf_cls_train_sharpe))
g_both = g_train & ((d.oos_mean > b.oos_mean) & (d.oos_pf > b.oos_pf) & (d.pf_lin_oos_cagr > b.pf_lin_oos_cagr) &
                    (d.pf_lin_oos_mdd >= b.pf_lin_oos_mdd) & (d.pf_lin_oos_sharpe >= b.pf_lin_oos_sharpe) &
                    (d.pf_cls_oos_cagr > b.pf_cls_oos_cagr) & (d.pf_cls_oos_sharpe >= b.pf_cls_oos_sharpe))
L.append(f'仅看 Train 通过门槛的有 {int(g_train.sum())} / 296 条；再加 OOS 同一门槛后剩 {int(g_both.sum())} 条：')
L.append('')
L.append('| 规则 | 参数 | Train均值 | Train PF | OOS均值 | OOS PF | 全样本均值 | 全样本胜率 | 全样本PF | 全样本年化%(lin) | 全样本MDD%(lin) | Sharpe(lin) | Sharpe(close) |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
for r in d[g_both].itertuples():
    L.append(f'| {r.rule} | {r.params} | {r.train_mean:.3f} | {r.train_pf:.2f} | {r.oos_mean:.3f} | {r.oos_pf:.2f} | {r.all_mean:.3f} | {r.all_win:.1f} | {r.all_pf:.2f} | {r.pf_lin_full_cagr:.2f} | {r.pf_lin_full_mdd:.2f} | {r.pf_lin_full_sharpe:.2f} | {r.pf_cls_full_sharpe:.2f} |')

# ---------------- candidates
order = ['fixed_h3', 'fixed_h1', 'fixed_h5', 'limitride_open_fixed_h3', 'tp10_ride_open', 'tp6_ride_open',
         'tp6_strict_ride', 'limitride_open_fixed_h1', 'strong_d2_ge1_to10', 'strong_d2_ge1_sl8',
         'strong_d2_ge5_to10', 'strong_d2_ge5_ride_open', 'strong_d1_ge7_to10', 'intra_sl5_h10', 'close_sl8_h10_c', 'intra_tp6_h3']
sec('表5 候选规则逐笔净收益（357 笔；Train=2015–2020，OOS=2021–2026；alt OOS=2020–2026）')
L.append('| 规则 | 全样本n | 全样本均值% | 中位% | 胜率% | 盈亏比 | PF | Train均值% | Train胜率% | Train PF | OOS均值% | OOS胜率% | OOS PF | alt Train均值% | alt OOS均值% | 未过滤3881均值% | 未过滤OOS均值% |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
for k in order:
    r = c.loc[k]
    L.append(f"| {k} | {int(r.all_n)} | {r.all_mean:.3f} | {r.all_median:.3f} | {r.all_win:.1f} | {r.all_pl:.2f} | {r.all_pf:.2f} | {r.train_mean:.3f} | {r.train_win:.1f} | {r.train_pf:.2f} | {r.oos_mean:.3f} | {r.oos_win:.1f} | {r.oos_pf:.2f} | {r.atrain_mean:.3f} | {r.aoos_mean:.3f} | {r.unf_all_mean:.3f} | {r.unf_oos_mean:.3f} |")

sec('表6 候选规则 rk1 组合（50%资金/最多5仓）：全样本')
L.append('| 规则 | 年化%(lin) | MDD%(lin) | Sharpe(lin) | Calmar(lin) | 期末×%(lin) | 年化%(close) | MDD%(close) | Sharpe(close) | Calmar(close) | 期末×%(close) |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|')
for k in order:
    r = c.loc[k]
    L.append(f"| {k} | {r.pf_full_lin_cagr:.2f} | {r.pf_full_lin_mdd:.2f} | {r.pf_full_lin_sharpe:.2f} | {r.pf_full_lin_calmar:.2f} | {r.pf_full_lin_final:.1f} | {r.pf_full_cls_cagr:.2f} | {r.pf_full_cls_mdd:.2f} | {r.pf_full_cls_sharpe:.2f} | {r.pf_full_cls_calmar:.2f} | {r.pf_full_cls_final:.1f} |")

sec('表6b 候选规则 rk1 组合：Train / OOS / alt 切分（年化%、MDD%、Sharpe）')
L.append('| 规则 | Train lin 年化/MDD/Sharpe | OOS lin 年化/MDD/Sharpe | Train close 年化/Sharpe | OOS close 年化/MDD/Sharpe | alt Train lin 年化 | alt OOS lin 年化/MDD/Sharpe | alt OOS close 年化/Sharpe |')
L.append('|---|---|---|---|---|---|---|---|')
for k in order:
    r = c.loc[k]
    L.append(f"| {k} | {r.pf_train_lin_cagr:.2f}/{r.pf_train_lin_mdd:.2f}/{r.pf_train_lin_sharpe:.2f} | {r.pf_oos_lin_cagr:.2f}/{r.pf_oos_lin_mdd:.2f}/{r.pf_oos_lin_sharpe:.2f} | {r.pf_train_cls_cagr:.2f}/{r.pf_train_cls_sharpe:.2f} | {r.pf_oos_cls_cagr:.2f}/{r.pf_oos_cls_mdd:.2f}/{r.pf_oos_cls_sharpe:.2f} | {r.pfa_train_lin_cagr:.2f} | {r.pfa_oos_lin_cagr:.2f}/{r.pfa_oos_lin_mdd:.2f}/{r.pfa_oos_lin_sharpe:.2f} | {r.pfa_oos_cls_cagr:.2f}/{r.pfa_oos_cls_sharpe:.2f} |")

sec('表7 逐年收益（rk1 组合；上=线性盯市，下=真实收盘盯市）')
ykeys = ['fixed_h3', 'fixed_h1', 'limitride_open_fixed_h3', 'tp10_ride_open', 'tp6_ride_open', 'strong_d2_ge1_sl8', 'strong_d2_ge1_to10', 'limitride_open_fixed_h1']
years = [str(y) for y in range(2015, 2027)]
L.append('| 规则 | ' + ' | '.join(years) + ' |')
L.append('|' + '---|' * (len(years) + 1))
L.append('| **线性盯市** |' + ' |' * len(years))
for k in ykeys:
    L.append('| ' + k + ' | ' + ' | '.join(f'{yl.loc[k, y]:.1f}' for y in years) + ' |')
L.append('| **收盘盯市** |' + ' |' * len(years))
for k in ykeys:
    L.append('| ' + k + ' | ' + ' | '.join(f'{yc.loc[k, y]:.1f}' for y in years) + ' |')

sec('表8 稳健性：费用/滑点、极端值、未过滤全集、alt 切分')
L.append('| 规则 | 全样本CAGR lin (0.127/0.2/0.3/滑点+0.1)% | Sharpe lin (0.2/0.3) | 全样本CAGR close (0.127/0.2/0.3/滑点+0.1)% | rk1 top5净收益占比% | rk1剔除top5均值% | rk1 winsor均值% | 未过滤3881 均值/胜率/PF | alt Train CAGR lin% | alt OOS CAGR lin% |')
L.append('|---|---|---|---|---|---|---|---|---|---|---|')
rf = ['fixed_h3', 'limitride_open_fixed_h3', 'tp10_ride_open', 'tp6_ride_open', 'strong_d2_ge1_sl8', 'strong_d2_ge1_to10', 'limitride_open_fixed_h1']
for k in rf:
    r = c.loc[k]
    L.append(f"| {k} | {r.pf_full_lin_cagr:.2f}/{r.pf_cost020_lin_cagr:.2f}/{r.pf_cost030_lin_cagr:.2f}/{r.pf_slip010_lin_cagr:.2f} | {r.pf_cost020_lin_sharpe:.2f}/{r.pf_cost030_lin_sharpe:.2f} | {r.pf_full_cls_cagr:.2f}/{r.pf_cost020_cls_cagr:.2f}/{r.pf_cost030_cls_cagr:.2f}/{r.pf_slip010_cls_cagr:.2f} | {r.rk1_top5_share:.1f} | {r.rk1_mean_ex_top5:.3f} | {r.rk1_winsor_mean_1_99:.3f} | {r.unf_all_mean:.3f}/{r.unf_all_win:.1f}/{r.unf_all_pf:.2f} | {r.pfa_train_lin_cagr:.2f} | {r.pfa_oos_lin_cagr:.2f} |")

# ---------------- rides
U = E.U('filtered')
eh, er, ek = E.ride_overlay(U, *E.sim_fixed(U, 3), mode='open')
rd = E.attach_meta(U, eh, er, ek)
rd['code'] = U.trades.code.values
rd['r3'] = U.r[:, 3]
rd['delta_vs_T3'] = rd.net - (rd.r3 - E.FEE)
rx = rd[rd.kind == 'ride_open'].copy()
rx[['sig_date', 'code', 'exit_h', 'r3', 'gross', 'net', 'delta_vs_T3']].round(2).to_csv(f'{OUT}\\ride_trades.csv', index=False, encoding='utf-8-sig')
sec('表9 T+3+涨停ride（limitride_open_fixed_h3）实际被影响的 8 笔交易')
L.append('| 信号日 | 代码 | 实际退出h | T+3收盘毛收益% | ride后毛收益% | ride后净收益% | 相对T+3增量pp |')
L.append('|---|---|---|---|---|---|---|')
for r in rx.itertuples():
    L.append(f'| {r.sig_date} | {r.code} | T+{int(r.exit_h)} | {r.r3:.2f} | {r.gross:.2f} | {r.net:.2f} | {r.delta_vs_T3:+.2f} |')
L.append('')
L.append(f'合计 {len(rx)} 笔；7 笔正增量、1 笔负增量；增量合计 {rx.delta_vs_T3.sum():.2f}pp，占全样本逐笔总净收益的 {rx.net.sum() / rd.net.sum() * 100:.1f}%。')

with open(f'{OUT}\\_tables_report.md', 'w', encoding='utf-8') as f:
    f.write('\n'.join(L))

# ---------------- appendix full grid
A = ['# 附录：预注册 296 条规则完整结果表', '',
     '数据：357 笔过滤后竞价成交（rk1=305）。净收益已扣双边费 0.127%。组合为 rk1、50%资金/最多5仓。',
     'lin=线性插值盯市（与 v3_long_eval.py 基准可比）；cls=真实收盘盯市。完整 137 列数值见 `rules_all_results.csv`。', '',
     '| # | 规则 | 族 | 参数 | 全样本均值 | 全样本胜率 | 全样本PF | Train均值 | Train胜率 | TrainPF | OOS均值 | OOS胜率 | OOSPF | lin Train年化 | lin Train MDD | lin Train Sharpe | lin OOS年化 | lin OOS MDD | lin OOS Sharpe | lin 全样本年化 | lin 全样本MDD | lin 全样本Sharpe | lin 全样本Calmar | cls 全样本年化 | cls 全样本MDD | cls 全样本Sharpe | 未过滤均值 | 未过滤OOS均值 |',
     '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
for i, r in enumerate(d.sort_values(['family', 'rule']).itertuples(), 1):
    A.append(f'| {i} | {r.rule} | {r.family} | {r.params} | {r.all_mean:.3f} | {r.all_win:.1f} | {r.all_pf:.2f} | {r.train_mean:.3f} | {r.train_win:.1f} | {r.train_pf:.2f} | {r.oos_mean:.3f} | {r.oos_win:.1f} | {r.oos_pf:.2f} | {r.pf_lin_train_cagr:.2f} | {r.pf_lin_train_mdd:.2f} | {r.pf_lin_train_sharpe:.2f} | {r.pf_lin_oos_cagr:.2f} | {r.pf_lin_oos_mdd:.2f} | {r.pf_lin_oos_sharpe:.2f} | {r.pf_lin_full_cagr:.2f} | {r.pf_lin_full_mdd:.2f} | {r.pf_lin_full_sharpe:.2f} | {r.pf_lin_full_calmar:.2f} | {r.pf_cls_full_cagr:.2f} | {r.pf_cls_full_mdd:.2f} | {r.pf_cls_full_sharpe:.2f} | {r.unf_all_mean:.3f} | {r.unf_oos_mean:.3f} |')
with open(f'{OUT}\\APPENDIX_full_grid.md', 'w', encoding='utf-8') as f:
    f.write('\n'.join(A) + '\n')
print('wrote _tables_report.md lines', len(L), 'appendix rows', len(d))
