# QuantDesk v4.0 第二次审计报告（2026-12-16）

> 审计对象：`D:\BaiduNetdiskDownload\QuantDesk`（v4.0 发布快照；另以 `C:\QuantDesk\data\quant.db` 的只读副本作历史数据）。本报告所有结论均可用 `C:\AI\qd_audit\` 下脚本复现；6 个独立子代理报告见 `docs/audit_round2/` 与 `C:\AI\qd_audit\reports\`。

## 0. 一页结论

**v4.0 的「+106.0% / 胜率 81.7% / 回撤 -12.0% / 每笔 +3.99%」可以复现，但它是含现金-槽位前视的旧模拟器结果，不能作为生产镜像或达标证据。** 用现实时间顺序（开盘跳空止损 → 开盘买入 → 盘中卖存量）重放后，定稿 C 变成 **211 笔 / +75.1% / 年化 4.81% / 回撤 -15.66% / 胜率 79.6% / 盈亏比 0.44 / PF 1.70**；即使按当前权益 20/10 复利，也只有 **+99.5% / 年化 5.96% / 回撤 -27.62%**。

**更严重的是升级路径**：`quantdb.py:429` 的迁移 SQL `IN ('0.9',)` 在 Python 自带 SQLite 3.45.1 下是语法错误，被 `except: pass` 吞掉，导致旧 v3 库只迁了前 3 个阈值，`thr_light_rr=0.9 / pos_full_pct=100 / pos_light_pct=50 / screen_big_day_min=5` 原封不动；旧的「20 日内 ≥5% 大阳」硬过滤继续生效，v4 的反转主榜在升级后不是文档描述的策略。默认 `screen_top_n` 仍是 10 而非回测的 5。

### 0.1 用户及格线对照

| 维度 | 用户要求 | v4.0 复算（发布口径/现实口径） | 判定 | v4.1 研究候选 B（2015–2026 全样本内） | 说明 |
|---|---|---|---|---|---|
| 因子 IC | \|IC\|≥0.03、IC 胜率>50%、ICIR>0.5 | v4_score 日频 ICIR 0.056/0.119/0.110/0.130；\|IC\| 0.011~0.023；胜率 52.4~54.0% | **不达标**（日频 ICIR 口径） | 未改评分；见 §5 | 年化 ICIR 口径下 v4_score 可>0.5 但 \|IC\| 仍<0.03；全样本 72 组中日频 0/72 全过 |
| 策略收益形态 | 胜率 50–60%、盈亏比≥1.5、PF≥1.3 | 胜率 81.7%/79.6%；盈亏比 0.44；PF 1.98/1.70 | **仅 PF 达标** | 122 笔，胜率 56.6%，盈亏比 1.94，PF 2.49 | 候选为全样本内结果；严格 walk-forward 年化仅 4.64% |
| 指增 | 超额月胜率≥65%、IR>0.7 | 发布口径 51.4% / IR 0.186；现实口径 48.6% / IR 0.116 | **不达标** | 无稳健候选 | 唯一双过 65%/0.7 的是当前市值前 100 等权（前视代理 70.6%/1.70），不可信 |
| 绝对收益 | 长期年化 10% | 6.25%（orig 固定）/ 4.81%（real 固定）/ 5.96%（real 复利） | **不达标** | 全样本 10.39%（fixed 30/15）；2020–2026 新资金 12.1%，续跑 8.44%，严格 WF 4.64% | 只能算「样本内临界达标、OOS 未确认」 |

**结论：v4.0 不满足用户提出的任何一条完整及格线（策略仅 PF 单项过线）。v4.1 研究候选 B 在全样本内四项全过，但 OOS、样本外年化与置信区间都不支持宣传为「已稳健达到年化 10%」。本报告建议把 B 定位为「待模拟盘/影子期验证的研究候选」，不要按年重选参数。**

## 1. 审计方法与参与方

- 6 个并行子代理 + lead 独立交叉验证：`code-audit`（代码与集成）、`backtest-audit`（回测/口径/前视）、`factor-ic`（因子 IC）、`strategy-research`（出场/仓位/稳健性）、`index-enhance`（指增/绝对收益）、`data-audit`（数据与样本偏差）。
- 全部源码只读审计；测试与回测在 `C:\AI\qd_audit\` 复制/缓存上进行，原始 `D:\BaiduNetdiskDownload\QuantDesk` 未被改写（host 沙箱拒绝写 D）；v4.1 修复落在工作副本 `C:\AI\qd_audit\QuantDesk`。
- 独立复现链：原 `research/qd_sim.py`（orig）→ lead `lead/sim2.py`（real）→ `backtest_audit/02_independent_sim.py`（不 import qd_sim 重写）→ `strategy_research/sr_sim.py`（第三套）。四套对基线 orig 逐笔一致，对 real 的主要指标一致：fixed real 211 笔 / +75.1% / 胜 79.6% / PF 1.70 / CAGR 4.81% / MDD -15.66%。
- 数据：`C:\AI\qd_audit\data\quant.db`（`C:\QuantDesk\data\quant.db` 只读副本，515 MB）；信号/价格缓存 `research/cache/`（截至 2026-12-09）；HS300 来自 `emo_daily.hs300`（2015-01-05~2026-12-14）。
- 6 份子报告：`01_code_audit.md`、`02_backtest_audit.md`、`03_factor_ic.md`、`04_strategy_research.md`、`05_index_enhance.md`、`06_data_audit.md`。

## 2. 阻断/高优先发现

### 2.1 【阻断·回测】qd_sim 把盘中卖出的钱和槽位，提前用于当天开盘买入

`research/qd_sim.simulate()` 的循环是：① 用今天 high/low 判定全部持仓止盈/止损；② 用卖出后的现金和 slots 以今天开盘价买昨天信号；③ 收盘估值。09:30 开盘时不可能已知道某只持仓盘中会打止损/止盈。

| 口径 | 笔数 | 总收益 | CAGR | MDD | 胜率 | 均盈/均亏 | 盈亏比 | PF | 每笔 |
|---|---:|---:|---:|---:|---:|---|---:|---:|---:|
| orig fixed（发布口径，含前视） | 218 | +106.0% | 6.25% | -11.98% | 81.7% | +9.89% / -22.26% | 0.44 | 1.98 | +3.99% |
| **real fixed（诚实主口径）** | **211** | **+75.1%** | **4.81%** | **-15.66%** | **79.6%** | **+9.68% / -22.25%** | **0.44** | **1.70** | **+3.17%** |
| real equity（按当前权益 20/10 复利） | 211 | +99.5% | 5.96% | -27.62% | 79.6% | +9.68% / -22.25% | 0.44 | 1.70 | +3.17% |
| orig equity（含前视+复利，仅对照） | 218 | +174.9% | 8.85% | -17.83% | 81.7% | +9.89% / -22.26% | 0.44 | 1.98 | +3.99% |

- orig 的 218 笔中 **45 笔（20.6%）** 的买入日当天，另有一只存量持仓在盘中触发止损/止盈；这 45 笔合计 +170,445 元、平均 +2.79%。没有一笔由「开盘跳空止损」现金资助——全部来自盘中卖出前视。orig∩real 仅 172 笔相同，orig 独有 46 笔、real 独有 39 笔；两者 pnl 总额差 308,315 元，等于 1,051,765 − 743,451。
- 发布口径的稳定项（bootstrap 5000 次、邻域网格、walk-forward 180 笔、topn 表）全部建立在 orig 218 笔上，因此都继承了该缺陷，不能作为稳健性证据。
- real 不是过严：real fixed 的买入当日 low≤止损 0 笔；当日 high≥止盈 4 笔（按当日止盈成交后 +72.1%）；开盘跌停止损 0 笔；双向触发 0 笔；停牌仅 4 bar/1 笔。滑点 0.1%/0.2%/0.5% 单边 → +70.1%/+65.1%/+49.7%；费用×3 → +69.1%。未计滑点、冲击成本和停牌机会成本，真实结果只会更差。
- 发布口径「负年合计 -2.0%」其实是三个负年百分比直接相加；real fixed 为 -0.52-5.18-9.16 = **-14.86%**，最差年 **-9.16%**，2022 年回撤区间 2022-01-18→2022-04-26，2023-02-09 才修复。

### 2.2 【阻断·升级】v4 迁移 SQL 语法错误，旧库半数关键设置没迁

`quantdb.py:425-434` 的 v4 迁移块在 SQLite 3.45.1 下执行到 `UPDATE settings SET value='0.25' WHERE key='thr_light_rr' AND value IN ('0.9',)` 报 `near ")": syntax error`，被外层 `except Exception: pass` 吞掉；后续 `pos_full_pct / pos_light_pct / screen_big_day_min` 三条 UPDATE 从未运行。用真实线上 v3 settings 回放：

| 键 | 线上 v3 | 迁移后实际 | 文档期望 |
|---|---:|---:|---:|
| thr_full_score | 82 | 25 ✅ | 25 |
| thr_light_score | 60 | 15 ✅ | 15 |
| thr_full_rr | 1.4 | 0.30 ✅ | 0.30 |
| thr_light_rr | 0.9 | **0.9 ❌** | 0.25 |
| pos_full_pct | 100 | **100 ❌** | 20（v4.0） |
| pos_light_pct | 50 | **50 ❌** | 10（v4.0） |
| screen_big_day_min | 5 | **5 ❌** | 0 |
| screen_top_n | 10 | **10 ❌** | 5 |

影响最大的是 `screen_big_day_min=5` 继续生效：`screener.py:217-224` 仍要求「20 日内 ≥5% 大阳」，与超跌反转方向冲突。用 B0 近似回测（保留 big_day_20 或 pct_chg≤-5）：**153 笔 / +61.4% / -22.5% / 胜 79.7% / 每笔 +3.55%**，而不是 C 的 218/+106.0%/-12.0%。此外每次新进程都会重跑 `_migrate`：手工把 `thr_full_score` 设回 82/80/85 会在重启被改回 25；`pos_full_pct=50` 也会被 `IN ('100','50')` 误改（本报告 v4.1 已修）。

### 2.3 【高】默认 top_n=10，与回测/文档的 5 不一致

`quantdb.py:110 DEFAULT_SETTINGS['screen_top_n']='10'`，`_migrate` 无迁移；线上 v3 本来就是 10。文档 RELEASE:121/CHANGELOG:239 写「5（默认）/TOP N=5」。复算：top5 orig fixed 218/+106.0%/-12.0%/胜81.7%/每笔+3.99%；**top10 orig fixed 370/+151.3%/-22.0%/胜80.0%/每笔+3.52%**；**top10 real fixed 350/+123.4%/-24.2%/胜79.1%/PF1.68**；top10 real equity +205.4%/-29.4%/CAGR 约 9.8%。生产默认每天推 10 只且回撤约翻倍，不是定稿 C 的镜像。

### 2.4 【高】「12 年 1033 只」的数据基础严重不成立：2015–2024 只有 453 只长历史，2025-04 才补齐

- kline 里 60/00 共 3193 个代码，**全部仍在当前 spot（退市/被合并 0 只）**；其中当前 ST/退 141 只全部是 2025 年才开始有数据；长历史 453 只里 **0 只当前 ST**。
- **2025-04 之前只有 453 只 60/00 有 K 线**（2015 年末 339→2024 年末 453）；1033 池里只有 370 只有长历史，663 只 2025-04 才起。B0 的 648 个有信号代码中 316 只（48.8%）从 2025 才开始有数据。2015–2024 实际每年入池 308–370 只，不是 1033 只。
- 当前 `float_mv≥100亿` 是 2026-12 快照；用当前流通股本×当日未复权价近似时点市值，2254 个信号中 **233 个（10.3%）** 当时 <100 亿（2020 年 30.6%）；2025 年末全市场约 1266 只 ≥100 亿，当前池只覆盖 987 只，同时池内 44 只当时 <100 亿。
- 替代池同规则回测：U0 定稿池 **+106.0%/218/胜81.7%/-12.0%**；全部 60/00（含当前 ST）**+74.9%/228/胜77.6%/-15.6%**；非 ST 全部 60/00 +79.6%；近似时点市值池 +90.9%/-15.0%；长历史 453 只 +93.5%；池∩长历史 370 只 +117.2%。当前 100 亿池贡献约 26–31pp 总收益与 3.6pp 回撤改善。且无退市股数据，真实幸存者偏差只会更大。
- HS300：emo_daily 与 kline 交易日完全对齐，2016–2025 年度与真实沪深300一致；bench_daily 只是 2024-06 起的同序列副本（无独立信息）。2015-01-05→2026-12-14 价格指数仅 +9.8%（CAGR 0.78%），策略高收益有相当部分来自这个特殊窗口与 30–40% 仓位的现金拖累。
- 复权/涨跌停/停牌：close 为前复权、amount 为未复权均价；池内 2015+ 原始行因 close<2 / >200 / \|ret\|≥9.75 被前筛删 3.73%；T+1 全部有 bar，开盘涨停 0 个、一字板 0 个，涨停过滤在本样本是空过滤器；gap>2% 只跳过 52/2005（2.6%）。但 153/1033 只当前非 ST 股历史上有 ≥10 次收在 5% 涨跌停价 → 当前非 ST ≠ 历史非 ST，9.75% 阈值对历史 ST 期失效。
- **时点风险**：emo_daily 为盘后数据，研究把 T 日 temp/zbr 用于 T 日收盘信号；若生产在盘中/盘前用上一交易日 emo 跑主榜，2005 个信号中 **1143 个（57.0%）** 在 T-1 不满足 regime。必须固定「T 日盘后 emo 更新后再跑批」；否则是前视。

### 2.5 【高】regime 阈值未贯通、LLM 早于 regime 注入、缺失时 fail-open

1. **settings 只贯通一半**：`screener._regime` 读 `regime_temp_min/zbr_min`，但 `engine.is_overheat/_regime_bad/regime_ok/final_level/apply_temp_cap` 用模块常量，`full_gates` 读静态 `DEFAULT_SETTINGS`。实测临时库把 regime_temp_min 设为 60、temp=57：`screener._regime` 拒绝，但 `allowed_bands=85~100`、`is_overheat=False`、`full_gates=True`、`final_level=满仓猛干`、`apply_temp_cap=满仓猛干`。
2. **注入时序反了**：`app.score_and_level` 在 L156-172 先调 `basalt_brain.analyze` / 公式兜底，L185-197 才注入 `market_temp/zbr`；`_fmt_features`、`_clean`、`formula_view` 内的 `allowed_bands/resonance` 全在无 regime 状态下算，prompt 会告诉模型「机器档位 85~100、风险/环境项无」；与 CHANGELOG「regime 前置注入」相反。
3. **缺失 fail-open**：`allowed_bands` / `final_level` / `apply_temp_cap` 在 temp 或 zbr 为 None 时曾放行（实测 base 无 regime → band 85~100、final_level=满仓猛干、guard 满仓）；同刻 `screener._regime` 异常却返回不通过。`score_and_level` 在 `market_temp.compute` 异常时正是置 None 后继续。

### 2.6 【高】因子 IC：v4 评分没有达到用户门槛，在候选池内也没有排序力

- 口径：1033 池、T=1,161,057、2015-01-05~2026-12-09；主口径 forward = `close[t+h]/open[t+1]-1`（T+1 开盘买、可成交），h=1/5/10/20；逐日横截面 Spearman；IC 胜率 = 定向后 IC>0 占比；ICIR日 = mean/std(ddof=1)，ICIR年 = 日×√252；另给 NW t。
- **v4_score 全样本**：mean IC = 0.011 / 0.022 / 0.020 / 0.023；胜率 53.0 / 54.0 / 53.6 / 52.4%；**ICIR日 = 0.056 / 0.119 / 0.110 / 0.130**。按日频 ICIR>0.5：**全不达标**；按年化 ICIR：0.89/1.88/1.75/2.07 可>0.5，但 \|IC\| 全<0.03，仍不达标；只有 OOS h=20 单格（0.032 / 54.8% / 年化2.77）过，IS h=20 仅 0.015/50.0%/1.35，不稳健。
- 18 因子×4 期限 = 72 组：日频口径 **0/72 通过**；年化口径 8/72 通过 = dev60(h5/10/20)、lamt20(h10/20)、atr_pct(h10/20)、chg20(h20)，**没有一个是 v4 四维**。NW 校正后仅 dev60 与 lamt20 过 Bonferroni。
- **v4 四维全部不过**：d_pos 最好（h5 IC 0.021、年化1.66）；d_vol/vol_ratio 无效（h10/h20 反向 -0.003/-0.006）；d_trend≈d_mom 近似重复；rsi6 h1 仅 0.017。
- **候选池内 score 没有排序力**：all h5 IC 0.023；nhit≥2 内 -0.002；nhit==3 内 0.007；nhit≥2&regime 内 -0.013；再加 score≥25 为 -0.000。全样本弱 IC 只是区分低 nhit；在已经过反转/regime 过滤后，按 score 排序没有信息。
- 口径陷阱：c2c 口径 v4_score h1 IC 0.038/年化3.06 看似过线，但多出的全是 T+1 开盘跳空，open 买入拿不到；IC 自相关 h5/10/20=0.70/0.81/0.86，年化 ICIR 对重叠 h 还应 ÷√h。项目 `analysis.py` 的 IC 只对 ledger T1 已成交记录（min_n=5、pstdev、不年化）算；DB 仅 160 条、只到 v3.0，没有 v4 IC 可核。

### 2.7 【高】指增与绝对收益：v4 均远不达标，暂无稳健诚实候选

- v4 baseline topn5：orig fixed 超额月胜率 51.4%（74/144）、IR 0.186、CAGR 6.25%、MDD -12.0%、平均暴露 17.1%；real fixed 48.6%、IR 0.116、CAGR 4.81%、MDD -15.7%；real equity 52.1%、IR 0.187、CAGR 5.96%、MDD -27.6%。topn10 orig 52.8%/IR 0.294/CAGR 8.03%；real equity 54.2%/IR 0.382/CAGR 9.81%。**全部不达标。**
- 指增候选（143 个月，次日开盘调仓+佣金/印花/0.05%滑点/涨跌停/停牌）：**唯一明确双过 65%/0.7 的是当前 float_mv 前 100 等权（70.6%、IR 1.70、年化15.3%）——纯前视，不可信。** 候选「成交额前150池内低波 top50」含成本刚好压线（65.7%、IR 0.703、CAGR 7.31%、MDD -42.4%），但相对 EW_ALL 选股超额 -3.4%/年、IR -0.215，2025–26 子样本 47.8%/IR -0.04，不稳健。其余诚实候选 IR 可>0.7（双中性三因子 top50 0.89）但超额月胜率仅 59.4%。
- 绝对收益：v4 所有口径 CAGR<10%；最高 topn10 real equity 9.81%（MDD -29.4%、平均暴露 42.1%）；topn5 无论 orig/real/fixed/equity 都只有 4.8%~8.9%。要达 10% 需把平均暴露从 17–27% 提到约 40–46%（满仓/满槽、MDD 约 -30%），或对 HS300 价格指数获得约 +9.2%/年超额（当前 real equity 约 +3.6%、IR 0.19）——后者不现实。

### 2.8 【中】生产/回测剩余差异与文档矛盾

- **已证实「影响为 0」的疑点（不要写成漏洞）**：逐信号对照 2254 条，公式兜底 + app.py 降档下与 exp37 C 档位差异 0（611 满/1394 轻/249 观望）；`rr_zone>=0.35` 相对回测 `rr_zone>=2.0` 多放行 0 行；`over>=2` 的 26 行在 exp37 C 本来就全观望。`over=1` 的文档描述（「满仓→轻仓」）与代码/回测不一致：两处实际都是任意 over≥1→观望；按文档实现是 236 笔/+111.3%/-10.2%，不是 C。
- **mkt 闸不是同一个量**：回测 `mkt20` = HS300 20 日涨幅 clip±10 > -6（B0 中 220/2254=9.8% 被剔除）；生产 `mkt_adj` = eypai.market_factor 复合分（库仅 5 行，无法历史复算），值域 {0,±2,…,±8}，> -6 近乎恒真；且 `mkt_ok=False` 时生产会把满仓降轻仓。回测里 mkt 砍掉 84 个本可满仓的信号（3 共振 8.8%），生产几乎不砍 → 两者不能互相背书。
- **view/conf/risk 来源不同**：回测假设 3 共振一律乐观、conf 由 risk 插值（3 共振且 over=0 959 行中 view/conf/risk/rr 全 100% 过闸，score≥25 99.1%）；生产由 LLM 或公式给出，LLM 给中性/低信心就永远到不了满仓。回测是「LLM 永远按公式乐观」的上界。在 959 行中，真正起约束的是 `atr>6%` 降档（864→611，-253）、mkt（-84）、score（-9）。
- **screener 口径未进回测**：turnover 0.5~20、price 默认 0~99999（研究用复权 close 2~200）、abs(pct)<9.75、当前 float_mv；`screen_amount_min` 是死设置（只在 DEFAULT_SETTINGS/SETTING_SPEC/screener cfg 出现，`amount_min_yi` 形参未用）；12-14 全天 kline 918 只中 564 只<5 亿，若真执行会砍掉大半池。
- **盘中量能归一两套曲线**：`engine._intraday_frac` 线性 vs `reassess._elapsed_frac` U 型；10:30 同 vol_ratio=0.30 → score_raw 30.8 vs 31.4；10:00 一边归一一边不归。`screener` 主榜入场用 `f['pct_chg']`，限价/展示用 `_eff_pct`（实时 spot），盘中 K 线滞后可能按昨日涨跌入场。
- **其他文档/边界**：回测实际区间 2015-01-05~2026-12-09（exp3 截断、price_upto1209 止于 12-09；12-10/11/14 kline 仅 1010/996/971 只），不是 CHANGELOG 写的 12-14；CHANGELOG §4.B 的 B 行笔数应为 236（非 218）、D 行应为 218（非 236）；价格区间文档写 2~200 但默认 0~99999；settings 页没有 regime_*/ent_*/wp_*/tp_enabled 输入框（只能改 API/SETTINGS）；overview 的 rr_stars 原来用 rr_now、详情用 rr_zone；`market_temp._CACHE` 只按日期，不区分 DB。

## 3. 选股策略打磨：v4.1 研究候选 B

### 3.1 改动（只改出场与仓位，入场/信号集冻结）

| 项 | v4.0 定稿 C | v4.1 候选 B |
|---|---|---|
| 止损 | close − 5N | **close − 3.5N** |
| 止盈 | min(close + 2N, close×1.15) | **close + 6N，去掉 15% 封顶** |
| 触价 | low/high 盘中触价，同日先止损 | 不变 |
| 仓位 | 满仓 20% / 轻仓 10% | **30% / 15%，topn=5，fixed 名义仓位** |
| BE / trail / 时间止损 | 无 | **无** |

15% 封顶是压低盈亏比的主因：保留 cap 时同一区域的 payoff 最多 1.1–1.4；去掉 cap 后升到 1.7–2.6。N 定义不变（max(ATR20, close×1.5%)；研究脚本用 ATR20，报告行文里的 ATR14 是笔误）。

### 3.2 样本内结果（real 现金顺序、fixed、净收益口径）

| 指标 | B（30/15） | 对照 v4 基线 real fixed（20/10） |
|---|---:|---:|
| 交易笔数 | **122** | 211 |
| 胜率（pnl>0） | **56.6%** | 79.6% |
| 均盈 / 均亏 | **+30.6% / -15.8%** | +9.6% / -22.3% |
| 盈亏比 | **1.94** | 0.43 |
| Profit Factor（净¥） | **2.49**（毛 2.55） | 1.66（毛 1.70） |
| 每笔期望 ret_net | **+10.44%** | +3.05% |
| 总收益 / CAGR | **+225.0% / 10.39%** | +75.1% / 4.81% |
| 最大回撤（全期 fixed 账户） | **-10.1%** | -15.7% |
| 最差自然年 | **-4.5%**（2022） | -9.2%（2026） |
| 最大单笔亏损 / 盈利 | -25.0% / +57.9% | - |
| 平均持有 / 中位 / 最大 | 71.7 / 46 / 527 天 | 31.6 天 |
| 平均暴露 | 26% | 19% |
| 出场 | 止盈 69 / 止损 53 | 止盈 168 / 止损 43 |

逐年（fixed 100 万起，%；2015、2026 为不完整年）：`2015 +57.9 | 2016 +1.5 | 2017 -2.3 | 2018 -0.8 | 2019 +18.7 | 2020 +12.7 | 2021 +16.8 | 2022 -4.5 | 2023 +8.9 | 2024 +4.9 | 2025 +10.1 | 2026 +11.5`。Top5 盈利单占全部盈利 14.2%；剔除 top5 后 PF 2.13、每笔 9.38%、胜率 54.7%；剔除 top10 后 PF 1.84、每笔 8.02%、胜率 52.7%，不是靠少数巨赚。

### 3.3 稳健性：能证明什么、不能证明什么

- **bootstrap（B）**：胜率 95%CI **47.5–65.6%**；payoff CI 1.74–2.16；PF CI 1.75–3.70；年报重抽样 CAGR CI **3.8–19.5%**；块重抽样 CAGR CI 4.3–19.7%、块 MDD CI -19.7~-8.1%。P(payoff≥1.5)=100%、P(PF≥1.3)=100%、P(胜率∈50–60)=73.9%、**P(CAGR≥10)=50.5%**。→ payoff/PF 很稳，胜率和 CAGR 很宽。
- **严格 walk-forward**：逐年用之前年份在 294 组出场参数里选 CAGR 最优 → 样本外 2016–2026 仅 **+64.8%，CAGR 4.64%，MDD -4.2%，8/11 正年**；换 Sharpe/worst/Calmar 只有 1.77/2.97/3.73%；限制在 B 邻域也只有 5.45%。→ **不可逐年重选参数，也不能宣称已稳健达到 10%**。
- **分段（每段新 100 万，real fixed w15）**：2015–19 胜率 64.3%/CAGR 13.0%/MDD -7.4%；2020–23 胜率 51.9%/CAGR 10.4%/MDD -16.7%；2024–26 胜率 **47.6%**/CAGR 16.9%/**MDD -28.3%**。2020–2026 合并：94 笔、胜率 53.2%、payoff 1.73、PF 1.90、CAGR 12.1%、MDD -16.7%；同一账户年度切片续跑 CAGR 8.44%。
- **成本**：B 在 0.2% 单边滑点+费用×2 仍 PF 2.37/CAGR 10.03%；0.3% 单边滑点 9.97%；0.2% 纯滑点 10.11%。临界。
- **备选**：A（4N/8N/无 cap/low-high/w15）n=103、胜率53.4%、payoff2.32、PF2.63、CAGR10.93%、MDD-12.8%，但 2020–23 胜率45.7%、CAGR7.8%，CI 更宽；F（3.5N/8N/30%cap/close-close/w15）n=114、56.1%、1.95、2.39、CAGR10.06%，加 0.1% 滑点即 9.93%。B 是更平衡的选择。

**定位：B 是全样本内四项过线的研究候选，不是已证明的 10% 策略。** 建议先模拟盘/影子期至少 6–12 个月，冻结参数，不按年重选；若必须上线，先接受「OOS 年化 8–12%、续跑 8.4%、严格 WF 4.6%」的不确定性。

## 4. 本次实际落地的 v4.1 修订（工作副本 `C:\AI\qd_audit\QuantDesk`；D 原快照保持 v4.0 只读）

> 注意：子代理 strategy-research 的原始建议是「B 仅研究候选，不建议今晚直接改生产默认」。lead 在用户「充分打磨、力求达到及格线」的要求下，把 B 作为 v4.1 的默认研究配置落入了工作副本 `C:\AI\qd_audit\QuantDesk`（engine.VERSION='v4.1'）；D 盘原快照因 host 沙箱拒绝写入而保持 v4.0 原样（未改动），用户可把工作副本覆盖回 D 或仅取用报告。同时保留完整回滚与 caveat。若用户更保守，可把 `engine.SL_MULT/TP_MULT` 改回 5.0/2.0 与 `TP_CAP=0.15`、`quantdb.DEFAULT_SETTINGS` 的 pos 改回 20/10，即回到 v4.0 口径（但请保留本次的 bug 修复）。

### 4.1 已修（有测试）

1. **quantdb.py**：`DEFAULT_SETTINGS` 更新：`screen_top_n=5`、`pos_full_pct=30`、`pos_light_pct=15`、`trailing_stop=0`；新增 v4.1 设置默认。`_migrate` 用 `schema_meta['v41_migration']` 一次性迁移，逐键执行、逐键容错；修 `IN ('0.9',)`；旧 v3 默认 82/60/1.4/0.9/100/50/5/10/trailing 1.0 → 25/15/0.30/0.25/30/15/0/5/0；老 v4 的 20/10 也映射到 30/15；手工改成其它值（如 82、10）重启不再被改回。新增 `schema_meta` 表。
2. **engine.py（v4.1）**：退出几何 `SL_MULT=3.5 / TP_MULT=6.0 / TP_CAP=None`（close+6N，无 15% 封顶）；仓位默认 30/15；`rr_stars` 重标定（2.5/2.0/1.5/1.0）；`VERSION='v4.1'`。
3. **regime 阈值贯通**：新增 `_regime_limits(f)`；`is_overheat/_regime_bad/regime_ok/full_gates/apply_temp_cap/intraday_level_guard/final_level` 接受/读取 settings 注入的 `regime_temp_min/zbr_min`；`app.score_and_level`、`app.overview`、`app.kline`、`app._wp_live`、`reassess`、`auction` 注入这些键；`app.score_and_level` 的 final_level 传入阈值。
4. **LLM 前注入**：`app.score_and_level` 把 market_temp/zbr + 阈值计算移到 `basalt_brain.analyze`/公式兜底之前；LLM prompt、`conf_band/conf_offband`、公式 view 现在能看到 regime。
5. **fail-closed**：`is_overheat` 对缺失 market_temp/zbr 报「缺失」；`_regime_bad` 返回缺失；`allowed_bands` → 0~39；`final_level(temp=None 或 zbr=None)` → 观望；`apply_temp_cap(None)` → 观望（盘中口径仅降档）。
6. **其他**：`app.overview` 的 `rr_stars` 改用 `rr_zone`（与详情、price_zones 同源）；`test_smoke.py` 补 regime 前置注入；`test_v4.py` 更新并新增迁移/阈值/fail-closed 测试。
7. **K 线详情因子说明仍为 v3 文案（模拟盘/用户实测发现）**：`detail.js` 把反转共振仍标成「量价共振」，位置维仍写「距20日高/52周位置」，四色推导仍用旧默认阈值、「rr_zone≥2.0」「单票全仓/半仓」；且不展示 v4 的 `score_detail` 四维。v4.1 已改：新增「反转四维评分」表（超跌趋势/超卖动能/缩量量能/低位位置 + 公式与实值）、把原「因子明细」改名「辅助因子（大盘/行业/RS · 仅排序展示）」、修正共振/位置维/四色推导/仓位文案为 v4.1 口径（regime、overheat、rr_zone≥0.35）。原 `factors.py` 未改（它本来就是辅助因子），新评分四维才是 v4 的核心。
10. **regime 不通过不再清空主榜（v4.1 展示热修，2026-12-16）**：`screener.screen(mode='main')` 原先在 regime 不通过时直接 `return []`，结论页「筛选标的」一只都没有；现在仍按 v4 入场特征筛选/排序展示 topN，但所有终评仍由 regime 闸压成 **观望**、`action=观察`，不开新仓。2026-12-15 重建后主榜 2 只：**中远海能 600026（48.3）、招商轮船 601872（45.4）**，均为观望；v4.1 结论共 16 条（主榜2/自选7/预备池5/持仓2）。
9. **四条链路统一收口**：盘后跑批与盘中重筛都走 `score_and_level → engine.compute_features → engine.quant_score`；竞价/重估不重新跑分，只取最新结论的 score/band，再用同一套 `full_gates / is_overheat / signals.price_verdict / intraday_level_guard` 做实时复核。本次又修了 3 个残留：①盘中量能归一 `engine.normalize_intraday` 改走 `reassess._elapsed_frac` U 型曲线（与 screener 同源，消除 score_raw 30.8 vs 31.4 的分叉）；②`screener` 入场 pct 统一用 `_eff_pct`（live spot 优先，不再与展示用的 pct 不一致）；③竞价/重筛补传 `thr_full_rr` 设置，重筛的现价赔率改为按实时价重算（与竞价/重估同口径）。仍保留的 by-design 差异：竞价/重估不重算 `quant_score`（用最新结论快照），重筛候选仍先经 `screener.screen` 的入场过滤。
8. **旧 picks 不串日 / 旧结论不混 KPI（模拟盘实测发现）**：`app.overview` 原先 `qdb.get_picks()` 返回 <= 最新 kline 日的最近一版 picks；2026-12-15 主榜因 regime 不通过为空时，仍显示 2026-12-14 的 10 只旧 v3 picks（无 engine_mismatch 提示）；且 overview 的 `conclusions` 含 86 条旧 v1~v3 结论，看板 KPI 曾显示「轻仓 33 / 满仓 1」而实际当前 v4.1 全是观望。v4.1 已加：`picks[0].date == latest_trade_date` 过滤；`overview.conclusions` 只返回 `engine_version==engine.VERSION` 的结论（旧结论仍留库）；`board.js` 新增「其它当前结论 · 预备池/持仓」区，当前 14 条 v4.1 结论全部可见（自选 7 + 其它 7），KPI 只统计当前 14 条。

### 4.2 验证结果

- `test_v4.py`：**15 passed**（原 13 项 + 2 项新测试：v3 settings 迁移回放、regime 阈值/fail-closed）。
- `py_compile`：engine.py / quantdb.py / app.py / reassess.py / auction.py / test_v4.py 全部通过。
- `smoke_v41.py`（fastapi 桩导入 app + 对只读真实库 603893 跑 `score_and_level`）：app 导入 OK，VERSION=v4.1；603893 输出 date=2026-12-14、temp=52.9、zbr=49.02、tmin=55、resonance 风险项含「市场温度53<55」、conf_band=0~39、level=观望；threshold 覆盖测试（temp=57、temp_min=60）→ allowed [0,39]、over=True、final=观望。
- 迁移回放：旧 v3 库 9 个键全部正确迁移；重启后手工 82 / topn 10 保留；新库默认 5/30/15/0。
- 研究回测：`strategy_research/validate_*`、`grid_exit_w15.csv` 与 lead `lead/B_diag.py` 对 B 交叉核对一致（净口径见 §3.2）。

### 4.3 尚未修复 / 明确遗留

- mkt 闸生产/回测不同变量、LLM view/conf/risk 依赖、turnover/price/abs(pct) 过滤未进回测、`screen_amount_min` 死设置、盘中量能两套曲线、screener 的 f.pct_chg/_eff_pct 不一致、设置页缺 v4 新键、market_temp 缓存 key、data coverage/幸存者偏差、57% 信号的 T-1 regime 时点风险、回测终点 12-09 与文档 12-14 不一致 —— 这些没有在本次代码中改掉（风险/数据工程范围），在上文列明。
- v4.1 B 的 OOS 未确认（见 §3.3）；回测仍是当前 1033 池、2015-2026 样本内、无退市股；不能把 10.39% 当未来收益承诺。
- 本快照没有 git；回滚用 `C:\AI\qd_audit\QuantDesk_v40_backup`（审计前工作副本）或原始 `D:\BaiduNetdiskDownload\QuantDesk`（v4.0 原快照，未被本次修改）。

## 4.4 模拟盘实例当前状态（2026-12-16 01:0x）

- 独立实例：`C:\AI\qd_audit\paper_v41\`，端口 **4917**，`http://127.0.0.1:4917`；数据库是 `C:\QuantDesk\data\quant.db` 的副本（515 MB），不动线上库。
- 服务 `/healthz`：`ok=true, version=v4.1, db=true, latest_bar=2026-12-15, spot_ts=2026-12-16T00:53:10`；settings 已迁移为 top_n=5 / 30-15 / big_day=0 / trailing_stop=0 / regime 55-23.9。
- 首轮跑批已用独立主线程进程完成（服务线程里直接 akshare 新浪快照触发 `py_mini_racer` 的 `FATAL Check failed: !IsConfigurablePoolInitialized()`，服务进程退出；改由独立 CLI 进程跑批成功后重启服务，任务 44 `done, n=14`；崩溃任务 43 标记 error）。→ **在 Windows 服务线程中跑全市场同步仍不稳，是模拟盘前必须注意的运行环境风险。**
- 2026-12-15 结果：温度 **34.1**、炸板率 42.47 → regime 不通过（冰点）。**热修后主榜不再清空**：仍展示排名候选 **2 只**（中远海能 600026 / 48.3、招商轮船 601872 / 45.4），全部为观望；v4.1 结论 16 条全部观望（主榜2 / 自选7 / 预备池5 / 持仓2）。`/api/overview` 的 `picks` 为 2、`conclusions` 仅 16 条 v4.1。当前没有可开的模拟仓。

## 5. 建议的下一步

1. **先修数据/样本**：补历史 ST、退市股、历史 float_mv、2025 前全市场 K 线；否则所有 2015–2024 结果只应视为「长历史 453 只幸存者样本」的结论。
2. **把 mkt 闸统一**：生产用回 HS300 20 日收益，或把回测改成 eypai 历史分（目前只有 5 行）；LLM 口径要明确是「决策输入」还是「仅解释」，否则回测不能代表生产。
3. **严格 OOS**：B 只作为候选；冻结参数，做 6–12 个月纸面跟踪；不使用逐年重选（WF 4.64%）。若坚持 10% 目标，应同时接受约 -28% 的近期段回撤和 30/15 仓位风险。
4. **因子重建**：v4 四维不达标，且 score 在候选池内无排序力；若要「因子及格」，优先研究 dev60（超跌深度）、lamt20（成交额分位）、atr_pct、chg20，并做 OOS/多重检验；不要再用 100−rsi6 之类 c2c 假 IC。
5. **指增另立产品**：不要把 v4 当指增；当前无稳健诚实候选可双过 65%/0.7。

## 6. 复现入口（Python：`C:\TradingAgentsCN\vendors\python\python.exe -X utf8`）

```powershell
# 基线（含前视）
cd C:\AI\qd_audit\research; python exp37.py
# real 基线（lead 独立模拟器）
cd C:\AI\qd_audit\lead; python sim2.py
# 代码审计 / 回测审计
python C:\AI\qd_audit\code_audit\probe_migration.py
python C:\AI\qd_audit\backtest_audit\02_independent_sim.py
# 因子 IC / 策略 / 指增 / 数据
python C:\AI\qd_audit\factor_ic\build_ic.py
python C:\AI\qd_audit\strategy_research\validate_final.py
python C:\AI\qd_audit\index_enhance\20_monthly_engine.py
# v4.1 回归（工作副本）
cd C:\AI\qd_audit\QuantDesk; python -m pytest test_v4.py -q
```

详细证据、逐笔/逐月 CSV、脚本清单见各子报告与 `C:\AI\qd_audit\`。

---

*报告由 lead 汇总；所有数字以 2026-12-16 的冻结缓存/数据库为准。历史表现不代表未来，不构成投资建议。*