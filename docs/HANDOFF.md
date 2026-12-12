# QuantDesk 交接说明（HANDOFF）— 唯一活文档

> 给新会话/新协作者的入口。**只读本文即可了解全部现状**；历史审计、规格、审查报告全在 `docs/archive/`。
> 不要凭猜测改代码。最后更新：2026-12-12。

## 1. 这是什么

A 股量化选股 + 台账 + 周报工具。Python 本地运行，前端 Flask 页面（`app.py`），LLM 深度分析走本地 Basalt 服务（OpenAI 兼容 `http://127.0.0.1:8080/v1`，模型 `qwen4-35b-a3b`，支持多通道降级 + 公式兜底）。

- 入口：`start_quantdesk.bat` / `start_quantdesk.ps1`；命令行 `qt.bat`（`qt week/month/check/test/expand-rs/...`）
- 数据：`data/`（gitignore）；文档：本文 + `docs/archive/`；测试：`tests/`、`test_smoke.py`

## 2. 当前状态（engine v3.0，冻结期）

### 评分与定档
- **四维各 25、每维内部去重、合计封顶 100**（趋势=多头排列12+MA20斜率7+收盘>MA20 6；动能=DIF>DEA 10+红柱放大7/非放大3−衰减扣5或2+RSI 8；量能=量比档12/10/7/4+放量涨8+收盘强势5−放量跌4+缩量回踩3或4；位置=贴近关键位15（距20日高与距MA20取近者）+乖离5（仅①用距高时）+52周5，pos60≥95% 时 52周项 0）。
- **门槛唯一来源 = settings**：满仓 82 / 轻仓 60（候选池 P97/P75 分位重校）。任何模块不得硬编码阈值兜底。
- **满仓档 = 稀有档**：需过 `engine.full_gates()` 全部条件——score≥thr_full_score + `band_hi≥85`（三共振全中且 60日位<70% 且 RSI6<80）+ LLM乐观 + conf≥70 + risk≤0.55 + rr_now≥2.0 + mkt>−6 + 未过热 + ATR≤6%。语义 = **单票全仓（只买这一支）**；轻仓 = 单票半仓 50%。
- 阈值判断只吃 `score_raw`；大盘/行业/RS 因子仅展示与排序参考，不定档（老大 12-09 决定）。
- **综合分 `score_adj`** = 原始分 + 大盘/行业/RS/反转因子，只用于排序展示；2026-12-12 起 EPS 只在原始分软加分一次（因子层 `quality` 恒 0），不再重复 +1。

### 判定唯一来源
所有价格判定收敛到 `signals.price_verdict()` 一个纯函数：破止损→到止盈→越买区上沿（不追/谨慎追强）→买区内（强势+量能+赔率+盘后闸门→满仓，否则轻仓/观望）→跌破下沿（取消计划）→观望。竞价 / 盘中重估 / 盘中重筛三模块只调用它，不得各写矩阵。

### 执行层修正链（盘中）
- **温度计** `market_temp.compute`：收盘口径（temp<30 禁买、30~50 满仓降轻仓）；盘中口径只"不给满仓"（情绪数据只有收盘后更新）。
- **实时大盘** `live_market.index_now` + `engine.intraday_market_cap`：沪深300 实时跌 ≥1.5% → 买入档全降观望；−1.5%~−0.7% → 满仓降轻仓。
- **最高容忍买价** `CHASE_TOL=1%`：超过 `buy_hi×1.01` 直接放弃；赔率星级 `rr_stars` 展示。
- **动态回踩线** `dynamic_buy_lo / pullback_floor`：极限回踩 = MA10 收敛点（前9日均价），跌破 MA20 作废计划。

### 环境闸门与数据层
- eypai 六端点经 `ext_json` 落库消费：sentiment/mainline/basis_conv/event_cal/tech_linkage/etf_share + score；`risk_tags.build()` 出风险标签（展示不打分）；主线行业 S/A/D 档加成进 `ind_factor`（限幅 ±4）。
- RS 全域 = `rs_universe.txt` 冻结清单（主板成交额前 300）∩ 本地有 K 线；三层降级 baseline→universe→local。**百分位因子全域必须是确定性清单**。
- 行业展示：证监会分类 → 申万一级近似（特例优先：家电名优先、酒店≠酒、船舶→国防军工、中免→商贸零售）；概念标签走同花顺自动同步 + 手工表。
- 预备池 = 蓄势池（未出大阳+MA20上方+温和量+低位）+ 趋势池（高位慢牛），与主榜（big_day_20=5% 硬过滤已恢复）互斥。

### 台账与验证
- **台账 v3 = 只记走势**：一行一个筛选信号，T+1=D+2 收盘、T+5=D+6 收盘，不扣费不模拟成交；周/月导出（`qt week/month`）带沪深300 超额列。统计交 AI 写报告，不调参。
- **IC 流程**：走势日志 ≥10 交易日后跑 `analysis.build_report(db)`，按 engine.VERSION 分段，只出报告不调参；样本 <50 笔不结论；跨版本禁止合并。（详细步骤见 archive/IC验证流程.md）

## 3. 纪律（红线）

1. **冻结期**：走势日志 ≥10 交易日（约 12-23）前，不动评分权重/阈值/RR 闸。允许的例外：bug 修复、数据层、文档、前端展示。
2. **改公式必须升 `engine.VERSION`** 并落库，否则台账无法复现；台账/IC 样本按版本隔离。
3. **单一事实源**：门槛只从 settings 读；价位线/判定只有 price_zones / price_verdict 一处定义。
4. 台账是"走势事实"，不扣费、不模拟成交；不把胜率/EV 调参建议塞回去。
5. `<40 笔或 <10 交易日 = 噪声`，不看 IC 调参。
6. 测试：`python -m pytest tests -q`（当前 94+ 例）；冒烟 `python test_smoke.py`。Python 用 `C:\TradingAgentsCN\vendors\python\python.exe -X utf8`。

## 4. 运维

```powershell
cmd /c C:\QuantDesk\start_quantdesk.bat        # 启动（等 /healthz 就绪自动开浏览器）
C:\QuantDesk\start_quantdesk.bat -stop          # 停止（连看门狗一起停）
curl http://127.0.0.1:4917/healthz              # DB/basalt/最新bar/任务状态
cmd /c C:\QuantDesk\qt.bat check                # 只读体检
cmd /c C:\QuantDesk\qt.bat test                 # 单元测试
```
日志 `data/quantdesk.log`；跑批记录 `task_runs` 表；看门狗 watchdog.py 每 2 分钟查 healthz 自动拉起。端口默认 `127.0.0.1:4917`，**不要改回 0.0.0.0**。

## 5. 待办（按优先级）

**P1（冻结解除后做）**：①过热降级对轻仓也生效（RSI6≥80 统一降观望）②轻仓需 score_raw≥thr_light_score ③大盘闸改非补偿式否决 ④big_day_20/EPS>0 硬过滤改软加分 ⑤买区下沿距止损 ≥1×ATR ⑥模拟盘封板校验（一字板/跌停不可成交）、latest_trade_date 众数校验 ⑦60日位置≥95% 的过热闸对"创 60 日新高"票一刀切（pos60 恒≈1，突破票永远被判过热；600582 复核，同日 600642 94.7% 却可轻仓）。

**P2**：ETF 印花税/过户费、复权因子、新股前 5 日、涨停价按昨收算、看板混用旧引擎结论、picks 与 conclusions 不同源、模拟盘链路、重筛与跑批互斥、DQ 硬门禁。

## 6. Git 工作流（老大钦定）

1. 一切改动从 `main` 拉分支：`feat/xxx` / `fix/xxx` / `docs/xxx` / `chore/xxx`，小写英文+连字符。
2. 一个分支只干一件事；改完跑测试再提交；提交信息 conventional commits（`feat:/fix:/docs:/chore:`），涉及策略参数注明 VERSION 变化。
3. 合并回 main 用 `--no-ff`，合并后删分支。纯查资料/读代码不需要分支。

## 7. archive 索引（历史可追溯，不再维护）

| 文件 | 内容 |
|---|---|
| V2改造说明.md | v1→v3 全量改造史 + 给 AI 的再开发约束（§九 25 条，改代码前仍值得读） |
| SPEC_v2.md / 评估报告_v1.md | v2 设计契约与 v1 问题清单 |
| 选股逻辑v3_规格.md / 三模块重构_规格.md / eypai增强_规格.md | 已落地的三份实施规格 |
| A股量化审查报告_1210.md / QuantDesk修复总结.md / QuantDesk策略评审报告.md | 外部审计线文档 |
| 审查报告_选股基线与epai融入.md / 臃肿审查报告_逐文件.md | 12-12 内部审查 |
| IC验证流程.md | IC 验证详细步骤（冻结解除后用） |
| 前端UI重构规范_苹果风.md / 前端重构PM规格_v2.md / README.md | 前端重构线 |