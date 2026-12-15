# QuantDesk v4.1 审计修订（2026-12-16）

| | |
|---|---|
| 引擎版本 | `engine.VERSION = 'v4.1'`（原 v4.0） |
| 日期 | 2026-12-16 |
| 依据 | 第二次审计（`docs/AUDIT_ROUND2_20261216.md` 与 `docs/audit_round2/01~06`） |
| 范围 | 代码缺陷修复 + 研究候选 B 出场/仓位 |
| 数据 | 仍为 2015-01-05~2026-12-09 研究缓存；未补历史退市/ST/时点市值 |

## 1. 关键修复（必须保留，风险无关）

1. **迁移 SQL 阻断修复**：v4.0 `quantdb.py` 的 `IN ('0.9',)` 在 SQLite 3.45.1 语法错误，被 `except` 吞掉，导致 `thr_light_rr / pos_full_pct / pos_light_pct / screen_big_day_min` 没迁移。v4.1 改为逐键 UPDATE + 逐键 try，并加 `schema_meta['v41_migration']` 一次性标记；旧 v3 的 82/60/1.4/0.9/100/50/5/10/trailing 1.0 正确迁到 25/15/0.30/0.25/30/15/0/5/0；手工改成其它值后重启不会再被覆盖。
2. **默认 top_n 5**：`screen_top_n` 10→5，旧默认 10 由一次性迁移改为 5。
3. **regime 阈值贯通**：`engine.is_overheat/_regime_bad/regime_ok/full_gates/apply_temp_cap/intraday_level_guard/final_level` 读取 `regime_temp_min/zbr_min`（由调用方从 DB settings 注入 f 或显式传参）；`app.score_and_level/overview/kline/_wp_live`、`reassess`、`auction` 已注入。
4. **LLM 之前注入 regime**：`score_and_level` 先算 market_temp/zbr + 阈值并写入 f，再调 `basalt_brain.analyze` / 公式兜底（v4.0 顺序反了）。
5. **fail-closed**：market_temp 或 zbr 缺失时 `is_overheat/_regime_bad` 报缺失、`allowed_bands`→0~39、`final_level`→观望、`apply_temp_cap`→观望（盘中仅降档）。
6. **rr_stars 校准**：v4.1 rr_zone 典型 1.5~3.0 → ≥2.5/2.0/1.5/1.0 对应 5/4/3/2 星；`overview` 改用 rr_zone（与详情/price_zones 同源）。
7. **K 线详情因子说明更新（模拟盘实测）**：`static/apple/detail.js` 新增「反转四维评分」表（超跌趋势/超卖动能/缩量量能/低位位置 + 公式/实值）；原「因子明细」改名「辅助因子（大盘/行业/RS · 仅排序展示）」；「量价共振」→「反转共振」；位置维旧文案「距20日高/52周位置」→「深度超跌/MA20下方乖离/60日位置低位」；四色推导改用 v4.1 的 regime/overheat/rr_zone≥0.35/阈值并通过 `_thrCache` 读当前 settings；修正「单票全仓/半仓」为 30%/15%。`factors.py` 不变（它只是辅助因子，不是 v4 四维）。
10. **regime 不通过不再清空主榜（v4.1 展示热修）**：`screener.screen(mode='main')` 原先在 regime 不通过时直接 `return []`，导致结论页「筛选标的」一只都没有、看不到高排名股票。现在仍按 v4 入场特征筛选并排序展示 topN，但所有终评仍由 regime 闸压成 **观望**、`action=观察`，不开新仓；`screen_picks.action` 标为「观望（regime不通过，仅观察）」。2026-12-15 重建后主榜 2 只：**中远海能 600026（48.3）、招商轮船 601872（45.4）**，均为观望。
9. **四条链路收口（v4.1 审计收尾）**：①`engine.normalize_intraday` 改走 `reassess._elapsed_frac` U 型曲线（与 `screener.screen` 同源）；②`screener` 入场涨跌幅统一用 `_eff_pct`（实时 spot 优先）；③`auction`/`rescreen` 补传 `thr_full_rr` 设置；`rescreen` 的 `rr` 改按实时价重算（与竞价/重估一致）。盘后/重筛走 `score_and_level→quant_score`；竞价/重估只用最新结论快照 + `full_gates/is_overheat/price_verdict/intraday_level_guard`，不重新跑分（by design）。
8. **旧 picks 不串日 / 旧结论不混 KPI**：`overview` 只展示 `picks[0].date == latest_trade_date` 的榜单；`conclusions` 只返回当前 `engine.VERSION` 的结论（旧结论留库）；`board.js` 新增「其它当前结论 · 预备池/持仓」区，当前 14 条 v4.1 结论全部可见，KPI 不再混入旧 v3 的 33 轻仓/1 满仓。

## 2. v4.1 默认参数（研究候选 B）

| 参数 | v4.0 | v4.1 |
|---|---:|---:|
| `SL_MULT`（止损 N 倍） | 5.0 | **3.5** |
| `TP_MULT` / `TP_CAP` | 2.0 / 0.15 | **6.0 / 无封顶**（tp1=close+6N） |
| `pos_full_pct` / `pos_light_pct` | 20 / 10 | **30 / 15** |
| `screen_top_n` | 10 | **5** |
| `trailing_stop` | 旧库默认 1.0 | **0**（B 不使用 BE/trail/时间止损） |
| 入场条件、四维评分、共振、regime 55/23.9、其他阈值 | — | **不变**（信号集仍为定稿 C 的 2005 条） |

研究口径与结果（2015-01-05~2026-12-09，real 现金顺序，fixed，净收益；N=max(ATR20, close×1.5%)）：

- **122 笔 / 胜率 56.6% / 均盈 +30.6% / 均亏 -15.8% / 盈亏比 1.94 / PF 2.49 / 每笔 +10.44% / 总 +225.0% / CAGR 10.39% / MDD -10.1% / 最差年 -4.5%**。
- 对照 v4.0 real fixed：211 笔 / +75.1% / CAGR 4.81% / 胜 79.6% / 盈亏比 0.44 / PF 1.70 / MDD -15.66%。
- 稳健性：bootstrap B 胜率 CI 47.5–65.6%，CAGR CI 3.8–19.5%，P(CAGR≥10)=50.5%；严格 walk-forward 2016–2026 CAGR **4.64%**（不可逐年重选参数）；分段 2024–26 胜率 47.6%、MDD -28.3%；2020–26 新资金 CAGR 12.1%、续跑 8.44%。
- **这是全样本内研究候选，不是已稳健证明年化 10%。** 先模拟盘/影子期验证；不要按年重选。若回退到 v4.0 出场，请只回退出场/仓位参数，保留 §1 的修复。

## 3. 改动文件

- `engine.py`：VERSION、退出几何/常量、rr_stars、regime 阈值与 fail-closed、docstring。
- `quantdb.py`：DEFAULT_SETTINGS、one-time 迁移、schema_meta、默认 5/30/15/0。
- `app.py`：score_and_level 前置 regime 注入 + 阈值；overview/kline/_wp_live 阈值注入；rr_stars 源；`_temp_note`；旧 picks 不串日过滤；overview 只返回当前引擎结论。
- `static/apple/board.js`：看板新增「其它当前结论 · 预备池/持仓」区（纯新增，不改原字段）。
- `static/apple/detail.js`：K 线详情新增「反转四维评分」表；修正共振/位置维/四色推导/仓位文案与阈值；「因子明细」改名辅助因子（v3 相同的是辅助因子，不是核心四维）。
- **模拟盘实测补充**：服务线程内 `ak.stock_zh_a_spot` 触发 `py_mini_racer` FATAL；改用独立进程跑批成功，之后重启服务。该运行环境风险见主报告 §4.4。
- `reassess.py` / `auction.py`：regime 阈值注入。
- `test_v4.py`：15 项（新增迁移回放、阈值/fail-closed 测试）；`test_smoke.py`：补 regime 前置注入。
- `docs/CHANGELOG_20261216_V41_AUDIT.md`、`docs/AUDIT_ROUND2_20261216.md`、`docs/audit_round2/*`。

## 4. 验证

```
cd C:\AI\qd_audit\QuantDesk
python -m pytest test_v4.py -q       # 15 passed
python -m py_compile engine.py quantdb.py app.py reassess.py auction.py test_v4.py
python C:\AI\qd_audit\lead\smoke_v41.py   # app 桩导入 + 只读真实库 603893；regime 前置/阈值/观测
```

## 4.1 模拟盘安全跑批入口

- 新增 `run_paper_batch.py`：用独立 Python 进程执行 `app.run_pipeline(session, True)`，避免 Windows 服务线程里 `akshare/py_mini_racer` 的 V8 FATAL；服务继续运行；脚本只写同一 `data/quant.db`，完成后刷新页面。
- 用法：`C:\TradingAgentsCN\vendors\python\python.exe -X utf8 run_paper_batch.py`（在 paper_v41 目录）。网页上的 `/api/run` 线程入口在当前环境实测会崩，暂不要点。

## 5. 未修复的审计遗留（详见主报告 §2.8/§4.3）

mkt 闸生产/回测变量不同；生产 view/conf/risk 来自 LLM 而回测为公式；turnover/price/abs(pct) 过滤未进回测；`screen_amount_min` 死设置；盘中量能两套曲线；screener 的 f.pct_chg/_eff_pct 不一致；设置页缺 v4 新键；数据覆盖仅 453 只长历史（2015–2024）+ 当前市值前视 + 无退市/历史 ST；57% 信号若盘中/盘前跑会与 T-1 regime 不符；回测实际止于 2026-12-09。

## 6. 回滚

- 审计前副本：`C:\AI\qd_audit\QuantDesk_v40_backup`（v4.0 工作副本）。
- 仅回退出场/仓位：在 `engine.py` 设 `SL_MULT=5.0 / TP_MULT=2.0 / TP_CAP=0.15`；`quantdb.DEFAULT_SETTINGS` 里 `pos_full_pct=20 / pos_light_pct=10`；并按需把 `trailing_stop` 恢复旧值。**保留 §1 修复。**