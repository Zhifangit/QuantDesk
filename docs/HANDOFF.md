# QuantDesk 交接说明（HANDOFF）

> 给新会话/新协作者的入口文档。**先读本文，再读 `docs/A股量化审查报告_1210.md` 和 `docs/V2改造说明.md`**，
> 不要凭猜测改代码。最后更新：2026-12-10。

## 1. 这是什么

A 股量化选股 + 台账 + 周报工具。Python 本地运行，前端是 Flask 页面（`app.py`），
LLM 深度分析走本地 Basalt 服务（OpenAI 兼容，`http://127.0.0.1:8080/v1`，模型 `qwen4-35b-a3b`）。

- 入口：`start_quantdesk.bat` / `start_quantdesk.ps1`；命令行工具 `qt.bat`（如 `qt week`、`qt month`）
- 数据：`data/`（已 gitignore，不进仓库）
- 文档：`docs/`（改造说明、审查报告、SPEC、评估报告）
- 测试：`tests/`、`test_smoke.py`

## 2. 当前状态（v2.3，2026-12-10）

- `engine.VERSION = v2.3`；**参数冻结**：在跑满 ≥10 个交易日走势日志之前，不再改评分/阈值
  （v2.3 四项失真修复为 12-10 老大特批，阈值 85/65 实测中位 delta=0 维持不变）。
- 台账已重构为 **v3 走势记录**：一行 = 一个筛选信号；T+1 = D+2 收盘、T+5 = D+6 收盘；
  原始收益（不扣费、不模拟成交）；周/月导出脚本 + 页面按钮。
- 已修 6 项 P0（止损 ATR 化、RR 阈值 2.0、升满仓多重闸门、越止盈不追、竞价不出手、价位取整）
  和一批数据/规则问题，详见审查报告 §三。

## 3. 最近改动（12-09 ~ 12-10）

| 方向 | 内容 |
|---|---|
| 策略 | 止损 `risk=clamp(1.6×ATR, 3%, 8%)`；RR_ACTION/RR_ZONE_ACTION→2.0；ATR>6% 降档；越 tp1 只观望 |
| 升级闸门 | 升满仓需 `score_raw≥thr_full_score` 且 `band_hi≥70` 且 `mkt_adj>-6` |
| 竞价 | 窗口 9:25–9:30；买区内还要求涨幅>0 且区间位置≥50% |
| 台账 | v3 重构（只记走势）+ `export_report` 周/月导出 |
| 数据 | spot 幽灵码清理、`spot.data_date`、假日历补 2026、合成 bar 不算定稿、K 线指标 400 根 |
| 前端 | 四色推导补机器档位/过热闸；DQ 横幅改用 title/body；台账页导出按钮；A 股红涨绿跌配色（模拟盘资金曲线同色系） |
| 其他 | 模拟盘名称补全（601727→上海电气）；服务版本 v2.2，healthz 正常 |
| v2.3 | **WorkBuddy 云端对比合并**（详见 V2改造说明 §二十三）：工程批=LLM多通道/公式兜底/稳健JSON/台账分数快照/快照跨时段/部署资产；策略批=红柱衰减扣分+弱势缩量+3+新鲜压力位封顶止盈+位置维互斥修复；阈值维持 85/65 |
| 保险 | **看门狗**（watchdog.py，12-10 老大钦定）：每 2 分钟查 healthz，服务崩溃自动拉起（py_mini_racer 随机崩溃已出现两次）；随启动脚本后台启动，`-stop` 连它一起停；竞价对象改为自选全档位进竞价 |
| 移动止损 | **移动止损**（trailing-stop，12-10 老大钦定）：持仓走对后上移止损保护利润。`engine.trailing_stop()` 两模式——`breakeven`（涨幅达 `trailing_trigger_pct%` 后止损抬到成本价，棘轮不回退）/ `atr`（止损=入场以来最高价−`trailing_atr_mult`×ATR，只上不下）。设置项：`trailing_stop`(开关)/`trailing_mode`/`trailing_trigger_pct`/`trailing_atr_mult`（设置页可改）。模拟盘页新增「移动止损」列（触发后红显+「↑已抬」，悬停看说明）；base_sl 取该股最新结论（任意 source）。**属仓位管理覆盖层，不改评分/结论，无需升 engine.VERSION**。已启用默认 breakeven/5%。二期候选：接入盘中再评估、手动持仓(holdings)支持（需补买入价） |

## 4. 待办（按优先级，摘自审查报告 §二/§五）

**P1（先做，但等 ≥10 日走势日志）**
1. 过热降级对轻仓也生效（RSI6≥80 统一降观望）
2. 轻仓需 `score_raw≥thr_light_score`（防 LLM 单点乐观）
3. 大盘闸改非补偿式否决（得分率<40 禁满仓）
4. `big_day_20`/EPS>0 硬过滤改软加分
5. 买区下沿距止损 ≥1×ATR
6. 模拟盘封板校验（一字板/跌停不可成交）、`latest_trade_date` 众数校验

**P2**：ETF 印花税/过户费、复权因子、新股前 5 日、涨停价按昨收算、看板混用旧引擎结论、
picks 与 conclusions 不同源、模拟盘链路、重筛与跑批互斥、DQ 硬门禁。

## 5. 工作约定

- **改公式必须升 `engine.VERSION` 并落库**，否则台账无法复现。
- 每改一项策略参数，先看一周走势日志再决定下一步。
- 台账是"走势事实"，不扣费、不模拟成交；不要把胜率/EV 调参建议塞回去。
- 跑测试：`python -m pytest tests -q`；冒烟：`python test_smoke.py`。
- 新会话开场建议："先读 `docs/HANDOFF.md` 和 `docs/A股量化审查报告_1210.md`，再告诉我当前状态。"

## 6. 仓库与 git 工作流

- 已 `git init`，首次提交包含全部源码与文档；`data/`、缓存、日志按 `.gitignore` 排除。
- 提交前先 `git status` 确认没有大文件/密钥。

### 分支工作流（2026-12-10 起，老大钦定）

1. **一切改动从 `main` 拉分支**，命名前缀：
   - `feat/xxx` 新功能（如 `feat/sim-limit-check`）
   - `fix/xxx` 修 bug（如 `fix/dq-banner-fields`）
   - `docs/xxx` 文档、`chore/xxx` 杂务（依赖、脚本）
   - 分支名用小写英文+连字符，简短达意
2. **分支上开发**：改完跑 `python -m pytest tests -q`（动了策略再跑 `python test_smoke.py`），测试过了才提交。
3. **提交信息用 conventional commits**：`feat: xxx` / `fix: xxx` / `docs: xxx` / `chore: xxx`，一行说清改了什么；涉及策略参数变更时提交信息里注明 engine.VERSION 变化。
4. **合并回 main 用 `--no-ff`**（保留分支记录，可追溯每次改动）：
   ```
   git checkout main
   git merge --no-ff <分支名> -m "merge: <分支名> - <一句话说明>"
   git branch -d <分支名>
   ```
5. **一个分支只干一件事**：策略改动、数据修复、前端调整分开拉分支，不混提。
6. 纯查资料/读代码不动文件的不需要分支；只要动了代码/文档/配置，一律走分支。
7. 冻结期（走势日志 <10 交易日）内允许走分支的改动：bug 修复、数据层、文档、前端展示；**评分/阈值类改动冻结解除前不开分支不动手**。
