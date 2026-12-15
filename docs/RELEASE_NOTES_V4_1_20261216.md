# QuantDesk v4.1.0 发布说明（2026-12-16 第二次审计修订）

| 项目 | 内容 |
|---|---|
| 版本 | **v4.1.0**（`engine.VERSION = "v4.1"`） |
| 发布日期 | 2026-12-16 |
| 基线 | v4.0（2026-12-15 反转共振改造） |
| 性质 | 第二次审计修复 + 研究候选 B + 看板/详情修正 |
| 主报告 | `docs/AUDIT_ROUND2_20261216.md`；子报告 `docs/audit_round2/01~06` |
| 回测口径 | 2015-01-05 ~ 2026-12-09；real 现金顺序、fixed 30/15、topn=5、净收益 |

## 一、先看结论

- **v4.0 的 +106.0% 不能作为生产镜像证据**：旧模拟器把当日盘中才触发的止损/止盈回款和空槽用于当天开盘买入。修正为现实顺序后，v4.0 定稿 C 为 211 笔 / +75.1% / 年化 4.81% / 回撤 -15.66% / 胜率 79.6% / 盈亏比 0.44 / PF 1.70。
- **v4.0 的升级链被 SQL 语法错误阻断**：旧库 `thr_light_rr/pos_full_pct/pos_light_pct/screen_big_day_min` 未迁移，旧「20 日大阳」过滤继续生效。v4.1 已修复并加一次性迁移。
- **v4.1 策略 = 研究候选 B**：冻结 v4 入场信号（反转四维/共振/regime 2005 条），只改出场与仓位：**止损 close−3.5N、止盈 close+6N（去掉 15% 封顶）、满仓 30% / 轻仓 15%、topn=5、无 BE/trail**。
  - 全样本内：**122 笔 / 胜率 56.6% / 均盈 +30.6% / 均亏 -15.8% / 盈亏比 1.94 / PF 2.49 / 每笔 +10.44% / 总 +225.0% / CAGR 10.39% / MDD -10.1% / 最差年 -4.5%**。
  - **不是稳健年化 10% 的证明**：bootstrap 胜率 95%CI 47.5–65.6%，年重抽样 CAGR CI 3.8–19.5%，P(CAGR≥10)=50.5%；严格 walk-forward 2016–2026 仅 **4.64%**；分段 2024–26 胜率 47.6%、MDD -28.3%；2020–26 新资金 12.1%、同一账户续跑 8.44%。先模拟盘/影子期，冻结参数，不要按年重选。
- **因子 IC**：v4_score 的 |IC| 0.011~0.023、日频 ICIR 0.056~0.130，按用户日频口径不达标；72 个因子×期限中日频 0/72 全过；年化 ICIR 口径 8/72（dev60、lamt20、atr_pct、chg20），没有 v4 四维。score 在候选池内无排序力。
- **指增/绝对收益**：v4.0 指增超额月胜率 51.4%、IR 0.186（现实 48.6%/0.116），不达标；未见稳健诚实候选双过 65%/0.7。绝对收益仅候选 B 样本内临界达标。

## 二、v4.1 修复清单

### 1. 升级/数据正确性（必须保留）
- **迁移 SQL 修复**：`IN ('0.9',)` → 合法 SQL；逐键执行/逐键容错；`schema_meta[v41_migration]` 一次性标记。旧 v3 默认值迁移：`82/60/1.4/0.9/100/50/5/10/trailing_stop 1.0` → `25/15/0.30/0.25/30/15/0/5/0`；旧 v4 的 20/10 也映射到 30/15。手工改成其它值后重启不再被覆盖。
- **默认 `screen_top_n` 5**（原 10，线上默认会推送 10 只且回撤翻倍）。
- **regime 阈值贯通**：`is_overheat / _regime_bad / regime_ok / full_gates / apply_temp_cap / intraday_level_guard / final_level` 全部读取 settings 的 `regime_temp_min / regime_zbr_min`；`app.score_and_level/overview/kline/_wp_live`、`reassess`、`auction` 注入。
- **LLM 之前注入 regime**：`score_and_level` 先算 market_temp/zbr+阈值并写 f，再调 basalt/公式兜底（v4.0 顺序反了，prompt 的机器档位会错）。
- **fail-closed**：temp 或 zbr 缺失 → `allowed_bands` 0~39、`final_level` 观望、`apply_temp_cap` 观望；`is_overheat/_regime_bad` 报缺失。

### 2. 四条决策链路统一
- 盘后跑批与盘中重筛都走 `score_and_level → compute_features → engine.quant_score → final_level`；竞价/重估不重新跑分，只取最新结论的 score/band，再用同一套 `full_gates / is_overheat / signals.price_verdict / intraday_level_guard` 复核实时价。
- **盘中量能归一统一**：`engine.normalize_intraday` 改用 `reassess._elapsed_frac` 的 U 型曲线（与 `screener.screen` 同源），消除同一时刻 score_raw 的分叉。
- **入场涨跌幅统一**：`screener` 入场判断也使用 `_eff_pct`（当日实时 spot 优先）。
- **赔率口径统一**：`auction`/`rescreen` 传入 settings 的 `thr_full_rr`；`rescreen` 的 `rr` 改为实时价重算（与竞价/重估一致）。

### 3. 前端展示/策略口径对齐（v4.0 前端零改动的后遗症）
- **K 线详情**：新增「反转四维评分」表（超跌趋势/超卖动能/缩量量能/低位位置 + 公式/当前值）；原「因子明细」改名「辅助因子（大盘/行业/RS · 仅排序展示）」（`factors.py` 未改，它本来只是辅助因子）；「量价共振」→「反转共振」；位置维旧「距20日高/52周位置」→「深度超跌/MA20下方乖离/60日位置低位」；四色推导改用 v4.1 的 regime/overheat/rr_zone≥0.35/当前 settings 阈值、仓位 30%/15%。
- **结论看板**：`overview.conclusions` 只返回当前引擎版本（避免旧 v3 的 33 轻仓/1 满仓混进 KPI）；旧 picks 不串日（`picks[0].date == latest_trade_date`，主榜空时不再显示前一日旧榜）；`board.js` 新增「其它当前结论 · 预备池/持仓」区，当前 14 条 v4.1 结论全部可见。
- **rr_stars**：v4.1 rr_zone 典型 1.5~3.0 → ≥2.5/2.0/1.5/1.0 对应 5/4/3/2 星；overview 改用 rr_zone。

### 4. 模拟盘运行
- 新增 `run_paper_batch.py`：独立进程执行 `run_pipeline`，避开 Windows 服务线程里 `akshare/py_mini_racer` 的 V8 FATAL。**网页“跑批”按钮在当前环境仍可能崩，请用此脚本**：
  `C:\TradingAgentsCN\vendors\python\python.exe -X utf8 run_paper_batch.py`（在项目目录）。
- 当前数据只到 **2026-12-15**；该日温度 34.1<55 → regime 不通过，但**主榜不再清空**：仍展示候选排名，全部终评降为观望。重建后主榜 2 只：中远海能 600026（48.3）、招商轮船 601872（45.4）；v4.1 结论共 16 条全部观望（主榜 2 / 自选 7 / 预备池 5 / 持仓 2）。无模拟仓可开。

## 三、验证

- `test_v4.py`：**15 passed**（原 13 + 迁移回放 + regime 阈值/fail-closed）。
- `py_compile`：engine.py / quantdb.py / app.py / reassess.py / auction.py / screener.py / test_v4.py / test_smoke.py / run_paper_batch.py 通过。
- `app.score_and_level` 只读真实库 603893 冒烟通过；`detail.js` / `board.js` 通过 Node 语法检查；`/api/overview` 仅 14 条 v4.1 结论、picks=0。
- 线上旧库迁移回放：9 个旧默认键全部正确迁移；重启后手工 82/topn 10 保留。

## 四、升级/部署

1. 备份 `data/quant.db` 与 `llm_config.json`（真实密钥不入库/不进发布包）。
2. 用本发布包覆盖旧版源码（保留 `data/`、`llm_config.json`）。
3. 启动服务；首次启动自动执行 v4.1 一次性迁移（旧库适用）。
4. 清掉 `data/cache_*.json` 旧缓存（或点各页刷新）。
5. 收盘后跑 `run_paper_batch.py`；次日 9:25–9:30 再看竞价页。
6. 回滚：恢复备份源码/数据库；或仅把 `engine.py` 的 `SL_MULT/TP_MULT/TP_CAP` 改回 `5.0/2.0/0.15`、默认仓位改回 20/10（保留本次 bug 修复）。

## 五、已知限制（未在 v4.1 修复）

- 回测数据基础：2015–2024 仅约 453 只长历史（2015 年末 339→2024 年末 453），1033 池中仅 370 只有长历史；当前 float_mv≥100 亿为 2026 快照，10.3% 信号当时不足 100 亿；无退市/历史 ST 数据。
- 当前 1033 池/2015–2026 是幸存者样本；全部 60/00（含当前 ST）同规则回测为 +74.9%/228 笔。
- 57% 的 2005 信号在 T-1 不满足 regime；必须固定「T 日盘后 emo 更新后再跑批」，盘中/盘前用旧 emo 会构成时点前视。
- mkt 闸生产用 eypai 综合分、回测用 HS300 20 日涨幅；生产 view/conf/risk 可来自 LLM、回测用公式。两者不可互相背书。
- turnover/price/abs(pct) 过滤未进回测；`screen_amount_min` 是死设置；盘后主榜在 Windows 服务线程跑批可能触发 py_mini_racer V8 崩溃（用独立脚本）。
- v4.1 候选 B 未经过独立 OOS 验证；回测止于 2026-12-09，数据只到 2026-12-15；无滑点/冲击成本/停牌机会成本精确建模；不构成投资建议。

## 六、文件与校验

- 发布包：`QuantDesk_v4.1.0_20261216.zip`（见 `releases/` 或同目录 `SHA256SUMS.txt`）。
- 包含：源码、`static/`、`tools/`、`docs/`（含审计报告/子报告/本说明）、测试、启动脚本、`llm_config.example.json`。
- **不包含**：`data/`、`exports/`、`.git/`、`llm_config.json`、`__pycache__`、旧 `_audit/`、个人笔记。
- 原 v3 备份（本机）：`C:\AI\qd_audit\backup_QuantDesk_v3_20261216`。