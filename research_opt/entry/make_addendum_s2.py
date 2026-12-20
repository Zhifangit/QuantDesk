# -*- coding: utf-8 -*-
"""由 addendum_s2_results.csv 生成 ADDENDUM_S2.md（UTF-8 无 BOM，LF）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
res = pd.read_csv(os.path.join(HERE, 'addendum_s2_results.csv'))
P = []
A = P.append


def T(rows, cols=None):
    d = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    if cols is not None:
        d = d[cols]
    out = ['| ' + ' | '.join(str(c) for c in d.columns) + ' |',
           '|' + '|'.join(['---'] * len(d.columns)) + '|']
    for r in d.itertuples(index=False, name=None):
        out.append('| ' + ' | '.join('' if v is None else str(v) for v in r) + ' |')
    return '\n'.join(out)


def add(v):
    return '—' if pd.isna(v) else ('%+.2f' % float(v))


def add1(v):
    return '—' if pd.isna(v) else ('%+.1f' % float(v))


A('# ADDENDUM_S2：S2 / S4 池上的竞价规则与混合执行（给 lead 的追加评估）')
A('')
A('- 生成：2026-12-20 · 脚本 `addendum_s2.py` + `make_addendum_s2.py` · 只写 `research_opt/entry/`。')
A('- 数据/口径与主报告 `REPORT.md` 完全一致：`candidates.csv.gz`（190,301 行），FEE=0.127 百分点/笔，'
  'r_h 以买入日开盘为基准；**组合=50/50、5 槽、T+3 收盘卖、线性 mark-to-market（即主报告/`eval_lib` 的“线性口径”）**，每个窗口独立从 1.0 起算。')
A('- 规则级评估：`universe & rule` → 每个 `buy_date` 按 `pick_rank` 取第一只（与主报告 U1 同法）。')
A('')
A('## 0. 池定义（与 lead 给定一致，已核对笔数）')
A('')
A('| 池 | Universe（竞价前的全部候选） | universe 行数 | 规则 a 每日第一只 |')
A('|---|---|---|---|')
A('| **S2** | `in_top10 & 三道过滤(vol_ratio≥2 & pos_in_60d≤0.9 & amt_pct≥50) & ret60≤20% & 2≤vol_ratio≤3` | 1,566 | **184 笔** |')
A('| **S4** | `in_top10 & 三道过滤 & ret60≤20% & atr_pct≤5% & vol_ratio≤4` | 1,893 | **216 笔** |')
A('')
A('规则（a–e，均买 T+1 开盘、T+3 收盘卖）：')
A('- **a**：`in_buy_zone & gap>0 & zone_pos>=0.5`（现规则，等价于 auction_verdict∈{出手,谨慎出手}）')
A('- **b**：`in_buy_zone & gap>0 & zone_pos>=0.8`（lead 考虑的“zone_pos 0.5→0.8、仍要求 gap>0”）')
A('- **c**：**R1** = `in_buy_zone & zone_pos>=0.8`（任意 gap 正负，**不再要求 gap>0**）')
A('- **d**：R1 & `rr_now<2`')
A('- **e**：R1 & `rr_now<2` & `ret20<20%`')
A('- **hybrid（执行）**：对 a–e 的同一批信号，9:25 开盘确定后挂 `open×0.99` 当日有效限价；若 T+1 日低触及则按限价成交，'
  '否则按 T+1 收盘价买；卖出仍为 `buy_date+3` 收盘。表里记为 `a+h … e+h`。')
A('')
A('## 1. 速览：full 期（2015–2026）对比 + 相对本池现规则 a 的增量')
A('')
rows = []
for pool in ('S2', 'S4'):
    for exe, exn in (('open', ''), ('hybrid1', '+h')):
        for r in ('a', 'b', 'c', 'd', 'e'):
            x = res[(res.pool == pool) & (res.rule == r) & (res.execution == exe) & (res.period == 'full')]
            if len(x) == 0:
                continue
            x = x.iloc[0]
            rows.append({'池': pool, '方案': r + exn, 'n': int(x['n']), '胜率%': x['win'], '均值%': x['mean'],
                         'PF': x['pf'], 't': x['t'], 'CAGR%': x['cagr'], 'MDD%': x['mdd'], 'Sharpe': x['sharpe'],
                         'Calmar': x['calmar'],
                         'Δ均值': add(x['d_mean']) if exe == 'open' or True else '', 'ΔCAGR': add(x['d_cagr']),
                         'ΔSharpe': add(x['d_sharpe']), 'ΔCalmar': add(x['d_calmar'])})
A(T(pd.DataFrame(rows)))
A('')
A('注：`+h` 行是混合执行；其 Δ 是相对**同池现规则 a（开盘买）**的增量（与 `addendum_s2_results.csv` 的 `d_*` 同）。'
  '`+h` 行的胜率/均值/中位等是混合执行后成交价的收益，PF/t 同口径。')
A('')
# period-level quick deltas for OOS & train & 2015-19 & 2024-26
A('### 1.1 分区间增量（相对本池现规则 a 的同区间）')
A('')
rows = []
for pool in ('S2', 'S4'):
    for r in ('a', 'b', 'c', 'd', 'e'):
        for exe, exn in (('open', ''), ('hybrid1', '+h')):
            for per in ('train_2015_2021', 'oos_2022_2026', '2015_2019', '2024_2026'):
                x = res[(res.pool == pool) & (res.rule == r) & (res.execution == exe) & (res.period == per)].iloc[0]
                rows.append({'池': pool, '方案': r + exn, '区间': per.replace('train_2015_2021', 'train 15-21')
                             .replace('oos_2022_2026', 'OOS 22-26').replace('2015_2019', '2015-19').replace('2024_2026', '2024-26'),
                             'n': int(x['n']), '均值%': x['mean'], 'CAGR%': x['cagr'], 'MDD%': x['mdd'],
                             'Sharpe': x['sharpe'], 'Calmar': x['calmar'],
                             'Δ均值': add(x['d_mean']), 'ΔCAGR': add(x['d_cagr']), 'ΔSharpe': add(x['d_sharpe'])})
A(T(pd.DataFrame(rows)))
A('')
A('## 2. S2 池：开盘执行 a–e（5 个区间）')
A('')
def period_table(pool, exe):
    d = res[(res.pool == pool) & (res.execution == exe)].copy()
    order = {'full': 0, 'train_2015_2021': 1, 'oos_2022_2026': 2, '2015_2019': 3, '2024_2026': 4}
    d['_o'] = d['period'].map(order)
    d = d.sort_values(['rule', '_o'])
    rows = []
    for _, x in d.iterrows():
        row = {'规则': x['rule'], '区间': x['period'], 'n': int(x['n']), '胜率%': x['win'], '均值%': x['mean'],
               '中位%': x['median'], 'PF': x['pf'], 't': x['t'], 'CAGR%': x['cagr'], 'MDD%': x['mdd'],
               'Sharpe': x['sharpe'], 'Calmar': x['calmar']}
        if exe == 'hybrid1':
            row['成交率%'] = x['fill_pct']
        row.update({'Δ均值': add(x['d_mean']), 'Δ胜率': add(x['d_win']), 'ΔPF': add(x['d_pf']),
                    'ΔCAGR': add(x['d_cagr']), 'ΔSharpe': add(x['d_sharpe']), 'ΔCalmar': add(x['d_calmar']),
                    'ΔMDD': add(x['d_mdd'])})
        rows.append(row)
    return pd.DataFrame(rows)

for pool in ('S2', 'S4'):
    A('### 2.%d %s：开盘执行（a–e）' % (1 if pool == 'S2' else 2, pool))
    A('')
    A(T(period_table(pool, 'open')))
    A('')

A('## 3. S2 / S4：混合执行（a+h … e+h，按同规则 a 的信号做 open×0.99 限价、未成交收盘买）')
A('')
for pool in ('S2', 'S4'):
    A('### 3.%d %s：混合执行（相对本池现规则 a 开盘买 的增量）' % (1 if pool == 'S2' else 2, pool))
    A('')
    A(T(period_table(pool, 'hybrid1')))
    A('')

A('## 4. 解读与对 lead 决策的直接建议')
A('')
A('### 4.1 关键数字（full / train / OOS / 2015–19 / 2024–26）')
A('')
A('**S2（规 a 基准：184 笔，均值 1.805%，PF 2.37，CAGR 13.63%，MDD −9.17%，Sharpe 2.01，Calmar 1.49）**')
A('')
A('- **b（zp 0.5→0.8，保留 gap>0）**：175 笔；full 均值 1.85（+0.04）、CAGR 13.79（+0.16）、Sharpe 2.04（+0.03）、MDD −9.17（不变）、Calmar 1.50；'
  'OOS 均值 2.32（+0.13）/CAGR 21.35（+1.92）/Sharpe 2.54（+0.19）；2024–26 均值 2.43（+0.18）/CAGR 27.43（+3.36）；'
  '但 train 均值 1.45（−0.04）/CAGR 8.75（−0.96）/Sharpe 1.61（−0.13）、2015–19 CAGR 5.52（−0.13）。')
A('- **c（R1 任意 gap）**：245 笔；full 均值 **1.40（−0.40）**、CAGR 14.68（+1.05）、**MDD −11.44（−2.27 差）**、Sharpe **1.78（−0.23）**、Calmar 1.28（−0.21）；'
  'train 均值 0.89（−0.59）；OOS 均值 2.03（−0.16）但 CAGR 23.72（+4.29）、Sharpe 2.26（−0.09）；2024–26 均值 2.08（−0.17）/CAGR 30.12（+6.05）。')
A('- **d（R1 & rr2）**：243 笔；与 c 几乎相同（均值 1.42、CAGR 14.76、MDD −11.44、Sharpe 1.79、Calmar 1.29）。`rr_now<2` 在这个池只砍 2 笔，几乎无影响。')
A('- **e（R1 & rr2 & ret20<20）**：229 笔；full 均值 1.54（−0.27）、CAGR 14.91（+1.28）、MDD −11.44、Sharpe 1.82（−0.19）、Calmar 1.30；'
  'train 均值 0.94（−0.55）；OOS 均值 2.33（+0.14）/CAGR 24.69（+5.26）/Sharpe 2.37（+0.02）；2024–26 均值 2.44（+0.20）/CAGR 31.99（+7.92）。')
A('- **混合执行 +h**：a+h full 均值 1.83（+0.02）、CAGR 13.68（+0.05）、Sharpe 2.05（+0.04）、MDD −9.31（−0.14）；'
  '**但 train 均值 1.18（−0.30）/CAGR 7.30（−2.41）/Sharpe 1.35（−0.39）**，2015–19 均值 1.23（−0.30）；OOS 均值 2.59（+0.41）/CAGR 23.38（+3.95）/Sharpe 2.83（+0.48）、2024–26 均值 2.66（+0.41）。'
  'b+h full 均值 1.90（+0.10 vs a）、CAGR 14.09（+0.46），同样是 train 降 OOS 升；e+h full 均值 1.66、CAGR 16.03（+2.40）、Sharpe 2.05（+0.04）、MDD −10.38，train 0.90（−0.58）、OOS 2.67（+0.48）。')
A('')
A('**S4（规 a 基准：216 笔，均值 1.768%，PF 2.41，CAGR 15.33%，MDD −10.96%，Sharpe 2.16，Calmar 1.40）**')
A('')
A('- **b（zp 0.8，gap>0）**：202 笔；full 均值 1.84（+0.07）、CAGR 15.39（+0.06）、Sharpe 2.18（+0.02）、MDD −10.96（不变）、Calmar 1.40；'
  'OOS 均值 2.32（+0.14）/CAGR 23.16（+1.70）/Sharpe 2.77（+0.16）；2024–26 均值 2.68（+0.12）/CAGR 30.61（+2.01）；'
  'train 均值 1.43（0.00）/CAGR 10.21（−0.99）/Sharpe 1.68（−0.11）。')
A('- **c（R1）**：279 笔；full 均值 **1.61（−0.15）**、CAGR **19.43（+4.10）**、**MDD −12.81（−1.85 差）**、Sharpe **2.06（−0.10）**、Calmar 1.52（+0.12）；'
  'train 均值 0.95（−0.48）；OOS 均值 2.45（+0.28）/CAGR 31.83（+10.37）/Sharpe 2.62（+0.01）；2024–26 均值 2.36（−0.20）/CAGR 34.41（+5.81）。')
A('- **d（R1 & rr2）**：276 笔；基本同 c（均值 1.63、CAGR 19.42、MDD −12.81、Sharpe 2.06、Calmar 1.52）。')
A('- **e（R1 & rr2 & ret20<20）**：265 笔；full 均值 1.72（−0.05）、CAGR 19.25（+3.92）、MDD −12.81、Sharpe 2.05（−0.11）、Calmar 1.50；'
  'train 均值 1.04（−0.39）；OOS 均值 2.63（+0.45）/CAGR 31.21（+9.75）/Sharpe 2.58（−0.03）；2024–26 均值 2.54（−0.01）/CAGR 33.92（+5.32）。')
A('- **混合执行 +h**：a+h full 均值 1.77（+0.01）、CAGR 15.03（−0.30）、Sharpe 2.13（−0.03）、MDD −12.48（−1.52 差）；**train 均值 1.20（−0.22）/CAGR 8.99（−2.21）/Sharpe 1.48（−0.31）**，2015–19 均值 0.96（−0.13）；'
  'OOS 均值 2.46（+0.28）/CAGR 24.17（+2.71）/Sharpe 2.89（+0.28）、2024–26 均值 2.90（+0.34）。e+h full 均值 1.85（+0.08）、CAGR 20.35（+5.02）、Sharpe 2.23（+0.07）、MDD −15.10；train 1.02（−0.41）、OOS 2.97（+0.79）/CAGR 35.71（+14.25）/Sharpe 2.98（+0.37）。')
A('')
A('### 4.2 怎么选：给 lead 的 3 句话')
A('')
A('1. **在 S2 / S4 这种已经很严的池上，之前的“R1 放宽 gap>0”不再是改进，而是“加交易数”。** c/d/e 相对 a：单笔均值下降（S2 −0.40/−0.39/−0.27；S4 −0.15/−0.14/−0.05）、Sharpe 下降（S2 2.01→1.78~1.82；S4 2.16→2.05~2.06）、MDD 变差（S2 −9.17→−11.44；S4 −10.96→−12.81）；'
  '换来的是笔数 c +33%/+29%、e +24%/+23% 和 full CAGR 上升（S2 13.63→14.68~14.91；S4 15.33→19.25~19.43，Calmar 在 S4 略升 1.40→1.50~1.52）。'
  '因此：**如果 lead 的“进取”是指同样仓位下更高 CAGR 且能接受回撤变大，e 可当候选；但它不是“质量提升”，与 P1/P2 上的 R1 结论（均值也升）不同，需按 S2/S4 的口径看。**')
A('2. **“均衡（S2/S4 + 现行或 b）”更稳**：b（zone_pos 0.5→0.8，**保留 gap>0**）在 S2/S4 的 full 上基本中性偏好（均值 +0.04/+0.07、CAGR +0.16/+0.06、Sharpe +0.03/+0.02、MDD 不变），OOS 与 2024–26 有可见改善（S2 OOS 均值 +0.13/CAGR +1.92；S4 +0.14/+1.70），代价是 train 略降（CAGR −0.96/−0.99）——这是低风险的小幅倾斜，不能期待大跃升。'
  '**若 lead 只能二选一：均衡选 S2/S4 现行（或 b），进取选 e；不要选 c/d 作为“均衡”。**')
A('3. **混合执行在 S2/S4 上不再是“两段都改善”**：full 几乎持平（a+h 均值 +0.02/+0.01、Sharpe +0.04/−0.03），收益完全来自 2022–2026（OOS 均值 +0.40/+0.28），2015–2019/train 明显拖后腿（均值 −0.30/−0.22）。'
  '主报告里把它列为“可先落地”需降级为**小仓位并行验证，且优先在未加 S2/S4 这类严格 T 日过滤的池（P1/P2）上使用**——它在 P1/P2 的 train 上也只是持平/小幅正，不是稳赚。'
  '（在 S2/S4 上，混合执行只在 OOS/2024–26 为正、train 为负，属于 regime 依赖；详见 §2/§3 表。）')
A('')
A('### 4.3 “均衡 vs 进取”对照表（OOS 2022–2026 为主，含 train）')
A('')
rows = []
for pool in ('S2', 'S4'):
    for r, nm in (('a', '均衡: a 现行'), ('b', '均衡: b zp0.8+gap>0'), ('e', '进取: e R1+rr2+ret20<20'),
                  ('c', '进取: c R1'), ('d', '进取: d R1+rr2')):
        for per, pn in (('train_2015_2021', 'train'), ('oos_2022_2026', 'OOS')):
            x = res[(res.pool == pool) & (res.rule == r) & (res.execution == 'open') & (res.period == per)].iloc[0]
            rows.append({'池': pool, '方案': nm, '区间': pn, 'n': int(x['n']), '均值%': x['mean'], 'PF': x['pf'],
                         'CAGR%': x['cagr'], 'MDD%': x['mdd'], 'Sharpe': x['sharpe'], 'Calmar': x['calmar'],
                         'Δ均值': add(x['d_mean']), 'ΔCAGR': add(x['d_cagr']), 'ΔSharpe': add(x['d_sharpe'])})
A(T(pd.DataFrame(rows)))
A('')
A('## 5. 产出文件')
A('')
A('| 文件 | 内容 |')
A('|---|---|')
A('| `addendum_s2.py` | 计算脚本（读 `common.load()`；池/规则/混合执行定义见文件头） |')
A('| `make_addendum_s2.py` | 由 CSV 生成本 md |')
A('| `addendum_s2_results.csv` | 长表：pool × rule(a–e) × execution(open/hybrid1) × period(5) = 100 行；含 n/胜率/均值/中位/PF/PL/t/CI/CAGR/MDD/Sharpe/Calmar/平均仓位 + 相对本池 a(open) 的 d_* 增量 |')
A('| `addendum_s2_wide.csv` | 只含 open 执行的同一长表（== 主表） |')
A('| `addendum_s2_trades.csv` | 每个 pool×rule 的逐笔（sig_date/buy_date/code/gap_pct/zone_pos/rr_now/ret20/ret5/ret60/vol_ratio/atr_pct/r1/r3/r5/e_close3/lim1_ret/hybret/lim1_fill） |')
A('')
A('> 复现：`python -X utf8 addendum_s2.py && python -X utf8 make_addendum_s2.py`（在 `research_opt/entry/` 下；`common.load()` 会自动重建缓存）。')
A('')

out = '\n'.join(P) + '\n'
with open(os.path.join(HERE, 'ADDENDUM_S2.md'), 'w', encoding='utf-8', newline='\n') as f:
    f.write(out)
print('ADDENDUM_S2.md written chars=%d lines=%d' % (len(out), out.count('\n')))
