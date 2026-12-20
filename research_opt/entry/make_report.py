# -*- coding: utf-8 -*-
"""由落盘结果 CSV 生成 REPORT.md（UTF-8 无 BOM，LF）。

运行: python -X utf8 make_report.py
依赖: run_rules.py / run_rules2.py / run_limits.py / run_pools.py / finalist_analysis.py 的结果 CSV；
      以及 common.load()（用于现场重算的分档表）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import common as C

HERE = os.path.dirname(os.path.abspath(__file__))
FEE = C.FEE


def nf(x, nd=2, na='—'):
    if x is None:
        return na
    if isinstance(x, str):
        return x
    try:
        if pd.isna(x):
            return na
    except Exception:
        return str(x)
    return ('%.' + str(nd) + 'f') % float(x)


def md_table(rows, cols=None):
    """rows: list[dict] 或 DataFrame; cols: 列顺序（缺省取 DataFrame 列）。"""
    d = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    if cols is not None:
        d = d[cols]
    header = '| ' + ' | '.join(str(c) for c in d.columns) + ' |'
    sep = '|' + '|'.join(['---'] * len(d.columns)) + '|'
    out = [header, sep]
    for r in d.itertuples(index=False, name=None):
        out.append('| ' + ' | '.join('' if v is None else str(v) for v in r) + ' |')
    return '\n'.join(out)


# --------------------------------------------------------------------------- data
df = C.load()
gap = df['gap_pct']
zp = df['zone_pos']
inz = df['inzone']
rules1 = pd.read_csv(os.path.join(HERE, 'rules_results.csv'))
rules2 = pd.read_csv(os.path.join(HERE, 'rules2_results.csv'))
summ = pd.read_csv(os.path.join(HERE, 'finalists_summary.csv'))
pools = pd.read_csv(os.path.join(HERE, 'pools_summary.csv'))
timing = pd.read_csv(os.path.join(HERE, 'timing_results.csv'))
lim = pd.read_csv(os.path.join(HERE, 'limit_results.csv'))
fixed = pd.read_csv(os.path.join(HERE, 'finalists_fixedname.csv'))
sens = pd.read_csv(os.path.join(HERE, 'finalists_sensitivity.csv'))
boot = pd.read_csv(os.path.join(HERE, 'finalists_bootstrap.csv'))
hyb = pd.read_csv(os.path.join(HERE, 'finalists_hybrid.csv'))
setdiff = pd.read_csv(os.path.join(HERE, 'finalists_setdiff.csv'))
excl = pd.read_csv(os.path.join(HERE, 'finalists_excluded_rr2.csv'))
ally = pd.read_csv(os.path.join(HERE, 'finalists_yearly.csv'))
yearly2 = pd.read_csv(os.path.join(HERE, 'rules2_yearly.csv'))
allport = pd.read_csv(os.path.join(HERE, 'all_signals_portfolio.csv'))

# 统一查找 (universe, rule) 的规则级指标
COMMON = ['rule', 'desc', 'universe', 'f_n', 'f_win', 'f_mean', 'f_median', 'f_pl', 'f_pf', 'f_t',
          'tr_n', 'tr_mean', 'tr_t', 'tr_pf', 'oos_n', 'oos_mean', 'oos_t', 'oos_pf',
          'port_full_cagr', 'port_full_mdd', 'port_full_sharpe', 'port_full_calmar',
          'port_tr_cagr', 'port_tr_mdd', 'port_tr_sharpe', 'port_oos_cagr', 'port_oos_mdd', 'port_oos_sharpe']
a1 = rules1[COMMON].copy()
a2 = rules2[COMMON].copy()
a3 = summ[COMMON].copy()
look = pd.concat([a1, a2, a3], ignore_index=True).drop_duplicates(['universe', 'rule'], keep='last')
look = look.set_index(['universe', 'rule'])


def lk(u, r):
    return look.loc[(u, r)]


def srow(u, r):
    return summ[(summ.universe == u) & (summ.rule == r)].iloc[0]


U1, U2 = 'U1_top10F', 'U2_F'

# --------------------------------------------------------------------------- bucket helpers
def bucket_table(sub, col, bins, labels, right=False, name='桶'):
    cat = pd.cut(pd.to_numeric(sub[col], errors='coerce'), bins, right=right, labels=labels)
    rows = []
    for lab in labels:
        g = sub[cat == lab]
        if len(g) == 0:
            continue
        st = C.tstats(g['r3'], fee=FEE)
        tr = g[g.sig_date <= '2021-12-31']
        oo = g[g.sig_date >= '2022-01-01']
        rows.append({name: str(lab), 'n': st['n'], '占比%': round(len(g) / len(sub) * 100, 1),
                     '胜率%': st['win'], '均值%': st['mean'], '中位%': st['median'], 'PF': st['pf'], 't': st['t'],
                     '训练均值%': round(float(tr.r3.mean() - FEE), 2) if len(tr) else None,
                     'OOS均值%': round(float(oo.r3.mean() - FEE), 2) if len(oo) else None})
    return pd.DataFrame(rows)


GAP_BINS = [-np.inf, -3, -1, 0, 0.25, 0.5, 1, 2, 3, 5, 7, np.inf]
GAP_LAB = ['≤-3', '-3~-1', '-1~0', '0~0.25', '0.25~0.5', '0.5~1', '1~2', '2~3', '3~5', '5~7', '>7']
ZP_BINS = [-np.inf, 0, 0.3, 0.5, 0.7, 0.8, 0.9, 1.0, np.inf]
ZP_LAB = ['<0', '0~0.3', '0.3~0.5', '0.5~0.7', '0.7~0.8', '0.8~0.9', '0.9~1.0', '≥1']


def crosstab_cells(sub):
    gb = pd.cut(sub['gap_pct'], [-1, 0, 0.25, 0.5, 1, 2, 3, np.inf], right=True,
                 labels=['-1~0', '0~0.25', '0.25~0.5', '0.5~1', '1~2', '2~3', '>3'])
    zb = pd.cut(sub['zone_pos'], [0.5, 0.7, 0.8, 0.9, 1.0, np.inf], right=False,
                labels=['0.5~0.7', '0.7~0.8', '0.8~0.9', '0.9~1.0', '≥1'])
    rows = []
    for gl in ['-1~0', '0~0.25', '0.25~0.5', '0.5~1', '1~2', '2~3', '>3']:
        row = {'gap \\ zone_pos': gl}
        for zl in ['0.5~0.7', '0.7~0.8', '0.8~0.9', '0.9~1.0', '≥1']:
            gg = sub[(gb == gl) & (zb == zl)]
            row[zl] = '—' if len(gg) == 0 else '%d / %.2f' % (len(gg), gg['r3'].mean() - FEE)
        rows.append(row)
    return pd.DataFrame(rows)


def grid_table(u):
    gs = [-1.0, -0.5, 0.0, 0.15, 0.25]
    zs = [0.5, 0.65, 0.8, 0.9]
    rows = []
    for g in gs:
        row = {'gap 下限 g \\ zp 下限 z': 'g>%g%%' % g}
        for z in zs:
            nm = 'grid_g%g_z%g' % (g, z)
            if g == 0.0 and z == 0.5:
                r = lk(u, 'base_ap')
            else:
                r = lk(u, nm)
            row['z≥%g' % z] = '%.2f (%d) ／ OOS %.2f' % (r['f_mean'], r['f_n'], r['oos_mean'])
        rows.append(row)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- report
P = []
A = P.append

A('# QuantDesk 次日竞价确认 → 买入执行：研究报告（entry）')
A('')
A('- 子任务：`task-5`（entry）· 生成日期 2026-12-20 · 全部产出在 `research_opt/entry/`；数据库只读，未改生产代码、未写库、未 commit。')
A('- 数据：`research_opt/data/candidates.csv.gz`（190,301 行 × 168 列，信号日 2015-01-05 ~ 2026-12-17，买入日 2015-01-06 ~ 2026-12-18）。'
  '该文件包含全部“可买档”候选（未按竞价过滤），本次未重建任何特征/收益。')
A('- 费用口径：`FEE = 0.127` 百分点/笔（单边万 2.5 佣金 + 卖出千 1 印花税；与现回测/`selection/eval_lib.py` 一致）。'
  '文中“净”均指 `毛收益% − 0.127`；**PF（Profit Factor = 总盈利/总亏损）** 与 **PL（均盈/均亏）**。')
A('- 复现：`python -X utf8 run_rules.py && python -X utf8 run_rules2.py && python -X utf8 run_limits.py && '
  'python -X utf8 run_pools.py && python -X utf8 finalist_analysis.py && python -X utf8 make_report.py`。')
A('')
A('> **先读这一段（研究定位）**：本报告系统扫描了 153 个具名规则/过滤（另含 6 种买入时点、12 种限价/混合执行），**没有做严格的族错误率校正**。'
  '凡“全样本 + train/OOS 都好看”的规则，其阈值都不可避免地受过 OOS 信息的启发；`zone_pos≥0.8` 就是全样本上的局部拐点，'
  '按 train-only 选阈值不一定会选到它。因此文末的推荐是 **“优先前瞻验证候选 + 可先行的执行层改动”**，不是“把现规则直接换掉”。'
  '若团队只接受经严格 OOS 确认的规则，则应**保留现竞价规则**。')
A('')

# ---------------- 0. 速览
A('## 0. 结论速览')
A('')
A('1. **现竞价规则是有效过滤，且在 P1 上已很难被显著超越。** `in_buy_zone & gap>0 & zone_pos>=0.5`'
  '（等价于 `auction_verdict∈{出手,谨慎出手}`）把 P1 池（`in_top10 & 三道过滤` 每日按 pick_rank 第一只，1,249 个有效样本）'
  '的净均值从 **0.129%** 提到 **1.301%**（305 笔，t=3.18）；P2 池（全候选三道过滤的每日第一只，1,481 笔）从 **0.232%** 提到 **0.510%**（848 笔，t=2.23）。'
  '把 gap>0 的“上半区”放宽为“区内任意位置”会显著变差（U1 0.706% / U2 0.614%）——**竞价确认的价值真实存在，方向是“买区上半部 + 适度高开”**。')
A('2. **单点最优候选 R1：`in_buy_zone & zone_pos >= 0.8`（不再要求 gap>0）**。'
  '即“只买开盘落在买区最上沿 20% 的票”，既保留现规则里接近买区上沿的高开，也接纳“低开但仍在买区上沿”的票，并剔除 zone_pos 0.5~0.8 的弱势格。'
  'P1：305→398 笔，均值 1.301→**1.348%**，t 3.18→**3.56**，组合 CAGR 13.17→**19.72%**、Sharpe 1.39→**1.65**、MDD −29.12→−27.12%、Calmar 0.45→0.73；'
  'P2：848→1,002 笔，均值 0.510→**0.676%**，t 2.23→**2.96**，CAGR 7.77→**23.53%**、Sharpe 0.62→**1.44**、MDD −37.32→−33.26%。'
  'OOS(2022–2026)：P1 均值 1.782%（基准 1.619%）、P2 0.926%（基准 0.725%），两池同向。'
  '**注意：在 lead 追加的 S2/S4 严筛选池上 R1 不再提高单笔均值与 Sharpe、只提高 CAGR（见 `ADDENDUM_S2.md`）——R1 是“全候选池”的结论，不能外推到已经过 ret60/atr 等严筛选的池。**')
A('3. **建议叠加的 T 日均值/尾部风险过滤（不改竞价规则也可用）：`rr_now < 2` 最便宜，其次 `ret20 < 20%`（= 实盘 `chg20<20`）或 `ret5 <= 10%`。** '
  '综合最佳候选 **`R1 & rr_now<2 & ret20<20%`**：P1 366 笔、均值 **1.614%**、胜率52.5%、PF 1.98、t=4.22，组合 **CAGR 23.88% / MDD −15.87% / Sharpe 2.06 / Calmar 1.50**'
  '（OOS 160 笔 均值 1.83% t=2.94，OOS CAGR 32.08%、Sharpe 2.39）；P2 946 笔、均值 0.83%、t=3.61，组合 CAGR 25.16% / MDD −36.83% / Sharpe 1.60（OOS 422 笔 0.84% t=2.37，CAGR 27.90%、Sharpe 1.66）。'
  '更保守的替代是 `R1 & rr_now<2 & ret5<=10%`（P1 322 笔、CAGR 19.10%、MDD −16.44%、Sharpe 1.87；P2 853 笔、CAGR 22.41%、MDD **−21.92%**、Sharpe 1.58）。')
A('4. **买入时点：保留 T+1 开盘买。** T+1 收盘买、T+2 开盘买、T+3 开盘买在 P1/P2 上全部更差：'
  'P1 均值 0.763 / 0.849 / 0.421 vs 1.301；P2 0.216 / 0.302 / 0.131 vs 0.510。想“等回踩再买”会损失开盘后的动量段。')
A('5. **限价单：纯限价不推荐做默认；“−1% 限价 + 未成交收盘买”的混合执行在 P1/P2 上改善，但仅限 2022+，故降级为小仓验证（详见 ADDENDUM_S2 对 S2/S4 的补充）。** '
  '纯限价（T+1 当日有效，low≤limit 才成交）：d=1% 成交率 74.1%/75.0%，成交子集均值 1.617%/0.615%（确实比基准高），'
  '但未成交票平均还有 **+3.31%/+3.22%**（按开盘买的机会成本），**每信号期望反而降到 1.198%/0.461%**（比开盘买低 0.10/0.05pp）——限价是在“放弃赢家”换折价。'
  '混合执行（挂 open×0.99，收盘没成交就按收盘买）则保留全部信号：P1 均值 1.301→**1.378%**（t 3.18→3.51，CAGR 13.17→14.40%，Sharpe 1.39→1.55）；'
  'P2 0.510→**0.643%**（t 2.23→2.92，CAGR 7.77→13.55%，Sharpe 0.62→1.04）；在综合最佳规则上进一步把 P1 均值 1.61→1.84、CAGR 23.88→27.54%、Sharpe 2.06→2.40；P2 0.83→1.02、CAGR 25.16→34.03%、Sharpe 1.60→2.13。'
  '**但补充评估（`ADDENDUM_S2.md`）显示：在 lead 追加的 S2/S4 严筛选池上，混合执行只在 OOS/2024–26 为正、train 为负（全样本 a+h 仅 +0.02/+0.01pp）→ 收益更像 2022+ 的 regime 现象，不宜无条件当默认。**')
A('6. **不推荐**：① 放宽追强（接受 gap 0.5~2% 的 over_buy）——只在 P2 看似有效，P1 均值从 1.30 掉到 0.92~0.94、MDD 恶化到 −56% 以下；'
  '② 只买回踩到 buy_lo 附近（zone_pos<0.3）——两池均值只有 0.2~0.3%；③ 用 gap 阈值收紧替代 zone_pos——train 改善但 OOS 不一致；'
  '④ 用 T+1 收盘/ T+2 开盘替代开盘；⑤ 把纯限价单当默认（每信号期望下降、暴露下降）。')
A('')
A('**明确推荐（给主代理）**：')
A('- **是否建议直接替换现竞价规则**：**不建议全量直接替换**。建议 **保留现规则为默认**，把 `R1 & rr_now<2 (& ret20<20%)` 作为 **A/B 并行/小仓位的前瞻验证候选**（先纸面跟踪 1–2 个月），验证通过后再切 `auction.py` / `backtest_auction.py` 的竞价判定。')
A('- **可以小仓并行验证的执行层改动**：`auction.py` 在 9:25 拿到今开后，把“开盘市价买”改为 “挂 open×0.99 当日有效限价，收盘未成交改收盘价买”；它不改选股、在 P1/P2 及最优规则上 full 期改善，且顺带缓解了“看到开盘价又按同价成交”的前视假设。'
  '**但在 S2/S4 上 train 期为负、只有 2022+ 改善（见 ADDENDUM_S2 §4），所以只建议小仓 A/B，不建议立即全量替换默认执行。**')
A('- **落点**：竞价条件在 `signals.py::price_verdict`（L121 `strong = pct > 0 and zp >= 0.5`）或 `backtest_auction.py::_auction_verdict`（L226-262）/`auction.py::check_auction`（L242-272）的竞价判定层；'
  '`rr_now<2` 可用 `conclusions.rr_now`；`ret20<20` 可用 `engine` 的 `chg20`（已验证逐行相等）；`ret5<=10` 需在结论 features/kline 里补 5 日涨幅；'
  '回测同步改 `backtest_auction.py::_auction_verdict`，历史研究口径同步改 `v3_long_eval.py` L69-72 的过滤/重算流程。详见 §8。')
A('')

# ---------------- 1. 口径
A('## 1. 口径与基准复现')
A('')
A('### 1.1 收益与统计口径')
A('- `r_h = (close_{buy_date+h} / b_open − 1) × 100`，h∈{1..10}，为买入日开盘买、第 h 个交易日收盘卖的毛收益（百分点）；`r3` 是现策略持有（T+1 开盘买到 T+4 收盘，即持有 3 个交易日）；`r1`、`r5` 为对照 horizon。')
A('- 逐笔统计均为**净收益**（`毛 − 0.127`）。胜率 = 净收益>0 的占比；PF = 净盈利总和 / |净亏损总和|；PL = 均盈 / |均亏|；`t = 均值 / (样本标准差/√n)`（不假设正态，仅作量级参考；另给出 bootstrap 95% CI）。')
A('- 组合（与 `selection/eval_lib.py::portfolio`、`v3_long_eval.py::portfolio` 完全同一算法，已复现基准数字）：'
  '初始权益 1.0；按 `buy_date` 顺序处理信号；每个信号分配 `权益 × 50%`（`level==满仓猛干`）或 `权益 × 50%`（`轻仓尝试`），现金不足取现金；最多 5 个持仓；'
  '持有到 `buy_date+3` 收盘（`h=3`）结算，每笔扣 0.127；持仓期间按线性进度 mark-to-market；不加杠杆、现金可闲置；'
  'CAGR = `(期末/期初)^(252/交易日数) − 1`；Sharpe = 日收益均值/标准差 × √252；MDD = 权益高水位回撤；Calmar = CAGR/|MDD|。')
A('- 组合窗口：train=2015–2021，OOS=2022–2026，另给 2015–2019、2020–2026、2024–2026 与逐年；每个窗口独立从 1.0 起算（与 `eval_lib.portfolio(start,end)` 一致）。')
A('- 口径已核对：P1 复现 305 笔、净均值 1.301%、PF 1.76、t 3.18、组合 CAGR 13.17% / MDD −29.12% / Sharpe 1.39；P2 复现 848 笔、均值 0.510%、PF 1.25（与任务书一致）。')
A('')
A('### 1.2 候选池定义与基准总览')
A('')
pt = pools.copy()
pt = pt[~pt['pool'].str.startswith('全候选 & pick_rank==1')].reset_index(drop=True)
pt['池'] = pt['pool']
ptab = pd.DataFrame({
    '池': pt['pool'],
    '有效n': pt['f_n'].astype(int),
    '胜率%': pt['f_win'], '均值%': pt['f_mean'], '中位%': pt['f_median'], 'PF': pt['f_pf'], 't': pt['f_t'],
    '训练均值%': pt['tr_mean'], 'OOS均值%': pt['oos_mean'], 'OOS t': pt['oos_t'],
    'r1均值%': pt['r1_mean'].round(2), 'r5均值%': pt['r5_mean'].round(2),
})
A(md_table(ptab))
A('')
A('要点：')
A('- **竞价确认的增量价值**：`in_top10&三道过滤`（2,864 行，均值 0.414%）→ 加竞价（357 行，1.166%）→ 每日第一只（305 行，1.301%）；'
  '全候选三道过滤（13,703 行，0.657%）→ 加竞价（1,645 行，0.789%）→ 每日第一只（848 行，0.510%）。没有竞价时 `in_top10&三道过滤&当日第一` 只有 0.129%（1,249 笔）。')
A('- **不加任何过滤的池很差**：全候选 190,301 行净均值 0.279%（t 18.9 是大 n 的假显著，OOS 仅 0.203%）；`in_top10&当日第一` 为 −0.182%。'
  '`全候选&竞价通过` 0.299%、`in_top10&竞价通过` 0.171%——说明竞价规则要配合三道过滤与排名截断才有意义。')
A('- **P2（848 笔、0.510%）是真正的短板**：其均值只有 P1 的 39%。如果 live 的顺序确实是“全候选→三道过滤→每日第一只→竞价”，'
  '则本次研究的最大价值就在 P2：把 P2 的均值/组合指标做上去（见 §5）。')
A('')

# ---------------- 2. 任务1
A('## 2. 任务 1：竞价/开盘条件')
A('')
A('> 下表的“分档”先把买区/竞价规则放一边，直接在候选池上看条件收益；每格为净 r3（%）。'
  '`U1_top10F` = `in_top10 & 三道过滤`（P1 的规则前候选池，2,864 行）；`U2_F` = 全候选三道过滤（P2 的规则前候选池，13,703 行）。')
A('')
A('### 2.1 gap_pct（T+1 开盘 / T 收盘 − 1，%）分档')
A('')
for u, nm in ((U1, 'U1：in_top10 & 三道过滤（2,864 行）'), (U2, 'U2：全候选三道过滤（13,703 行）')):
    sub = df[(df['top'] & df['F']) if u == U1 else df['F']]
    t = bucket_table(sub, 'gap_pct', GAP_BINS, GAP_LAB, right=True, name='gap 桶（右闭）')
    A('**%s**' % nm)
    A('')
    A(md_table(t))
    A('')
A('- 在 U1：现规则吃的是 `0~0.25`（0.94%）与 `0.25~0.5`（1.56%）两格；`1~2`（1.23%）看上去也不错但只来自非首位候选；`2~3` 转负（−0.24%）、`>7` 大幅负（−1.41%）。'
  '`-1~0` 的均值 0.32% 明显低于正 gap 两格，但内部**分层极大**：见 2.2 的 zone_pos——低开不一定差，关键看开在买区什么位置。')
A('- 在 U2：`0.5~1`（0.96%）、`1~2`（1.61%）、`3~5`（1.02%）也不差，似乎可以“放宽追强”；但这是**全部信号**的池子，规则级按 pick_rank 取每日第一只后，'
  '放宽到 0.5~2% 的 over_buy 在 P1 反而把均值拖到 0.92~0.94%（§2.4、§2.5）。这就是为什么不能只看分档表加规则。')
A('- `≤-3` 在 U1 是 0.69%（n=108）看似不差但 OOS/稳定性差、且只有 108 个；在 U2 是 −0.01%。`-3~-1` 在 U1 只有 0.03%。深度低开不接。')
A('')
A('### 2.2 zone_pos = (open − buy_lo)/(buy_hi − buy_lo) 分档')
A('')
for u, nm in ((U1, 'U1：in_top10 & 三道过滤'), (U2, 'U2：全候选三道过滤')):
    sub = df[(df['top'] & df['F']) if u == U1 else df['F']]
    t = bucket_table(sub, 'zone_pos', ZP_BINS, ZP_LAB, right=False, name='zone_pos 桶（左闭）')
    A('**%s**' % nm)
    A('')
    A(md_table(t))
    A('')
A('- **方向明确：zone_pos 越高越好，但只在“买区内”成立。** U1 从 0.5 以下的 0.2~0.3% 抬到 0.8~0.9 的 1.01%、0.9~1.0 的 1.77%；'
  'U2 同样 0.8~0.9 为 0.69%、0.9~1.0 为 0.89%（高于 0.5~0.7 的 0.58%）。'
  '高于买区（≥1，over_buy）在 U2 全部信号里 1.17%（n=3,166）看着很好、但在 U1 只有 0.48%——是“强票梯队”的幸存者效应，不是可稳定复制的竞价 alpha。')
A('- `gap>0` 与 `zone_pos≥0.7` 高度重合（见 2.3 交叉表）：正 gap 的票几乎都落在 zp 上沿；因此“现规则的 gap>0”实际是在要求“高开且开在买区上沿”，'
  '而“低开且 zp 高”的票（gap −0.5~0、zp 0.8~0.9）被 gap>0 这一条挡在门外——这是 R1 要补回的部分。')
A('- 低于买区（zp<0）在 U1 只有 0.25%（n=262）；U2 为 0.40%（n=1,252），都不如区内上沿。')
A('')
A('### 2.3 gap × zone_pos 交叉表（U1；格 = n / 净均值%）')
A('')
sub1 = df[df['top'] & df['F']]
A('**U1：in_top10 & 三道过滤（仅列 zp≥0.5 的格；<0.5 见上表）**')
A('')
A(md_table(crosstab_cells(sub1)))
A('')
sub2 = df[df['F']]
A('**U2：全候选三道过滤（对照）**')
A('')
A(md_table(crosstab_cells(sub2)))
A('')
A('- 交叉表把机制说清楚了：`gap>0` 的格只出现在 zp 0.7~1.0；`gap∈(0,0.25]` 集中在 zp 0.8~0.9（U1 均值 0.82%）与 0.9~1.0（3.34%）；'
  '`gap∈(0.25,0.5]` 集中在 zp 0.9~1.0（1.61%）与 ≥1（4.23%）；'
  '**`gap∈(-1,0]` 且 zp 0.7~0.9 的格（U1 0.63%）几乎与现规则的低端相当，却被 gap>0 排除。** '
  '而 zp 0.5~0.7 的格集中在 gap −1~0（均值 −0.01%），是典型的“弱势区”，应当剔除。')
A('- 因此比“放宽/收紧 gap”更本质的变量是 **zone_pos**：`R1 = in_buy_zone & zone_pos>=0.8` 正好同时做两件事：'
  '剔除 zp 0.5~0.8（U2 的 base_only 194 笔均值 0.05%！） + 接纳低开高位的票（U1 R1_only 124 笔均值 1.247%，其中 gap≤0 的 121 笔 1.313%）。')
A('')
A('### 2.4 规则级评估：把条件变成“每日按 pick_rank 第一只”')
A('')
A('定义：对候选池 U（U1=`in_top10&三道过滤`，U2=`三道过滤`），先按规则掩码筛，再在 `buy_date` 内按 `pick_rank`（原行序）取第一只；'
  '这就是“规则换了之后当天实际会买谁”。基准 `base_ap` 在该定义下精确复现 P1=305 / P2=848。'
  '下表 `in_buy_zone & gap>g & zone_pos≥z` 的网格，单元格 = **全样本净均值% (n) ／ OOS 净均值%**。')
A('')
for u, nm in ((U1, 'U1：in_top10 & 三道过滤'), (U2, 'U2：全候选三道过滤')):
    A('**%s**' % nm)
    A('')
    A(md_table(grid_table(u)))
    A('')
A('- 行列含义：`g` 是 gap 下限（>），`z` 是 zone_pos 下限（≥）；`g=0,z=0.5` 格 = 现规则。'
  '在 U1，沿 z 从 0.5→0.65→0.8→0.9 的均值（g=-1 行）为 0.69→0.92→**1.35**→1.74，方向向上；但样本从 808 缩到 135。'
  'U2 在 z=0.8 最好（0.68），z=0.9 又掉到 0.48（OOS 甚至 0.00）——**不是单调曲线，0.8 是局部最佳**。'
  'g 从 −1 抬到 0/0.15/0.25 在 U1 会把大量低开好票挡掉（z=0.8 时 1.35→1.34→1.21→1.58，n 从 398 缩到 287→206→135），'
  '所以**不要用 gap 下限去替代 zone_pos 阈值**（收益被样本损失吃掉）。')
A('- 同一网格的完整逐笔（全样本/训练/OOS/逐年、组合、全部信号）在 `rules_results.csv` 的 `grid_*` 行；`rules2_results.csv` 另有 z=0.50~0.95 的 15 档阈值曲线（`inz_zp_*`），完整展示了非单调性。')
A('- 在 U1，`g=-1,z=0.8` 与 `g=-0.5,z=0.8` 完全相同（低开高位的 gap 都 > −0.5%），所以 R1 实际是“gap 不设下限、只要求 zp≥0.8”。'
  '在 U2 同样两行完全一致（1,002 笔）。')
A('')
A('### 2.5 关键候选规则对比（规则级，每日第一只）')
A('')
key_cols = ['f_n', 'f_win', 'f_mean', 'f_median', 'f_pf', 'f_t', 'tr_mean', 'oos_mean', 'oos_t',
            'port_full_cagr', 'port_full_mdd', 'port_full_sharpe', 'port_full_calmar']
key_rules = [
    ('base_ap', '现规则：in_zone & gap>0 & zp≥0.5'),
    ('inz_zp_0.75', 'zp≥0.75（不限 gap 正负）'),
    ('inz_zp_0.8', 'zp≥0.80（不限 gap 正负）= R1'),
    ('inz_zp_0.82', 'zp≥0.82（不限 gap 正负）'),
    ('inz_zp_0.9', 'zp≥0.90（不限 gap 正负）'),
    ('now_zpge_0.8', '现规则 & zp≥0.80（只收紧 zp）'),
    ('now_zpge_0.9', '现规则 & zp≥0.90'),
    ('now_gapge_0.25', '现规则 & gap≥0.25%'),
    ('now_gapge_0.35', '现规则 & gap≥0.35%'),
    ('ob_0.5_1', '只买 gap∈(0.5,1]（追强）'),
    ('ob_0.5_1.5', '只买 gap∈(0.5,1.5]（追强）'),
    ('cur_plus_ob_le1', '现规则 ∪ gap∈(0.5,1]'),
    ('cur_plus_ob_le2', '现规则 ∪ gap∈(0.5,2]'),
    ('now_ret20_10_20', '现规则 & ret20∈[10,20)%'),
    ('now_rr_now_lt2', '现规则 & rr_now<2'),
    ('now_score_ge_85', '现规则 & score≥85'),
    ('now_atr_3_4.5', '现规则 & atr∈[3,4.5]'),
    ('now_ret5_le_10', '现规则 & ret5≤10%'),
    ('R1_zp08', 'R1（同 zp≥0.80）'),
    ('R1_rr2', 'R1 & rr_now<2'),
    ('R1_ret5', 'R1 & ret5≤10%'),
    ('R1_ret20lt20', 'R1 & ret20<20%'),
    ('R1_rr2_ret5', 'R1 & rr_now<2 & ret5≤10%'),
    ('R1_rr2_ret20lt20', 'R1 & rr_now<2 & ret20<20%'),
]
for u, nm in ((U1, 'U1：in_top10 & 三道过滤（P1 口径）'), (U2, 'U2：全候选三道过滤（P2/live 口径）')):
    rows = []
    for r, disp in key_rules:
        if r == 'R1_zp08':
            x = lk(u, 'inz_zp_0.8')
        elif r in ('R1_rr2', 'R1_ret5', 'R1_ret20lt20', 'R1_rr2_ret5', 'R1_rr2_ret20lt20'):
            x = lk(u, r)
        else:
            x = lk(u, r)
        rows.append({'规则': disp, 'n': int(x['f_n']), '胜率%': x['f_win'], '均值%': x['f_mean'], '中位%': x['f_median'],
                     'PF': x['f_pf'], 't': x['f_t'], '训练均值%': round(x['tr_mean'], 2), 'OOS均值%': round(x['oos_mean'], 2),
                     'OOS t': x['oos_t'], 'CAGR%': x['port_full_cagr'], 'MDD%': x['port_full_mdd'],
                     'Sharpe': x['port_full_sharpe'], 'Calmar': x['port_full_calmar']})
    A('**%s**' % nm)
    A('')
    A(md_table(pd.DataFrame(rows)))
    A('')
A('读表结论：')
A('- **收紧 gap / 收紧 zp 单独用**：在 U1 均值能抬到 1.5~1.74%，但笔数砍到 70~135，且 OOS 不一致（`now_zpge_0.9` OOS 1.15% 反而低于基准 1.62%；`now_gapge_0.25` OOS 1.36% 也低于基准 1.62%）；'
  'U2 的 `now_zpge_0.9` OOS 均值 0.004%（几乎归零）。**不推荐**。')
A('- **追强 over_buy**：`ob_0.5_1`/`ob_0.5_1.5` 在 U1 均值只有 0.196%/0.431%（t 0.48/1.19），并入现规则后 `cur_plus_ob_le1` 在 U1 把均值从 1.301 拖到 0.942、MDD 从 −29% 恶化到 −30%（`le2` 到 −58%）；'
  '虽然 U2 的组合 CAGR 因更多交易而升到 19.2/17.5%，但 P1 明确受损、OOS 均值下降 → **不推荐**。'
  '（注意 `ob_1_2` 单独在 U1 有 1.044%/t1.78，仍低于现规则，且 U2 单独只有 0.613%。）')
A('- **R1（zp≥0.8，不限 gap）**：两池均值、t、组合 CAGR/Sharpe/Calmar 全部改善，MDD 不恶化；这是唯一同时满足“改一处、两池同向、train/OOS 同向”的纯竞价条件。')
A('- **过滤**：`rr_now<2` 在 U1 把 t 从 3.18 提到 3.70、MDD 从 −29.12 降到 −15.53、Calmar 0.45→1.02；在 U2 把 CAGR 从 7.77 提到 14.09、Sharpe 0.62→1.06；'
  '`score≥85` 把两池均值提到 1.60/1.52 但笔数只剩 171/185（U1 的 CAGR 反而 10.62 低于 13.17）；'
  '`ret20∈[10,20)%` 单笔均值很高（2.18/1.28、胜率 59.4/51.4）但只剩 128/315 笔，U1 的 CAGR 降到 11.99。'
  '它们是“质量倾斜”不是“免费午餐”，需与 R1 组合看 §5。')
A('')

# ---------------- 3. 任务2
A('## 3. 任务 2：买入时点与限价单')
A('')
A('### 3.1 买入时点（同一卖出日 `buy_date+3` 收盘；除注明外）')
A('')
tmap = {
    'T+1_open': 'T+1 开盘（现）→ buy+3 收盘',
    'T+1_close': 'T+1 收盘 → buy+3 收盘',
    'T+2_open': 'T+2 开盘 → buy+3 收盘',
    'T+3_open': 'T+3 开盘 → buy+4 收盘',
    'T+1_close_hold5': 'T+1 收盘 → buy+5 收盘',
    'T+2_open_exit5': 'T+2 开盘 → buy+5 收盘',
}
for pool, nm in (('P1_305', 'P1（305 笔）'), ('P2_848', 'P2（848 笔）')):
    d = timing[timing.pool == pool].copy()
    d['买入时点'] = d['timing'].map(tmap)
    tab = pd.DataFrame({
        '买入时点': d['买入时点'], 'n': d['n'].astype(int), '胜率%': d['win'], '均值%': d['mean'], '中位%': d['median'],
        'PF': d['pf'], 't': d['t'], '组合CAGR%': d['port_cagr'], 'MDD%': d['port_mdd'], 'Sharpe': d['port_sharpe'],
        'Calmar': d['port_calmar'], '平均仓位%': d['port_avg_expo']})
    A('**%s**' % nm)
    A('')
    A(md_table(tab))
    A('')
A('- **T+1 开盘买是五个时点里最好的**，而且优势很大：P1 均值 1.301% vs 收盘 0.763% / T+2 开盘 0.849% / T+3 开盘 0.421%；P2 0.510% vs 0.216/0.302/0.131。'
  '组合层面同样：P1 的 CAGR 13.17% vs 6.88/9.38/3.84%，Sharpe 1.39 vs 0.90/1.09/0.44。')
A('- 解读：现规则选出的票在 T+1 开盘→收盘这段本身有正漂移；任何“等回踩/等确认”都会把这段让掉。'
  'T+1 收盘→buy+5 收盘（多拿 2 天）均值 1.046/0.349、Sharpe 1.12/0.36，也不如开盘 T+3。**结论：不改买入时点。**')
A('- 全部信号池也同向（`timing_results.csv` 的 U1all_357 / U2all_1645）：均值 T+1 开盘 1.166/0.789 → T+1 收盘 0.763/0.518 → T+2 开盘 0.850/0.597 → T+3 开盘 0.402/0.257。')
A('')
A('### 3.2 纯限价单（T+1 当日有效；`low ≤ limit` 成交；成交价 = min(open, limit)；未成交=不交易）')
A('')
A('说明：d 为 `limit = open×(1−d)`；`prev_close` 即 T 日收盘；`buy_lo` 为买区下沿；`buy_lo×1.01` 为“回踩到买区下沿附近”；'
  'GTC 行 = 限价挂到 T+1..T+2（按 `mae1/mae2` 累计最低价近似），**统一仍在 buy+3 收盘卖**（不按成交日偏移，仅为敏感性，非主口径）。'
  '“每信号期望”= 对全部原信号平均（未成交按 0 收益/不占资金）；“未成交机会成本”= 未成交票按开盘买的净均值（若当时买了能赚多少）。')
A('')
show_pol = ['limit_0.3%', 'limit_0.5%', 'limit_1.0%', 'limit_1.5%', 'limit_2.0%', 'limit_prev_close',
            'limit_buy_lo', 'limit_buy_lo*1.01', 'GTC_0.5%_T+1..T+2', 'GTC_1.0%_T+1..T+2', 'GTC_1.5%_T+1..T+2', 'GTC_2.0%_T+1..T+2']
for pool, nm in (('P1_305', 'P1（305 笔，基准净均值 1.301%）'), ('P2_848', 'P2（848 笔，基准净均值 0.510%）')):
    d = lim[(lim.pool == pool) & (lim.policy.isin(show_pol))].copy()
    tab = pd.DataFrame({
        '限价政策': d['policy'], '成交率%': d['fill_pct'], '成交n': d['filled_n'].astype(int),
        '成交均值%': d['filled_mean'], '成交胜率%': d['filled_win'], '成交PF': d['filled_pf'], '成交t': d['filled_t'],
        '每信号期望%': d['exp_per_signal'], '相对开盘差pp': d['diff_vs_open'],
        '未成交n': d['unfilled_n'].astype(int), '未成交机会成本%': d['unfilled_oc'],
        '组合CAGR%': d['port_cagr'], 'MDD%': d['port_mdd'], 'Sharpe': d['port_sharpe'], '平均仓位%': d['port_avg_expo']})
    A('**%s**' % nm)
    A('')
    A(md_table(tab))
    A('')
A('- **成交子集确实更赚钱**（P1：d=1% 成交 226 笔均值 1.617%、PF2.05、t3.36；d=2% 胜率 60.2% 均值 1.169%），因为“能买到折价”的票往往是先跌后涨的；'
  '但**未成交的票平均还能赚 +2.2%~+6.1%**，被放弃的赢家更多，导致**每信号期望大多低于直接开盘买**（P1 所有 d 都低 −0.07~−0.81pp；P2 除 d=0.5% 的 +0.016pp 噪声外也都低）。')
A('- **限价挂在 buy_lo 或 buy_lo×1.01 最差**：成交率只有 36.7%/68.2%，每信号期望 0.226%/0.926%（P1），P2 的 buy_lo 甚至只有 0.030%。'
  '“等回踩到买区下沿”在强势票上等不到，等到的多是弱势票。')
A('- 但注意组合层面：纯限价 d=0.5%~1% 的 **CAGR/Sharpe 反而比基准高**（P1 1% 限价 CAGR 14.59% vs 13.17%，Sharpe 1.64 vs 1.39，平均仓位从 14.6% 降到 11.3%；'
  'P2 1% 限价 CAGR 14.26% vs 7.77%，Sharpe 1.16 vs 0.62，平均仓位 31.8%→26.8%）；d=1.5% 在 P1 的 CAGR 已低于基准（11.31%）。'
  '在 5 槽、仓位受限的组合里，“少而精”比“每信号期望”更重要。'
  '这是在**资金/槽位约束下的次优解**，不是成交本身的 alpha；如果账户做不到严格成交（排队/滑点），优势会缩水。')
A('')
A('### 3.3 混合执行：挂 `open×(1−d)` 限价，收盘未成交按 T+1 收盘价买')
A('')
A('这是把“想低吸”与“不能漏票”合在一起：当天 9:25 看到开盘价后挂限价；若日低触及则按限价成交，否则收盘前以市价/收盘价买。'
  '卖出仍是 `buy_date+3` 收盘；组合按同一 `h=3` 引擎。下表为 d=0.5%/1.0% 的结果（“基准”是同一规则下 T+1 开盘直接买）。')
A('')
for u, nm in ((U1, 'U1：in_top10 & 三道过滤'), (U2, 'U2：全候选三道过滤')):
    d = hyb[(hyb.universe == u) & (hyb.d.astype(str).isin(['0.5', '1.0'])) & (hyb['rule'].isin(['base', 'R1_zp08', 'R1_rr2', 'R1_rr2_ret20lt20']))].copy()
    rn = {'base': '现规则', 'R1_zp08': 'R1', 'R1_rr2': 'R1 & rr_now<2', 'R1_rr2_ret20lt20': 'R1 & rr_now<2 & ret20<20%'}
    tab = pd.DataFrame({
        '规则': d['rule'].map(rn), 'd': d['d'].astype(str), '成交率%': d['fill_pct'], '均值%': d['mean'], 't': d['t'], 'PF': d['pf'],
        '基准均值%': d['base_mean'], '全段CAGR%': d['full_cagr'], 'MDD%': d['full_mdd'], 'Sharpe': d['full_sharpe'],
        '基准CAGR%': d['base_cagr'], '基准Sharpe': d['base_sharpe'], '训练均值%': d['train_mean'], 'OOS均值%': d['oos_mean'],
        '训练CAGR%': d['train_cagr'], 'OOS CAGR%': d['oos_cagr'], 'OOS Sharpe': d['oos_sharpe']})
    A('**%s**' % nm)
    A('')
    A(md_table(tab))
    A('')
A('- **d=1% 是最佳折中**（d=0.5% 也可，幅度小；d=1.5% 在 P1 均值回落到 1.306%、P2 0.596%；d=2% 已不如基准）。'
  'U1 现规则：成交率 74.1%（226/305），均值 1.301→1.378%（+0.077pp，t 3.18→3.51），CAGR 13.17→14.40%、Sharpe 1.39→1.55，但 MDD −29.12→−31.29%（略差）；'
  'U2 现规则：成交率 75.0%，均值 0.510→0.643%（+0.133pp，t 2.23→2.92），CAGR 7.77→13.55%、MDD −37.32→−29.65%、Sharpe 0.62→1.04。')
A('- 对 R1 / R1&rr2 / R1&rr2&ret20 都成立：例如 U1 的 R1&rr2&ret20 均值 1.614→**1.842%**（t 4.22→5.02，PF 1.98→2.30），CAGR 23.88→**27.54%**、MDD −15.87→−15.49%、Sharpe 2.06→**2.40**；'
  'U2 0.83→1.02%，CAGR 25.16→34.03%、Sharpe 1.60→2.13。d=0.5% 版本在所有行上也全为正。')
A('- 敏感性：把成交条件从 `low≤limit` 改成更保守的 `low<limit`（要求严格跌破限价才算成交），成交率与结果**完全不变**（价格很少恰好等于 open×0.99 这个非整数位）——即在日 K 层面这个近似不是靠“刚好触价”撑起来的。'
  '真正的风险是**队列/盘口**：实际盘中 `low≤limit` 只说明价格穿越过，未必成交。若要求更保守，可把 d 取 0.5%（成交率 88%，各池均值 +0.03~+0.10pp）。')
A('- 全部信号池同向（`limit_results.csv`）：混合 d=1% 把 U1all_357 的均值从 1.166% 提到 1.306%（+0.14pp）、U2all_1645 从 0.789% 提到 0.891%（+0.10pp）；纯限价的每信号期望同样低于开盘买。')
A('- 诚实提示：混合执行用到了“收盘未成交则按收盘买”，所以它没有减少信号，只是改变了“买不到折价时”的成交价（T+1 收盘，比开盘差）；'
  '好处来自 74~90% 的信号拿到了折价。如果某天收盘价买不到（涨停/停牌）或收盘竞价冲击大，需要人工兜底。')
A('')

# ---------------- 4. 任务3 风险过滤
A('## 4. 任务 3：风险/过滤条件（买入时可得）')
A('')
A('所有过滤只用 T 日收盘已知（`ret5`/`ret20`/`pct_chg`/`atr_pct`/`score`/`temp`/`vol_ratio`/`rr_now`）或 9:25 开盘可见（`gap`/`zone_pos`/`open_ma5`），无未来信息。'
  '`rr_now`、`ret20` 在实盘结论表/`features` 里已有（`rr_now` 列、`chg20`≡`ret20`，已逐行验证差 0）；`ret5` 需补算。')
A('')
A('### 4.1 固定现有名单上的单因子过滤（只筛不改名单；P1=305 笔、P2=848 笔）')
A('')
for pool, nm in (('P1_305', 'P1（305 笔，基准均值 1.301%，CAGR 13.17%，Sharpe 1.39）'), ('P2_848', 'P2（848 笔，基准均值 0.510%，CAGR 7.77%，Sharpe 0.62）')):
    d = fixed[fixed.pool == pool].copy()
    tab = pd.DataFrame({
        '过滤': d['filter'], 'n': d['n'].astype(int), '胜率%': d['win'], '均值%': d['mean'], '中位%': d['median'],
        'PF': d['pf'], 't': d['t'], '训练均值%': d['mean_train'], 'OOS均值%': d['mean_oos'],
        'CAGR%': d['port_cagr'], 'MDD%': d['port_mdd'], 'Sharpe': d['port_sharpe']})
    A('**%s**' % nm)
    A('')
    A(md_table(tab))
    A('')
A('注：这是“名单已经按现规则选出后，再加一道过滤跳过不合格的票”，与 §5 的“规则级重选（过滤后每天仍取 pick_rank 最前者）”略有不同，但方向一致。')
A('- **`rr_now<2` 最干净**：P1 只砍掉 10 笔（均值 −4.39% 的大亏单），均值 1.301→1.494%、PF 1.76→1.93、t 3.18→3.66、MDD −29.12→−15.53%；'
  'P2 砍 37 笔（均值 −2.88%），均值 0.510→0.665%、CAGR 7.77→14.76%、Sharpe 0.62→1.12。两池 train/OOS 都改善。被剔除票的中位 rr_now≈2.14、atr≈5.6%/4.9%、risk_pct≈7.9%/7.8%，'
  '是“高赔率+高波动+止损远”的异常尾部（见 §5.3 表）。')
A('- `ret5<=10%`：P1 255 笔 1.442%、P2 747 笔 0.626%，两池都升、但幅度小于 rr2；`ret5<=5%` 更强（P1 1.855% 但只剩 113 笔）。'
  '`ret20<20%`：P1 285 笔 1.472%、P2 823 笔 0.624%；`ret20∈[10,20)%` 单笔最肥（2.255%/1.659%）但笔数只剩 117/232。')
A('- `score≥85`：P1 171 笔 1.595%、P2 185 笔 1.523%（单笔提升最大之一），但 U1 的 CAGR 只有 10.62%（低于基准 13.17%）——适合“提质量”不适合“提规模”。'
  '`atr<=5%`：P1 1.489%、P2 0.668%，但对 P1 的 OOS 均值反而从 1.619 降到 1.309（train 好、OOS 差），**不算稳健**。'
  '`temp>=75`、`open_ma5<10`、`vol<4` 等只是小修小补；`pctchg<9.5` 在 P1/P2 都变差 → 不推荐。')
A('')
A('### 4.2 规则级过滤（过滤后仍每日取 pick_rank 第一只）')
A('')
A('下表在 `现规则` 和 `R1` 两种入场规则上叠加过滤，全部是规则级重选的真实结果（不是固定名单）。')
A('')
risk_rows = []
for u, nm in ((U1, 'U1：in_top10 & 三道过滤'), (U2, 'U2：全候选三道过滤')):
    for key, disp in [('base_rr2', '现规则 & rr_now<2'), ('base_ret5', '现规则 & ret5≤10%'),
                      ('base_ret20lt20', '现规则 & ret20<20%'), ('base_score85', '现规则 & score≥85'),
                      ('R1_rr2', 'R1 & rr_now<2'), ('R1_ret5', 'R1 & ret5≤10%'),
                      ('R1_ret20lt20', 'R1 & ret20<20%'), ('R1_rr2_ret5', 'R1 & rr_now<2 & ret5≤10%'),
                      ('R1_rr2_ret20lt20', 'R1 & rr_now<2 & ret20<20%')]:
        x = lk(u, key)
        risk_rows.append({'池': 'U1' if u == U1 else 'U2', '规则': disp, 'n': int(x['f_n']), '胜率%': x['f_win'],
                          '均值%': x['f_mean'], '中位%': x['f_median'], 'PF': x['f_pf'], 't': x['f_t'],
                          '训练均值%': round(x['tr_mean'], 2), 'OOS均值%': round(x['oos_mean'], 2), 'OOS t': x['oos_t'],
                          'CAGR%': x['port_full_cagr'], 'MDD%': x['port_full_mdd'], 'Sharpe': x['port_full_sharpe'],
                          'Calmar': x['port_full_calmar']})
A(md_table(pd.DataFrame(risk_rows)))
A('')
A('要点：')
A('- 在**不改竞价规则**的前提下，`现规则 & rr_now<2` 已经是一个明显更优的风险调整版本：P1 CAGR 13.17→15.77%、MDD −29.12→−15.53%、Sharpe 1.39→1.69、Calmar 0.45→1.02；'
  'P2 CAGR 7.77→14.09%、MDD −37.32→−26.78%、Sharpe 0.62→1.06。**这一条相对最稳健**（见 §5.4 bootstrap：两池 ΔSharpe 的 5% 分位都 >0）。')
A('- 叠加 R1 后，`R1 & rr_now<2 & ret20<20%` 是综合最优（U1 Sharpe 2.06 / Calmar 1.50；U2 Sharpe 1.60）；'
  '`R1 & rr_now<2 & ret5≤10%` 是回撤更小的稳健版（U1 MDD −16.44%、U2 −21.92%，Sharpe 1.87/1.58）。'
  '若只允许加一条过滤，选 `rr_now<2`；若可加两条，再在 `ret20<20%` 与 `ret5<=10%` 中按你更怕“追高回撤”（ret5）还是更怕“主升尾部”（ret20）二选一。')
A('')

# ---------------- 5. 稳健性
A('## 5. 最终候选的稳健性、敏感性与多重比较')
A('')
A('### 5.1 主要候选逐笔 + 组合（净费 0.127%，50/50、5 槽、T+3）')
A('')
for u, nm in ((U1, 'U1：in_top10 & 三道过滤（P1 口径）'), (U2, 'U2：全候选三道过滤（P2 / live 口径）')):
    rows = []
    for key, disp in [('base', '现规则 base'), ('R1_zp08', 'R1: zp≥0.8'), ('R1_rr2', 'R1 & rr_now<2'),
                      ('R1_ret5', 'R1 & ret5≤10%'), ('R1_ret20lt20', 'R1 & ret20<20%'),
                      ('R1_rr2_ret5', 'R1 & rr_now<2 & ret5≤10%'), ('R1_rr2_ret20lt20', 'R1 & rr_now<2 & ret20<20%'),
                      ('base_rr2', '现规则 & rr_now<2'), ('base_ret5', '现规则 & ret5≤10%'), ('base_ret20lt20', '现规则 & ret20<20%'),
                      ('base_score85', '现规则 & score≥85')]:
        s = srow(u, key)
        rows.append({'规则': disp, 'n': int(s['f_n']), '胜率%': s['f_win'], '均值%': s['f_mean'], '中位%': s['f_median'],
                     '均盈%': s['f_avgwin'], '均亏%': s['f_avgloss'], 'PL': s['f_pl'], 'PF': s['f_pf'], 't': s['f_t'],
                     '95%CI': '[%s, %s]' % (nf(s['f_ci_lo']), nf(s['f_ci_hi'])),
                     '训练n': int(s['tr_n']), '训练均值%': round(s['tr_mean'], 2), '训练t': s['tr_t'],
                     'OOS n': int(s['oos_n']), 'OOS均值%': round(s['oos_mean'], 2), 'OOS t': s['oos_t'],
                     'CAGR%': s['port_full_cagr'], 'MDD%': s['port_full_mdd'], 'Sharpe': s['port_full_sharpe'],
                     'Calmar': s['port_full_calmar'], '仓位%': s['port_full_avg_expo']})
    A('**%s**' % nm)
    A('')
    A(md_table(pd.DataFrame(rows)))
    A('')
A('注：95%CI 为按笔 bootstrap 2000 次的均值置信区间（未扣选择偏差）；组合列与逐笔列口径一致但组合里受 5 槽/现金约束，实际成交笔数可能略少于 n（完整数见 CSV）。')
A('')
A('### 5.2 分区间表现（每段独立起算；净费 0.127%）')
A('')
pdefs = [('2015–2019', 'p1519_', 'port_1519_'), ('2015–2021（train）', 'tr_', 'port_tr_'),
         ('2022–2026（OOS）', 'oos_', 'port_oos_'), ('2020–2026', 'p2026_', 'port_2026_'),
         ('2024–2026', 'p2426_', 'port_2426_'), ('2015–2026（full）', 'f_', 'port_full_')]
for u, un in ((U1, 'U1'), (U2, 'U2')):
    rows = []
    for key, disp in [('base', '现规则'), ('R1_zp08', 'R1'), ('R1_rr2', 'R1 & rr_now<2'), ('R1_rr2_ret20lt20', 'R1 & rr_now<2 & ret20<20%')]:
        s = srow(u, key)
        for pn, pre, ppre in pdefs:
            rows.append({'规则': disp, '区间': pn, 'n': int(s[pre + 'n']), '均值%': round(s[pre + 'mean'], 2), 't': s[pre + 't'],
                         'CAGR%': s[ppre + 'cagr'], 'MDD%': s[ppre + 'mdd'], 'Sharpe': s[ppre + 'sharpe'],
                         'Calmar': s[ppre + 'calmar']})
    A('**%s**' % ('U1：in_top10 & 三道过滤' if u == U1 else 'U2：全候选三道过滤'))
    A('')
    A(md_table(pd.DataFrame(rows)))
    A('')
A('- **没有哪个区间是靠单一年份撑起来的**：R1&rr2&ret20 在 U1 的 5 段均值 0.89/1.45/1.83/1.85/1.92%（全正），CAGR 6.76/17.83/32.08/38.15/36.75%；'
  'U2 均值 0.93/0.82/0.84/0.80/0.96%，CAGR 19.53/22.18/27.90/29.37/30.92%。'
  '2015–2019 是基准最难的时段（P1 基准均值 −0.18%、CAGR −4.02%）：R1 独自把它拉到 +0.17%（CAGR −0.01%），叠加 rr2/ret20 后到 0.53~0.89%、CAGR 3.43~6.76%；'
  'U2 基准 0.07%/CAGR −3.80% → R1 0.38%/4.89% → 叠加后 0.62~0.93%/8.11~19.53%。')
A('- 2024–2026 也全正（U1 基准 1.69%、R1 系 1.65~2.37%；U2 基准 0.90%、R1 系 0.96~1.26%），不是“只在老样本有效”。')
A('')
A('### 5.3 R1 相对现规则改了什么（集合差异）+ rr_now≥2 被剔除的票')
A('')
sd = setdiff.copy()
partmap = {'overlap': '两规则都买', 'base_only': '仅现规则买（被 R1 剔除）', 'R1_only': '仅 R1 买（新增）',
           'R1_only_gap_le0': '  └ 其中 gap≤0', 'R1_only_gap_gt0': '  └ 其中 gap>0'}
sd['部分'] = sd['universe'].map({U1: 'U1', U2: 'U2'}) + ' / ' + sd['part'].map(partmap)
sdt = pd.DataFrame({'分类': sd['部分'], 'n': sd['n'].astype(int), '胜率%': sd['win'], '均值%': sd['mean'], '中位%': sd['median'],
                    'PF': sd['pf'], 't': sd['t'], 'gap均值%': sd['gap_mean'].round(2), 'zp均值': sd['zp_mean'].round(2)})
A(md_table(sdt))
A('')
A('- U1：两规则重叠 274 笔（1.394%）；**现规则独有 31 笔只有 0.476%**（被 R1 剔除）；**R1 新增 124 笔均值 1.247%**（其中低开 121 笔 1.313%）。'
  'U2：重叠 654 笔 0.647%；**现规则独有 194 笔均值 0.050%**（几乎不赚钱，被 R1 剔除）；**R1 新增 348 笔均值 0.731%**（低开 328 笔 0.805%）。')
A('- 所以 R1 的收益不是来自“更会挑高开”，而是：**剔掉 zone_pos 0.5~0.8 的弱势格（U2 尤其明显），补进低开但仍在买区上沿的高质量票**。'
  '逻辑上可解释（低开不破位、仍在买区上沿=强承接），但阈值 0.8 是样本内观察到的拐点，需前瞻确认。')
A('')
ex = excl.copy()
ex['池/规则'] = ex['universe'].map({U1: 'U1', U2: 'U2'}) + ' / ' + ex['rule']
ext = pd.DataFrame({'池/规则': ex['池/规则'], '被剔除n': ex['n'].astype(int), '胜率%': ex['win'], '均值%': ex['mean'],
                    '中位%': ex['median'], 't': ex['t'], 'rr_now中位': ex['rr_med'], 'atr中位%': ex['atr_med'], 'risk_pct中位': ex['risk_med']})
A('**被 `rr_now>=2` 剔除的交易（它们就是过滤的“代价”）**')
A('')
A(md_table(ext))
A('')
A('- 这些票的 rr_now 中位 2.1、ATR 中位 4.7~5.6%、risk_pct 中位 7.5~7.9%——并不是“高赔率好机会”，而是止损很远、波动很大的异常尾部。'
  'U1 仅 8~10 笔却把均值从 1.35/1.30 拉到 1.49/1.50、MDD 从 −29% 拉到 −16%；U2 32~37 笔把均值从 0.68/0.51 拉到 0.77/0.65。'
  '**样本量很小、改善集中在少数大亏单上**，这是它最大的风险，宜作“软性风控”而非核心 alpha。')
A('')
A('### 5.4 组合级 block bootstrap（20 日 circular block，2000 次；规则 vs 同池现规则）')
A('')
for u, un in ((U1, 'U1：in_top10 & 三道过滤'), (U2, 'U2：全候选三道过滤')):
    d = boot[boot.universe == u].copy()
    tab = pd.DataFrame({
        '候选规则': d['rule'].tolist(), '基准CAGR%': d['base_cagr'].tolist(), '规则CAGR%': d['rule_cagr'].tolist(),
        'ΔCAGR pp': d['d_cagr'].tolist(),
        'ΔCAGR 5%~95%': ['[%.2f, %.2f]' % (lo, hi) for lo, hi in zip(d['d_cagr_lo'], d['d_cagr_hi'])],
        '基准Sharpe': d['base_sharpe'].tolist(), '规则Sharpe': d['rule_sharpe'].tolist(), 'ΔSharpe': d['d_sharpe'].tolist(),
        'ΔSharpe 5%~95%': ['[%.2f, %.2f]' % (lo, hi) for lo, hi in zip(d['d_sharpe_lo'], d['d_sharpe_hi'])],
        'P(ΔCAGR>0)': d['p_cagr_pos'].tolist(), 'P(ΔSharpe>0)': d['p_sharpe_pos'].tolist(), 'P(MDD改善)': d['p_mdd_better'].tolist()})
    A('**%s**' % un)
    A('')
    A(md_table(tab))
    A('')
A('- 在**固定规则**（不校正“我们试了 150+ 条”的选择偏差）的前提下：R1、R1&rr2、R1&ret20、R1&rr2&ret5、R1&rr2&ret20 的 ΔCAGR 5% 分位两池均 >0'
  '（U1 R1: 0.69pp；U2 R1: 5.57pp）；R1&ret5 的 U1 5% 分位略负（−0.61pp）。'
  'ΔSharpe 的 5% 分位：U1 的 R1 系在 −0.17~+0.08 之间（仅 R1&rr2&ret20 的 +0.08 与 base_rr2 的 +0.04 翻正）；U2 的 R1 系全为正（R1_zp08 +0.27 → R1&rr2&ret20 +0.37）。'
  '`base_rr2` 的 ΔSharpe 5% 分位两池都 >0（0.04/0.13），说明“rr_now<2”这一条相对最不像噪声。')
A('- 但**这不是对多重比较的校正**：我们是看着全样本结果挑出这些规则的。把这 2,000 次 bootstrap 当作“给定规则后的抽样不确定性”，不是“发现新规则的显著性”。')
A('')
A('### 5.5 费用 / 滑点敏感性（净均值% / CAGR% / Sharpe）')
A('')
for u, un in ((U1, 'U1：in_top10 & 三道过滤'), (U2, 'U2：全候选三道过滤')):
    d = sens[(sens.universe == u) & (sens.rule.isin(['base', 'R1_zp08', 'R1_rr2', 'R1_rr2_ret20lt20']))].copy()
    rn = {'base': '现规则', 'R1_zp08': 'R1', 'R1_rr2': 'R1 & rr_now<2', 'R1_rr2_ret20lt20': 'R1 & rr_now<2 & ret20<20%'}
    cn = {'fee0.127': '费0.127（基准）', 'fee0.127+slip0.10': '费0.127 + 滑点0.10', 'fee0.127+slip0.20': '费0.127 + 滑点0.20',
          'fee0.127+slip0.30': '费0.127 + 滑点0.30', 'fee0.2': '费0.200'}
    tab = pd.DataFrame({'规则': d['rule'].map(rn), '成本情形': d['cost'].map(cn),
                        '均值%': d['mean'], 't': d['t'], 'PF': d['pf'], 'CAGR%': d['cagr'], 'MDD%': d['mdd'],
                        'Sharpe': d['sharpe'], 'Calmar': d['calmar']})
    A('**%s**' % un)
    A('')
    A(md_table(tab))
    A('')
A('- 即使每笔再加 0.3pp 滑点（相当于“9:25 看到开盘后 9:30 市价追”的最坏情形），现规则均值仍有 1.00%/0.21%（CAGR 9.12% vs 13.17%，Sharpe 1.00 vs 1.39；U2 的 CAGR 已转负 −0.54%）；'
  'R1&rr2&ret20 仍有 1.31%/0.53%（U1 CAGR 18.79% vs 23.88%，Sharpe 1.67）——**方向的稳健性不依赖 0.1~0.3% 的滑点假设**，但 P2 现规则对滑点很敏感，这也是更应上 R1 系理由之一。'
  '费用从 0.127 提到 0.2（每笔多 0.073pp）对 R1 系的影响约 −0.07pp/笔；结论不变。')
A('')
A('### 5.6 全部信号口径（不限制“每日第一只”）')
A('')
as_rows = []
for u, un in ((U1, 'U1'), (U2, 'U2')):
    for key, disp in [('base', '现规则'), ('R1_zp08', 'R1'), ('R1_rr2_ret20lt20', 'R1 & rr_now<2 & ret20<20%'), ('R1_rr2_ret5', 'R1 & rr_now<2 & ret5≤10%')]:
        s = srow(u, key)
        ap = allport[(allport.universe == u) & (allport.rule == key)].iloc[0]
        as_rows.append({'池': un, '规则': disp, '全部信号n': int(s['a_n']), '胜率%': s['a_win'], '均值%': s['a_mean'],
                        '中位%': s['a_median'], 'PF': s['a_pf'], 't': s['a_t'],
                        '组合CAGR%': ap['port_cagr'], 'MDD%': ap['port_mdd'], 'Sharpe': ap['port_sharpe'],
                        'Calmar': ap['port_calmar'], '平均仓位%': ap['port_avg_expo']})
A(md_table(pd.DataFrame(as_rows)))
A('')
A('- 全部信号口径（同一 `buy_date` 可买多只、5 槽限制下按顺序吃）与“每日第一只”结论一致：R1 在 U1 全部信号均值 1.247% vs 1.166%（CAGR 19.48 vs 14.68）；'
  '在 U2 全部信号均值 0.758% 略低于基准 0.789%（但样本更多、组合 CAGR 24.16 vs 6.91%）；叠加 rr2&ret20 后 U1 1.461%/CAGR 22.70%、U2 0.849%/CAGR 27.96%。')
A('- 这说明 **R1 的价值主要在“提高参与率而不降质量”**（多出来的低开高位票质量与原有票相当）；单笔均值的提升要叠加 rr2/ret20 才明显。')
A('')

# ---------------- 6. 局限性
A('## 6. 执行现实性、前视与局限')
A('')
A('1. **“9:25 看到开盘价 → 按同一个开盘价成交”是执行前视。** 竞价成交价在 9:25 才确定，散户无法在 9:25 之后还以该价申报；'
  '实盘只能 9:30 后按市价/限价成交。我们的缓解：① §5.5 加了 0.1/0.2/0.3pp 的滑点敏感性；② §3.3 的混合限价 `open×0.99` 是 9:25 之后可执行的（用已公布的开盘价算限价 → 9:30 挂单），'
  '这既拿到折价又避免无条件追开盘。**建议先小仓验证混合限价；S2/S4 追加池显示其收益集中在 2022+（train 负），不能当无条件默认（ADDENDUM_S2.md §4）。**')
A('2. **没有历史 9:25 竞价量。** `vr` 在数据集中恒为 0.01（中性水位），live 用“今日竞价额/前日全天额”代理且有 `vr_ok=1%`、`vr_strong=1.5%` 两档；'
  '因此本报告**无法评估“竞价量能确认/放量追强”**这一维；`over_buy` 在回测里因为 vr=0.01 永远不能“追强”，live 的 `over_buy` 语义会不一样。用真实竞价量可能还有增量，也可能推翻部分结论。')
A('3. **日 K 近似与成交假设**：`b_low≤limit` 只说明价格触及，未考虑排队/盘口深度/滑点；一字涨停买不到、跌停卖不出、停牌等未剔除（`buy_tradable=True` 仅表示有 bar）；'
  '卖出用收盘价也假设可按收盘成交。这些都会让回测偏乐观。')
A('4. **生存者偏差**：股票池是当前仍在的 60/00 主板 1073 只（退市票不在），与现有回测一致；'
  '**`hi20_fresh` 差异**：回测 `tp1` 用旧口径，live 可能更低（不影响本报告的 r3 口径，但影响 live 的 tp1 触发/卖出）。')
A('5. **没有历史分时/逐笔**：无法回答“9:25 竞价量比阈值”“开盘后 5/15/30 分钟回踩买”“限价单排队”等更细的执行问题；这些需要后续上分钟级数据。')
A('6. **样本量与多重比较**：P1 只有 305 笔（OOS 143 笔）；很多子桶只有几十笔；共试了 153 个具名规则/过滤、6 个买入时点、12 个限价政策。'
  '我们已用 train/OOS、分区间、逐年、bootstrap、两池交叉验证来降低“单桶最优”的风险，但**没有做严格的多重比较校正（如 White reality check / Bonferroni on 153）**。'
  '按 Bonferroni（α=0.05/153）需要 |t|>3.4 左右；本文最强候选的 OOS t 也只有 2.94（U1）/2.37（U2），单看显著性并不够。')
A('7. **P1 与 P2 是不同的选股顺序**：P1 是 `in_top10` 之后才过滤 F/竞价再取第一；P2 是 F 之后取第一再竞价。'
  '两者的最优阈值不完全一样（例如 zp=0.9 只在 U1 好，U2 的 OOS 归零）；本文选择一条两池都 work 的折中 R1，本身也是一种“看全样本”的决策。')
A('8. **没有交易成本之外的冲击成本/税差**：费用统一 0.127pp；若未来印花税/佣金调低或提高，绝对收益会平移（结论方向不变）。')
A('')

# ---------------- 7. 推荐 & 落点
A('## 7. 明确推荐与落点')
A('')
A('### 7.1 推荐（按优先级）')
A('')
A('| 优先级 | 改动 | 证据 | 建议 |')
A('|---|---|---|---|')
A('| P0（默认不变） | 保留现竞价规则 `in_buy_zone & gap>0 & zone_pos≥0.5` | P1 1.301%/t3.18/CAGR13.17%；P2 0.510%/t2.23 | 在有前瞻验证前**作为默认生产规则**；它仍是有效的“竞价确认”，不要退回到无竞价。 |')
A('| P1（纯竞价条件，优先测试） | **R1：`in_buy_zone & zone_pos≥0.8`（不限 gap 正负）**；在严筛选池仅保留 gap>0 版的 zp≥0.8（b） | P1 398 笔 1.348%/t3.56/CAGR19.72%/Sharpe1.65；P2 1,002 笔 0.676%/t2.96/CAGR23.53%/Sharpe1.44；train/OOS 两池同向。**追加：S2/S4 上 R1 降均值/Sharpe（只 CAGR 升），b 才基本中性偏好（ADDENDUM_S2）** | 建议**纸面/小仓位 A-B 并行**，跟踪 1–2 个月再替换现规则；若最终采用 S2/S4 类严筛选池，用 b（保留 gap>0）而不是 R1。 |')
A('| P1（风控过滤，可与 R1 独立） | **`rr_now<2`**；进阶 `ret20<20%`（=live `chg20<20`）或 `ret5≤10%` | `base & rr_now<2`：P1 CAGR15.77%/MDD−15.53%/Sharpe1.69；P2 CAGR14.09%/MDD−26.78%/Sharpe1.06；block bootstrap ΔSharpe 5% 分位两池 >0 | **建议作为风控层先行**（比 R1 更稳、几乎不损失笔数）；`ret20<20`/`ret5≤10` 作为可选第二层，**不要同时堆太多**。 |')
A('| P2（执行层，小仓验证） | 9:25 后挂 `open×0.99` 当日限价；收盘未成交按收盘价买 | §3.3：P1 均值 +0.077pp / P2 +0.133pp；最优组合 +0.23/+0.19pp；组合 CAGR/Sharpe 提升。**但 S2/S4 追加池：full 仅 +0.02/+0.01pp，train 为负、OOS 为正** | **降级为小仓 A/B**；需确认能下“当日有效限价”和收盘单；保留 0.5% 更保守备选；不要立即全量替换默认执行。 |')
A('| P3（研究，暂不落地） | T+1 收盘 / T+2 开盘 / T+3 开盘买；纯限价默认；gaps 0.5~2% 追强；zp<0.5 低吸；gap 阈值收紧；score≥85 单独用；temp≥75 单独用 | 见 §2/§3/§4 | **不推荐**；详见各节。 |')
A('')
A('### 7.2 如果要落地 R1 + 风控：具体改法（只建议，未改生产代码）')
A('')
A('**(1) 口径统一**')
A('- `backtest_auction._auction_verdict(c, date)`（`backtest_auction.py` L226-262）是回测口径；`auction.check_auction`（`auction.py` L140-325）是 live。两者都经由 `signals.price_verdict`（`signals.py` L58-163）。')
A('- 当前 `price_verdict` 的 `strong = pct > 0 and zp >= 0.5`（`signals.py` L121）同时被竞价确认、盘中重估/重筛共用。**不要直接改 `strong` 的默认语义**（会影响盘中 10am 等策略）；'
  '建议加一个仅竞价入口启用的参数，例如 `price_verdict(..., strong_zp=0.5, strong_need_up=True)`，让 `auction.check_auction` 与 `backtest_auction._auction_verdict` 传 `strong_zp=0.8, strong_need_up=False`。')
A('- 对应的 live 变更点在 `auction.py` L252-259：`r = signals.price_verdict(c[\'level\'], px, c[\'buy_lo\'], c[\'buy_hi\'], ...)`；'
  '传参后 `zone_light`→`谨慎出手`、`zone_full`→`出手` 的映射不变。**注意 live 的 `zone_heavy_down` 分支（`signals.py` L146-148：`pct<=0 and vr>=vr_strong → 观望`）**：'
  '在真实竞价量（vr 可能 ≥1.5%）下，低开高位的票可能被这条拦掉；回测 vr=0.01 永远不触发。要落地 R1，必须在“竞价专用”分支里豁免这一条（或把 `strong_need_up=False` 时的 `strong` 判断放在 `zone_heavy_down` 之前）。')
A('- live 的 `_over`（过热）、`_temp<50` 降档、`_idx` 实时大盘修正（`auction.py` L261-272）都在映射之后生效；它们会让 live 与日 K 回测有差异（尤其低开票若当天大盘弱会被改成观望）。上线前应做 1–2 周 live-vs-backtest 对账。')
A('- `check_auction` 里 `over_buy` 追强仍只认 `满仓猛干+涨+vr≥vr_strong`（L242-243, `signals.py` L108-116）；本报告不建议放开。')
A('')
A('**(2) 风险过滤的实现位置**')
A('- `rr_now<2`：`conclusions` 表已有 `rr_now` 列（`quantdb.py` 的 `conclusions` DDL 有 `rr_now REAL`）；`backtest_auction._signal_on` 返回的 dict 已有 `rr_now`（L221-224），`_auction_verdict` 可直接用；'
  '`auction.check_auction` 里用 `c.get(\'rr_now\')`。在 `_auction_verdict` 返回 `verdict` 前加 `if c.get(\'rr_now\') is not None and c[\'rr_now\'] >= 2: verdict = \'观望\'`（并考虑在 `tag` 上加标记如 `rr_high` 便于对账）。')
A('- `ret20<20%`：在 `conclusions.features` 的 JSON 里是 `chg20`（`engine.compute_features` 返回 `chg20`，与数据集 `ret20` 逐行完全相等）。'
  '`auction.check_auction` 用 `_features(c).get(\'chg20\')`；回测 `_auction_verdict` 需在 `_signal_on` 的返回 dict 里补 `chg20=fr.get(\'chg20\')`（当前未含）。')
A('- `ret5<=10%`：live `compute_features` 目前**没有** ret5；需在 `engine.compute_features` 的返回里新增 `ret5 = round((close/_f(df[\'close\'].iloc[-6],0)-1)*100,2)`（与数据集 `ret5` 同口径：5 日涨幅%），或直接用 kline 计算；回测从 `fr[\'ret5\']` 取。')
A('- 若把过滤放更前（`_signal_on` 生成信号时就不产生），会更干净（不浪费 top10 名额）——但这会改变候选池/排名，属于 selection 团队的 T 日过滤范围；本报告只在“竞价确认层跳过”的口径下验证过（规则级每日第一只的逻辑等价于：过滤后仍取原 pick_rank 顺序最前者）。')
A('')
A('**(3) 回测/研究脚本的同步点**')
A('- `backtest_auction.py`：`_auction_verdict`（L226-262）→ 改 `price_verdict` 调用参数或返回判定；`AuctionBacktester.run`（L282-310）不用改；'
  '`backtest_auction_2015_trades.csv`（3881 笔）及 `research_opt/data/candidates.csv.gz` 的 `tag/auction_verdict` 是在旧规则下算的，**新规则需重跑**（或直接用本目录的 `cache_derived.pkl` 派生列：`inzone & zone_pos>=0.8`）。')
A('- `v3_long_eval.py` L69-72 的三道过滤和 `rk` 是旧顺序；若要评估新规则，建议按本报告 `common.py`/`run_rules.py` 的规则级选择（universe & rule → groupby buy_date head(1)）重算，而不是在旧 357/305 名单上套过滤。')
A('- 历史对账：`reconcile_summary.json` 的 3881 / 357 / 305 不受影响（旧规则）；新规则下应为：U1=`in_top10&F` 中规则 R1 每日第一 398 笔（399 行，1 个 r3 缺失）；U2=`F` 中 R1 每日第一 1,002 笔（1,003 行，1 个 r3 缺失）。')
A('')
A('**(4) 不建议做的事**')
A('- 不要因为 `gap∈(0.5,2]` 在 U2 的全部信号表里好看就放开 over_buy：U1 的规则级结果直接变差（均值 1.30→0.92~0.94，MDD 到 −56% 以下），且 live 的 over_buy 需 `满仓+vr≥1.5×`，回测无法验证真实竞价量。')
A('- 不要用“收盘买/次日再买”去等回踩：等到的均值更低（§3.1）。')
A('- 不要把纯限价当默认：每信号期望下降；若要限价，用混合执行（§3.3）。')
A('- 不要把 `score≥85`、`temp≥75` 这类“过滤后只剩 100~250 笔”的规则单独当主策略：质量高但资金利用率低，U1 的 CAGR 反而低于现规则。')
A('')

# ---------------- 8. 附录
A('## 8. 文件清单与复现')
A('')
A('| 文件 | 内容 |')
A('|---|---|')
A('| `common.py` | 数据加载/派生（规则掩码、替代买入时点、限价收益）、逐笔统计、组合引擎（复刻 eval_lib/v3_long_eval） |')
A('| `run_rules.py` → `rules_results.csv` | 114 个规则 × 3 池：逐笔/分期/组合/全部信号/逐年/bootstrap CI |')
A('| `run_rules2.py` → `rules2_results.csv`, `rules2_yearly.csv` | zone_pos 阈值曲线、zone0.8+过滤组合、分年度 |')
A('| `run_limits.py` → `timing_results.csv`, `limit_results.csv` | 6 种买入时点；12 种纯限价 + 5 种混合限价 × 6 个池 |')
A('| `run_pools.py` → `pools_summary.csv`, `all_signals_portfolio.csv` | 14 个基准池总览；全部信号口径组合 |')
A('| `finalist_analysis.py` → `finalists_summary.csv`, `finalists_yearly.csv`, `finalists_sensitivity.csv`, `finalists_setdiff.csv`, `finalists_fixedname.csv`, `finalists_excluded_rr2.csv`, `finalists_hybrid.csv`, `finalists_bootstrap.csv` | 终选规则全套稳健性 |')
A('| `make_report.py` → `REPORT.md` | 本报告 |')
A('| `key_findings.json` | 机读版关键数字（基准/R1/组合/执行/落点），供主代理汇总 |')
A('| `cache_base.pkl`, `cache_derived.pkl`, `calendar.json` | 运行后自动生成的派生缓存（`common.load()`；交付时已删除大缓存以省空间，重跑自动重建约 515 MB） |')
A('')
A('```powershell')
A('cd C:\\QuantDesk')
A('C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\entry\\run_rules.py')
A('C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\entry\\run_rules2.py')
A('C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\entry\\run_limits.py')
A('C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\entry\\run_pools.py')
A('C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\entry\\finalist_analysis.py')
A('C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\entry\\make_report.py')
A('```')
A('')
A('数据读取与现有口径一致：`candidates.csv.gz` 的 `code` 为 6 位字符串；`in_top10`/`F`/`ap` 布尔；`r_h` 毛收益、`FEE=0.127` 为百分点/笔。'
  '本目录脚本只读 `research_opt/data` 与 `data/quant.db`，只写 `research_opt/entry/`。')
A('')

out = '\n'.join(P) + '\n'
with open(os.path.join(HERE, 'REPORT.md'), 'w', encoding='utf-8', newline='\n') as f:
    f.write(out)
print('REPORT.md written, chars=%d lines=%d' % (len(out), out.count('\n')))
