# QuantDesk v3 变更日志（2026-12-18 ~ 2026-12-20）

## 1. 台账：改为“竞价确认”口径
- `auction.py`：竞价有效时段把判定写入 `auction_hist`（code/date/verdict/tag/gap_pct/vol_ratio/px/level/sig_date）。
- `ledger.py`：`check_day` 只记买入档（满仓猛干/轻仓尝试），且要求 `auction_hist` 中存在“出手/谨慎出手”；
  `_judge_one(..., entry_override=auction.px)` 用竞价确认价作为入场价；T+1/T+5 固定持有期（买入次日收盘 / 买入后第5个交易日收盘）。
- `quantdb.py`：`_migrate` 为 `auction_hist` 补齐 `verdict/tag/gap_pct/vol_ratio/px/level/sig_date` 列；`conclusions` 补 `name` 列。

## 2. 主榜信号质量过滤（可设置）
`screener.py`（主榜 `mode='main'`，盘后与盘中重筛同口径）新增三道过滤，均可在设置中关闭/调整：
1. `screen_vr_min=2`：信号日个股量比（当日量 ÷ 前5日均量）≥ 2；
2. `screen_pos60_max=0.9`：60 日位置 ≤ 0.90（不追 60 日顶部）；
3. `screen_amt_pct_min=50`：**全市场成交额**（`emo_daily.amt`）近 250 日分位 ≥ 50%（注意不是个股成交额）。

`screener.py` 同时修复了盘中量比按时间进度归一的 `_frac_live` 记录。

## 3. v3 操作定稿（结论看板同步）
- 结论看板（`static/apple/board.js`）卡片：「v3 盈亏比优选」：
  三道过滤 → 盘后筛出 → 次日 9:25 竞价确认 → 开盘价买 **当日排第 1 的那只（同日第 2 只不买）、50% 资金** → **T+3 收盘卖**。
- 设置默认/线上：`pos_full_pct=50`、`pos_light_pct=50`。
- 回测（2020–2026，267 个过滤后信号）：只做第 1 只、T+3、50/50 → 100 万→509.2 万，年化 27.11%，最大回撤 -10.94%，
  夏普 2.33，胜率 51.1%，盈亏比 2.17，PF 2.27。
- 长历史（2015–2026，357 个信号）：全部信号 100 万→485.5 万（年化 14.68%，MDD -31.25%）；
  只做第 1 只 416.7 万（年化 13.17%，MDD -29.12%）；2015–2019 单笔均值 0.00%、PF 1.00，收益主要来自 2020 年后。

## 4. 相关研究脚本（见 research/）
- `backtest_auction.py`：v3 竞价确认回测（盘后筛出→T+1竞价确认→开盘买；ATR/过热降档）。
- `v3_opt_features.py` / `v3_opt_eval.py`：过滤条件与特征评估。
- `v3_opt_grid_pl.py`：过滤版 0~100 × T+1~T+10 全网格（含盈亏比/PF）。
- `v3_long_eval.py`：2015–2026 长历史验证。
- `portfolio_sharpe.py`：组合资金曲线/夏普。
- `exit_rules_compare.py`：退出规则对照（A 盘中触价 / B 收盘确认 / B2 收盘+移动 / C 固定 T+5）。

> 历史回测不代表未来；过滤条件来自多组合筛选（样本内），先小仓/纸面验证。
