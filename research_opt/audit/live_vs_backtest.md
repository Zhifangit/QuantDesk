# QuantDesk v3 实盘链路 vs 研究回测口径审计

- 审计对象：`C:\QuantDesk` 当前部署代码，`git HEAD = 2a4b4e6`（“云平台改造版”）。
- 审计方式：只读代码 + 以 `sqlite3 URI mode=ro` 只读查询 `data/quant.db`；未修改生产代码、未重启服务、未提交。所有复现脚本在 `research_opt/audit/` 下（`_q1.py`…`_q15.py`，可逐个用 `C:\TradingAgentsCN\vendors\python\python.exe -X utf8` 重跑）。
- DB 快照时间：2026-12-20 15:05–15:30（周日，最近交易日 2026-12-18）。
- 结论先行：**“盘后选股 → 次日竞价 → 买入 → 持有/卖出”这条实盘链路与现有回测不是同一套口径；实盘甚至在当前数据下没有任何可执行的竞价买入信号，台账也为 0，研究里 T+3 的收益无法从实盘台账得到验证。**

---

## 0. 最重要的发现（按对“策略收益真实性”的影响排序）

| # | 发现 | 关键实证 |
|---|---|---|
| **1** | **候选池与排序口径根本不同：实盘先按 `score_raw` 取 top10 再让 LLM/闸门定档；回测先在全市场算买入档，再按“level 优先 + score”取 top10。** 实盘 top10 里落入观望的票会直接消失，榜外/预备池里大量买入档根本不会被竞价检查；回测则每天都能从全市场“凑满”10 个买入档。 | DB：v3 盘后 12-11～12-17 共 60 个榜单名额，最终只有 **3 个** 买入档（603915、601216、601918，全部“轻仓尝试”，0 个“满仓猛干”）；12-15～12-18 连续 4 个交易日盘后买入档为 **0**。对照：`v3_trades_features.csv` 回测 2307 笔中“满仓猛干”93 笔(4.0%)，每日最多 6 笔成交、均值 1.88 笔。 |
| **2** | **市场温度计实盘与回测公式不同，实盘被“冰点禁买”清空而回测照常出信号。** | 12-18：实盘 `market_temp.compute()` = **28.8（冰点）** → `score_and_level` 把所有买入档降成“观望”；回测 `backtest_auction.market_temp_history()` = **49.8** → 允许“轻仓尝试”。12-15/16/17 实盘复算为 27.2/15.1/25.1（均<30 禁买），回测为 48.4/39.7/50.2（均≥30，12-17 甚至≥50 允许满仓）。12-18 实盘 `mkt_adj=-6`（严格 `>-6` 不通过），回测 `mkt=-2`。 |
| **3** | **回测所谓“次日竞价验真”实际是“开盘价落在买区上半部”：所有成交的开盘 gap 仅 0.00%–0.50%，不是 UI 宣称的“高开 2%–7% 且放量”；`vr` 在回测里被写死成 0.01，在实盘里也只影响“出手 vs 谨慎出手”，不决定买不买。** 且实盘 9:25–9:30 才知道竞价结果，再用同一开盘价成交，存在不可实现的执行前视。 | `v3_t1_t10_trades.csv`：2307 笔 gap 均值 0.231%、中位 0.21%、min 0 / max 0.50；≥2% 的 0 笔；tag 只有 zone_full 99 / zone_light 2208；`vr` 全为 0.01。`auction.py:182-184, 233-268` 中 `auction_open_lo` 只在“可试探”里用到。 |
| **4** | **回测没有实盘刚加的三道信号过滤、EPS 加分、ST/市值/换手/涨跌停过滤，也没有 LLM；`v3_long_eval.py` 是在“已按 level+score 选出的 top10 且已经竞价成交”的样本上事后过滤，不是实盘“先过滤再取 top10”。** | 2020–2026 的 2307 笔回测交易中满足 `vr≥2 & pos60≤0.9 & amt_pct≥50` 仅 **267 笔（11.6%）**；2015–2026 长表 3881 笔经同一 mask 后为 **357 笔**（`v3_long_filtered_trades.csv`，其中 `rk==1` 305 个买入日）。`v3_long_eval.py:69-72` 的 `keep/rk` 都在成交之后算。两组过滤样本中满仓分别只有 12 个（267 笔组）和 16 个（357 笔组），而实盘 v3 从未产出满仓。另：`screener.py:214-216` 注释的 53.6%/1.82/2.09 是 **T+5** 指标（复算 267 笔 T+5 完全吻合，357 笔 T+5 为 52.1%/+1.42%/PF1.64），不是研究实际采用的 T+3（267 笔：50.9%/+1.56%/PF2.02；357 笔：51.3%/+1.17%/PF1.68）。 |
| **5** | **台账结构性为空；系统当前完全没有 T+3 的实盘提示或执行。** `ledger`/`auction_hist` 均为 0 行，29 次 `run_pipeline` 没写入任何一笔。原因不是“还没到期”，而是 `ledger.check_day` 只认 `auction_hist` 中“出手/谨慎出手”的记录，而 `auction_hist` 只在用户 **9:25–9:30 亲自打开竞价页并点“验真竞价”** 时才写。 | `ledger.py:119-155`（要求 auction_hist + 只认 postmarket 买入档）；`auction.py:180, 232-233, 294-306`；`app.py:606-607`（check_day 只在跑批开头调一次）；`auction_hist` 0 行、`ledger` 0 行；`task_runs` 最新 29 次。台账只有 T1/T5、`fee=0.0`，无 T+3。 |
| **6** | **重复跑批会覆盖/清空当日有效数据，破坏可复现性；`superseded` 还会跨日期污染历史。** 12-20（周日）10:03 的跑批写回了 12-18 的 screen 结论，11:27 的跑批把 12-18 的 `screen_picks` 清空并把当日 17 条 screen 结论全部标 superseded；现在“最新榜单”其实是 12-17 的。 | DB：`screen_picks` 无 12-18、最大日期 12-17；`conclusions` 有 12-18 screen 17 条全部 `superseded=1`；12-18 的 `rescreen_pm` 13 条 `updated_at` 到 12-20 11:31；`quantdb.py:858-878`（`mark_superseded` 不限定 date）；`app.py:617-627`（`clear_picks` 后即使 picks 为空也照写/照标）。 |
| **7** | **看板会长期展示过期“买入档”：watchpool/rescreen 来源的旧结论不随掉榜失效，也没有过期隐藏。当前 `latest_conclusions` 仍有 17 条 12-11～12-15 的“轻仓尝试”被当作每只票的最新结论展示（其中仅 2 条是 rescreen，其余是 watchpool/watchlist）。** 这些票不在竞价范围、不进台账，但用户会在总览看到。 | `_q13.py`：17 条 buy-level 最新结论，日期 12-11/12-14/12-15；`app.py:973`（overview 用 `latest_conclusions` 不按版本/日期过滤）、`app.py:1005` 只加 `data_stale` 标记不隐藏；`quantdb.py:836-855`。 |
| **8** | **卖出/持有端对“真实持仓”缺盘中提示**：`reassess` 的 `hot` 只保留 `codes ∪ 最新screen_picks`，`settings.holdings` 中不在自选/榜单的票（如 603236）得不到盘中“立即止损”；`_build_holding_rows`/`_sim_playbook` 只读模拟盘持仓。实盘持仓只有盘后跑批时的 `below_sl` → “立即止损”。 | `reassess.py:99-107`；`app.py:1995-2002`（只 `sim_holding`）；`app.py:193-211`；DB：`codes=603667,603868`，`holdings=603893,603236,603667`，603236 在 `latest_conclusions` 有 12-18 holding 观望但不在 codes/picks。 |

---

## 1. 实盘完整决策链（代码事实）

### 1.1 什么时候跑

- **没有任何自动调度**：`app.py:720` 日志“手动跑批（盘前/盘后各点一次，无自动调度）”；只有在 `POST /api/run`（`app.py:2291-2300`）时 `_run_bg()` 开后台线程跑 `run_pipeline(session, do_screen)`。`/api/auction` 在没有 `refresh=1` 时只读缓存，不重算（`app.py:1159-1170`）。
- `session = body.session or _auto_session()`（`app.py:2298`）；`_auto_session`（`app.py:2275-2284`）：工作日 9:25–15:04 判 `intraday`，其余（含周末、15:05 后、节假日）判 `postmarket`。**session 只影响落库的 session 字段和部分 UI，不改变 `run_pipeline` 里 `screener.screen()` 的算法**（它固定 `live_features=False`、不做时段归一）。在盘中点 `/api/run` 会用“快照补的合成 bar”算分且不归一，属于另一条有问题的路径（见 B7）。
- 真正的盘后批流程（`app.py:515-701`，按顺序）：
  1. `spot_snapshot`（523）、`backfill_watch`（527）、`sync_rs_universe`（533）、`sync_eps`（539）、`sync_bench`（544）、`sync_ext`（546）、概念/罗盘/情绪/暗盘/行业同步（551-591）、`sync_watchlist`（592）；
  2. `finalize_today_from_tencent`（595，收盘后用腾讯 OHLC 定稿当日 bar）、`patch_today_from_spot`（601，缺失的用快照补合成 bar，`is_synthetic=1`）；
  3. `data_quality_check`（604）；
  4. **`ledger_mod.check_day(db, latest_trade_date)`（606-607）—— 在当日分析/写 conclusions 之前**；
  5. `data_date = latest_trade_date(db) or today`（611）；
  6. `targets = watchlist`（612）；`do_screen` 时 `picks = screener.screen(db)`（615），`clear_picks(data_date)` + `save_pick(...)`（617-620），`mark_superseded(data_date, [p.code for p in picks])`（623），再把 **不在自选里的 picks** 以 `source='screen'` 加入 targets（628-629）；
  7. `watchpool`、`trendpool` 筛选结果以 `source='watchpool'` 入 targets（632-640）；
  8. `settings.holdings`（641-644）→ `source='holding'`；`sim_holding`（646-648）→ `source='sim'`；当日 `session='intraday'` 且买入档的结论（651-665）→ `source='rescreen_pm'`；
  9. 逐只 `score_and_level(db, code, name, cat, session=session, source=src)`（670）+ `save_analysis`（673）；
  10. 再次 `data_quality_check`，`task_finish`。

> 关键点：`score_and_level` 对 **watchlist / screen top10 / watchpool top10 / trendpool top10 / holdings / sim / 盘中 rescreen 买入档** 全都做 LLM 定性。且 `save_analysis` 的 `source=='watchlist'` 才 `add_code`（`app.py:341-342`），watchpool/trendpool 不入自选池 → 不进竞价范围。

### 1.2 `screener.screen`：候选、过滤、排序（`screener.py:37-273`）

1. 读设置（41-45）。当前 DB：`screen_top_n=10`、`fmv 100–99999`、`price 0–99999`、`turnover 0.5–20`、`screen_ytd_max=0`、`screen_big_day_min=5`、`screen_vr_min=2`、`screen_pos60_max=0.9`、`screen_amt_pct_min=50`。
2. **SQL 预筛（63-72）**：`spot JOIN ext_quote`，只保留 `00%`/`60%`；名字不含 ST/退/S；`float_mv`、`turnover`、`price` 在区间；`abs(s.pct) < 9.75`。**估值/换手/价格/涨跌停都是前置硬过滤，发生在任何打分和 topN 之前**；不看 `screen_amount_min`（注释 50-55 明说该设置已废）。
3. 对候选并发 `sync_code` 拉日 K（77-78）。
4. `lt = latest_trade_date(db)`；盘中 9:25–15:05 把 `min_valid` 放宽到上一交易日，其余 `min_valid = lt`（87-103）。
5. **全市场成交额分位 `_mkt_amt_pct`（104-114）**：`SELECT amt FROM emo_daily WHERE amt IS NOT NULL ORDER BY date DESC LIMIT 251` → 升序 `_avals`，`_cur_a=_avals[-1]`，`_hist_a=_avals[:-1]`，`100*count(hist<=cur)/len(hist)`，要求 `len(_avals)>=30`，否则 `None`。
6. 逐只候选（117-264）：
   - `get_kline(code, 400)` → `compute_features`（121, 140）；
   - 只有 `rescreen` 传 `live_features=True` 时才用实时 spot 价补临时 bar（124-139），只有该路径在 9:25–15:00 做 `vol_ratio/时段进度` 归一（143-162）；**盘后批没有归一**；
   - `f['date'] < min_valid` → 真滞后剔除（163-165）；
   - `ytd_allowed`（166-169，默认 limit=0 全放行）；
   - `mode`：`trendpool`（182-191）/ `watchpool`（192-204）/ 主榜 `else`（205-231）；
   - **主榜（默认）**：先 `big_day_20` 必须为真（或当日实时涨幅≥5%，仅盘中当时有效）；然后**三道过滤**：
     - `vol_ratio >= screen_vr_min(2)`（223-224）
     - `pos_in_60d <= screen_pos60_max(0.9)`（225-226）
     - `_mkt_amt_pct >= screen_amt_pct_min(50)`（227-228）
   - `_eff_pct` 涨停/跌停剔除 `abs>=9.75`（229-231）；
   - **EPS 软加分**：`get_eps(code)>0` → `f['score_raw'] = min(100, score_raw+1)`（232-235）；`score_detail` 不自动同步（`score_and_level` 才会写 `eps_bonus`）；
   - 再核 `ext_quote.float_mv/turnover`、`f['close']` 价格区间（236-246）；
   - `fac = factors.compute_factors`；`score_adj = clamp(score_raw + fac.score_adj)`（247-248），`score_raw` 与 `score_adj` 同时进结果 dict（255）；
   - 追加 dict（250-260）。
7. **排序 `scored.sort(key=-score_raw)`（267），`picks = scored[:top_n]`（268）**。注意：是在 **level/LLM 之前**，且只看 `score_raw`，不看 `score_adj`、不看 `action`、不看 `rr`。`top_n` 被 `min(..., 50)` 限制（46）。
8. 每个候选在循环内 `try/except: continue`（261-264）——单只失败静默跳过，若全部失败则返回 `[]`；`run_pipeline` 对此没有“0 个视为异常”的保护（见发现 6）。

**三道过滤位置结论**：实盘在 **`screener.py:214-228`、逐候选、排序与 topN 之前**；`watchpool/trendpool` 不使用这三道（它们有自己的三/四条）。研究 `v3_long_eval.py` 是在 **top10 且竞价成交之后** 才 `mask = vr>=2 & pos60<=0.9 & amt_pct>=50`（69-71）。两者不是同一选择集。

### 1.3 `score_and_level`：从分数到档位（`app.py:117-319`）

调用顺序（当前部署版本）：

1. （可选）`sync_code`；`get_kline(code,400)`；`compute_features(kl)`；`intraday=True` 时 `engine.normalize_intraday(f)`（131-137）。
2. **LLM**：`intraday and reuse_llm` 先找同日同版本的 `basalt_view`（139-153）；否则 `basalt_brain.analyze(code, name, f, kl)`（154-160）。异常则 `fallback=1`、`view='中性'`、`confidence=40`、`risk=0.65`（159-160）；`bj is None` 时 `view=view or '中性'`、`confidence=55`、`risk=0.6`（161-163）。
3. `fac = compute_factors(db, code, mode='intraday' if intraday else 'postmarket')`（168）；`f['score_raw'] = f['score']`（169）；**EPS>0 再加 1**（170-182，写 `eps_bonus`）；`f['score_adj'] = clamp(score_raw + fac['score_adj'])`（184）。
4. 计算 `resonance`（186）、`conf_band = engine.confidence_band(f)`（188）、`zones = f['zones']`（189）。
5. 持仓判断 `below_sl`：只有 `code in holdings`（`settings.holdings ∪ sim_holding`，107-114）才查最近一条 `conclusions.sl` 与 `f['close']`（盘中用 spot 价）比较（190-211）。**非持仓/未在 holdings 的票永远 `below_sl=False`。**
6. 读阈值（212-216，当前 DB：82 / 70 / 60 / 1.4 / 0.9）。股票价格取整到 2 位（219-229，注意 `z` 与 `f['zones']` 同对象被就地改写，但 `rr_now/rr_zone` 是取整前算的）。
7. **`engine.final_level`（230-235）**（`engine.py:680-718`）：
   - `below_sl` → **立即止损**；
   - `band_hi < 40` → 观望；
   - 满仓：`band_hi >= 85` 且 `score_raw >= thr_full_score(82)` 且 `view=='乐观'` 且 `confidence >= 70` 且 `risk <= 0.55` 且 `rr_now >= thr_full_rr(1.4)` 且 `mkt_adj > -6` → 满仓猛干；
   - 轻仓：`band_hi>=40` 且 `score_raw >= thr_light_score(60)` 且 `(rr_now >= thr_light_rr(0.9) or rr_zone >= 2.0)` → 轻仓尝试；**轻仓不要求 LLM 乐观/信心**；
   - 否则观望。
8. `band_veto` 只写 rationale（236-239）。
9. 若 `满仓` 且 `not fac['mkt_ok']`（罗盘无数据）→ 轻仓（240-242）。
10. **`apply_view_override`（243-247，`engine.py:661-676`）**：`view=='悲观'` 且非持仓且当前是买入档 → 观望；持仓且悲观 → 观望（不是立即止损）。
11. **ATR>6%** 的满仓 → 轻仓（252-258）。
12. **过热**（`engine.is_overheat`: RSI6≥80 或 pos60≥0.95 或 chg20≥25%）：满仓→轻仓；轻仓→观望（259-264）。
13. **温度计**（266-281）：`market_temp.compute(db).score`；`apply_temp_cap(level, t, intraday=intraday)`（`engine.py:405-422`）：
    - `intraday=False`（盘后）：`t<30` → 买入档全部观望；`t<50` → 满仓降轻仓；
    - `intraday=True`：只在 `t<50` 时把满仓降轻仓，不用昨日冰点把轻仓打成观望。
14. 生成 `action/rationale`（282-303）：收盘后 `action = zones.action`；`level=='观望'` 则强制“观察（暂不参与）”；`level=='立即止损'` 则“止损离场”。**注意 `zones.action` 用 `RR_ACTION=2.0` 判“现价可买”，而 `final_level` 轻仓只要求 `rr_now>=0.9` 或 `rr_zone>=2.0`——会出现 `level=轻仓尝试` 但 `action=等回踩/不参与` 的票。**
15. `lookahead = is_lookahead(f['date'], now)`（304-306）；若该日 `kline.is_synthetic=1` 再把 lookahead 置 1（307-315）。
16. 返回 `features/basalt/factors/level/action/zones/...`（316-319）。

**LLM 影响小结**：LLM 的 `view/confidence/risk` **只对“满仓猛干”是必要条件**；轻仓由 `score_raw+rr` 公式决定，只被“悲观 → 观望”和后续 ATR/过热/温度闸门影响。LLM 失败（fallback）时 `view=中性`，因此**永远不会给满仓**，但仍可能给轻仓。`backtest_auction` 完全没有模拟 LLM：满仓用“band_hi≥85”代理（见 §3/§5），悲观否决也没模拟——这是“回测有 93 个满仓、实盘 v3 一个满仓都没有”的直接原因之一。

### 1.4 竞价判定（`auction.py:140-310`）与前端

- 入口：`GET /api/auction?refresh=1` → `check_auction(db)`（`app.py:1159-1185`）。**只有 `refresh=1` 才跑**；无定时任务（`loadAuction()` 只在切到“竞价策略”页或点“验真竞价”按钮时调用，`static/index.html:313, 326, 335-339`）。
- `WINDOW = ((9,25),(9,30))`（`auction.py:11`）；`in_window` 要求是交易日且 `9:25 <= (h,m) < 9:30`（14-21）。**9:30:00 起不再算竞价时段**。
- 范围（152-165）：
  - `conclusions = latest_conclusions(db, engine_version='v3.0')`（**excludes `superseded=1`，且每代码只取最新一条**，postmarket 优先于 intraday）；
  - `watch = SELECT code FROM codes`（当前仅 2 只）；
  - `picks = SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks)`（当前是 **12-17 的 10 只**，不是 12-18；`MAX(date)` 不检查是否等于最新交易日）；
  - `hot`：`code in watch`（**不管 level**）或 `c['level'] in ('满仓猛干','轻仓尝试')`（picks 里的票），且 `c` 必须出现在 `latest_conclusions` 里（无最新结论/已 superseded 的跳过）。
- 当前 DB 实际 `hot`（`_q12.py` 复算）：只剩 **603667（观望）、603868（观望）** 两只自选；12-17 picks 里 000811/601799/603355/603596/603626 已 superseded 不在 `latest_conclusions`，其余 000026/000088/000700/000837/603893 都是“观望”。**因此下一次竞价不会有任何“出手/谨慎出手”。**
- 数据：`_spot_now` → `datalayer.spot_map_cached(db)`（32-47）读 spot 缓存，必要时直接 akshare 现拉（不回写）；`_tencent_open(codes)` 批量拉腾讯 `f[5]`（今开）作为 9:25 竞价价；失败/空则回退 `s['price']`（204，备注 `price_source` 291）。
- `base`：`kline` 中 `date < today` 的最近一根（191-194），用其 `close/amount` 作前收和“前日全天额”；`gap = px/base_px-1`（205）。
- `vr`：**只在 `valid` 时算**，`vr = spot.amount / prev_amt`（208-217）；`thr_vol = auction_vol_ratio/100 = 0.01`（184）。注意这里的 `vr` 是**额比（当日累计成交额/前日全天成交额）**，与 screener 的 `vol_ratio`（当日量/前5日均量）不是同一个东西。
- `gap >= thr_hi(7%)` → 观望（234-235）；否则 `signals.price_verdict(c['level'], px, buy_lo, buy_hi, sl, tp1, pct=gap, vr=vr, vr_ok=0.01, vr_strong=0.015, gates_ok=_gates_ok(...), max_chase_px=max_chase, cur_level=level, overheat=_over)`（237-242）。
- `_gates_ok = engine.full_gates(features+score_raw+mkt_adj, thr_full_score=82, temp=temp)`（66-69, 228）：`score_raw>=82 & band_hi>=85 & mkt_adj>-6 & not overheat & temp>=50`。
- 结果映射 `_map_signals`（72-83）：`zone_full → 出手`；`zone_light` 或（`over_buy` 且 verdict=`轻仓尝试`）→ `谨慎出手`；`chase_abort` → 观望；**其余（包括 `zone_weak`、`below_zone`、`stop`、`tp1`、`overheat_block`、`level_block`、`watch`）一律观望**。即：`signals.price_verdict` 在 `zone_weak` 时说“轻仓尝试/现价可买（轻仓）”，到竞价页被**丢掉**。
- 过热：`_over` 若为真且 verdict 仍是买入 → 观望（229-231, 245-248）。
- 温度：`_temp < 50` 且 verdict=='出手' → '谨慎出手'（249-251）。
- 实时大盘 `live_market.index_now()`：`<=-1.5%` 买入档→观望；`<=-0.7%` 出手→谨慎出手（252-257）。
- **可试探**：结论非买入档、verdict 仍观望、未过热、`2% <= gap < 7%`、`vr>=0.01`、未 over_buy、且实时大盘 > -1.5%（或 None）→ verdict='可试探'。注释明确“仅竞价页展示用，不改结论档位、不进台账、不下单”（258-268）。`auction_hist` 会把它存为 verdict='可试探'，但 ledger 只认 出手/谨慎出手。
- 落库：只有 `valid` 时才 `INSERT OR REPLACE auction_hist(code,date,amount,verdict,tag,gap_pct,vol_ratio,px,level,sig_date)`（294-306）；`sig_date=base_date`（前一根 K 线日）。**非 9:25–9:30 的刷新不写任何记录，只给出“非竞价时段”行。**
- 返回前按 出手→谨慎→可试探→其它 排序（308-309）。

**竞价到底在什么价格上买？** `signals.price_verdict`（`signals.py:118-155`）：
- `zone_full`（出手）需同时：`px` 在 `[buy_lo,buy_hi)` 且 `zp>=0.5` 且 `gap>0`（strong）**且** `vr>=vr_ok(0.01)` **且** `gates_ok` **且** `level in BUY_LEVELS`；返回 verdict='满仓猛干'。
- 否则只要 strong → `zone_light` → verdict='轻仓尝试' → `_map_signals`='谨慎出手'。**不需要 `vr>=vr_ok`**（回测里 vr 恒为 0.01 才显得总满足）。
- `px>=buy_hi` 时 `over_buy`：只有原 `level=='满仓猛干'` 且 `gap>0` 且 `vr>=vr_strong(0.015)` 才'轻仓尝试'→'谨慎出手'；但由于 `buy_hi = close*1.005`、`max_chase = buy_hi*1.01≈close*1.015`，只有 `buy_hi ≤ px < buy_hi*1.01` 才走得到，即 gap 约 0.5%～1.5% 的窄带；gap 2%–7% 的 `over_buy` 会先被 `chase_abort` 截成观望。**`auction_open_lo=2.0` 在买入判定里根本没被用**；UI 文案（`static/index.html:347,354`：“高开 2%~7% 且放量，或回踩进买区 → 出手”）与代码不符。
- `zone_weak`（区内弱势）在 signals 里对买入档返回'轻仓尝试'，但 `_map_signals` 映射为观望 → 竞价不买。
- `below_zone`（跌破买区下沿）→ 观望（“取消计划”）。

### 1.5 买完之后：卖出/持有（实盘侧）

- **没有 T+3 逻辑**：全仓库检索 `T+3` 只出现在 `ledger.py` 的导出表头（369, 403）和 `v3_long_eval.py` 的研究脚本里，`app.py`、`engine.py`、`signals.py`、`auction.py` 都没有。
- 实盘持仓的实际表现：
  1. `run_pipeline` 把 `settings.holdings`（当前 `603893,603236,603667`）作为 `source='holding'` 目标（642-644），`score_and_level` 在 `below_sl`（**仅用最近一条 conclusions.sl 与 `f['close']` 比**，盘中用 spot 价）时给 `立即止损`（190-211）。**盘后批一天才一次**，且 `below_sl` 只在 `session='intraday'` 时用 spot 价；盘后批用 K 线 close。没有盘中止损监控。
  2. 盘中页面：`/api/reassess`（`app.py:1188-1227` → `reassess.reassess_all`）对 `latest_conclusions` 里 **且 `code in codes ∪ 最新screen_picks`** 的票算 `signals.price_verdict(..., is_holding=...)`（`reassess.py:99-107, 266-278`）；跌破 sl 给“立即止损”。**不在自选/榜单的 holdings 不会出现在这张表**（如 603236）。
  3. 模拟盘：`/api/sim` 的 `playbook = _sim_playbook(buy_price, px, sys_sl, tp1, trail_sl, level, action)`（`app.py:1951-1992, 2130-2143`）——优先级：破止损→“止损离场”；到 tp1→“止盈落袋”；移动止损保本→持有；判定转差且浮亏→“减仓观察”；转差但盈利→“持有·盯保护位”；否则“持有观察”。**只有 sim_holding 有这套提示；`trailing_stop=0`（关闭），所以移动止损不参与。** 其中 `sys_sl/tp1` 取该股最新 conclusions（任意 source），`level/action` 亦然。
  4. `_build_holding_rows` 只读 `sim_holding`（1995-2023）→ 盘中重估页的“持仓应对”卡片也不含真实 holdings。
- **`ledger.check_day`（`ledger.py:113-155`）** 只对 `session='postmarket'` 且 `level ∈ {满仓猛干,轻仓尝试}` 的 conclusions 构造台账（**没有按 source 过滤，watchpool 的买入档也在候选里**）；但必须：
  - 找到 `auction_hist WHERE code=? AND sig_date=c.date ORDER BY date DESC LIMIT 1`，且 `verdict ∈ ('出手','谨慎出手')`；否则 `continue`（129-139）；
  - `entry_px = auction_hist.px`（竞价价），没有记录就用不了；
  - `_judge_one` 从信号日之后的 K 线取最多 6 根，过滤掉 `is_bar_final=False` 的（`ledger.py:49-61`）；entry 默认 `b0.open`，有 override 用竞价价（71-73）；**`fee=0.0` 写死（76）**；停牌跨度 >10 天丢弃（64-70）；
  - 只产 `T1`（`_row(1,'T1')`：sub=win[:2]，即买入后第 2 个交易日收盘）和 `T5`（`_row(5,'T5')`：sub=win[:6]）——**没有 T+3**；`ret_pct=(sub[-1].close/entry-1)*100`，不扣费、不模拟止盈止损成交（只标记是否触达）；`entry` 为竞价价，收益是“竞价价→第 N 日收盘”。
  - `check_day` 只在 `run_pipeline` 里调用（`app.py:606`），且 `check_date=latest_trade_date`；需 `conclusions.date < check_date`。**没有任何回填/补跑入口**（`qt` 工具/`/api/ledger` 只读）。
- 台账统计 `ledger.stats`（185-210）只用 `lookahead=0` 的 T1/T5；`fee_pct=0.0`；不按 engine 版本过滤（v2 旧样本混入，若有数据）。
- `ledger` 为空的最直接原因：`auction_hist` 是 0 行（见 §0-5）。这意味着**实盘至今没有任何一笔可记账的“竞价确认成交”**——不是“T+5 未到期”，因为连 T1 都没写过。

---

## 2. 实盘 vs 回测：逐项对照表

| 维度 | 实盘（当前部署） | 研究回测（`backtest_auction.py` / `backtest.py` / `v3_long_eval.py`） | 一致? | 影响 |
|---|---|---|---|---|
| 股票池 | `spot JOIN ext_quote`：00/60、非 ST/退/S、流通市值 100–99999 亿、换手 0.5–20%、价格 0–99999、`abs(pct)<9.75`（`screener.py:63-74`） | `kline` 全部 60/00 代码（含 ST/退市前样本、无市值/换手/价格过滤、无涨跌停剔除）；`backtest_auction._load` 只要求 ≥260 根（`backtest_auction.py:151-159`） | 否 | 回测含大量实盘永远不买的票；survivorship（只含当前仍在库的票） |
| 三道信号过滤 | 逐候选、topN **之前**（`screener.py:214-228`） | `backtest_auction._signal_on` **完全没有**；`v3_long_eval.py:69-71` 在 top10+竞价成交**之后**再 mask | 否 | “267 笔”不是实盘选出的集合；实盘 top10 与回测 top10 不同 |
| `big_day_20` | `engine.py:170`：`(close.pct_change().tail(20)>=0.05).any()`；主榜要求为真；另有“盘中实时涨幅≥5%”替代（`screener.py:211-213`） | `backtest.py:109`：`(c.pct_change()>=0.05).rolling(20).max()`；`_signal_on` 要求为真（186） | 基本一致（postmarket）；research 无“实时≥5%” | 低 |
| `vol_ratio` | 当日 volume / 前 5 日均量（`engine.py:109-110`），`round(2)` 后再与 2 比；NaN/异常→0 或 1.0 | `backtest.py:79-81` 同式，但保留未 round 值比较，NaN/inf→1.0 | 近似、边界不同 | 回测 2307 笔中 `vr` 落在 [1.995,2) 的 2 笔：实盘 round 后算通过、研究 raw 不通过；`vr` 通过数 507(live round) vs 505(raw) |
| `pos_in_60d` | `engine.py:152-154`：`(close-lo60)/(hi60-lo60)`，四舍五入 3 位并 clamp[0,1] | `backtest.py:103` 同式未 round→`_r(...,3)`（145） | 边界不同 | `pos60` 落在 (0.9,0.9005] 的 12 笔：`round(3)<=0.9` 通过 1661 vs raw 1649，实盘略松 |
| 全市场 `amt_pct` | 最近 251 行 `emo_daily.amt`（去 NULL），当前值 vs 前 250 行 `<=` 占比；`len>=30`；不校验最后一行的日期是否=最新交易日（`screener.py:104-114`） | `v3_opt_features.py:78` / `v3_long_eval.py:59-63`：`amt.rolling(250, min_periods=60).apply(x<=x[-1])`（**含当前值**、满 250 才稳、min 60） | 否（差 1 个样本） | 实盘比研究低约 0.4pp；1230 个信号日中 1 日（2023-07-12）跨过 50；对应 3 笔交易（1494 vs 1491 通过）。emo 延迟时会拿昨日 amt 当“当日”；缺失值被 SQL 过滤缩小窗口 |
| EPS 加分 | `eps>0 → score_raw+1`（`screener.py:232-235`、`app.py:170-182`），参与**门槛与排序** | `backtest.py` 的 `score` 是纯 `quant_score`；`backtest_auction._signal_on` 直接用 `fr['score']`；`v3_*` 特征无 EPS | 否 | 实盘门槛对 EPS>0 的票实际是 81/59；回测是 82/60；排序也被改变（+1 可把票推进 top10） |
| 市场温度 | `market_temp.compute`（`market_temp.py:58-147`）：7 项权重 20/20/20/15/15/10/10（red、zt-dt、maxboard、zbr 反向、amt、lb、散户情绪），`hist=最近260行`（含当日），逐项按各自分母归一后再除总权重 | `backtest_auction.market_temp_history`（45-84）：5 项权重 .20/.15/.12/.13/.10，**缺 lb 与散户情绪**；`maxboard = mb/7*100`（不是分位）；`zt-dt` 和 `amt` 用**全历史 expanding** 分位；`zbr` 也是全历史 | **否** | 12-18：实盘 **28.8（冰点，禁买）** vs 回测 **49.8**；12-15/16/17：实盘 27.2/15.1/25.1（全禁买）vs 回测 48.4/39.7/50.2（可轻仓/12-17 可满仓） |
| `mkt_adj`（大盘因子） | `eypai.market_factor(mode='postmarket')`（`eypai.py:127-204`）：罗盘 `rate≥70 +5 / 20~40 -4 / <20 或 veto -8` + 炸板率/量能/IF 基差分位（`hist=最近260行`，含当日）→ clamp ±10；缓存按 (eypai_max, emo_max)；取 `eypai_daily` 最新一行，不校验其日期 | `mkt_history`（87-126）：只复刻炸板率/量能/IF 基差三项（expanding 分位），**罗盘 rate/veto 无法历史还原被丢弃**；clamp ±10 | **否** | 12-18：实盘 **-6**（得分率31% -4、量能分位2% -2）vs 回测 **-2**；`full_gates` 要求 `mkt_adj > -6`，实盘 -6 不通过，回测 -2 通过 |
| 满仓的 LLM 门槛 | `view=='乐观' & conf>=70 & risk<=0.55` 且 `rr_now>=1.4` 等（`engine.py:709-713`） | 无 LLM：`score>=82 & band_hi>=85 & rr_now>=1.4 & mkt>-6 & temp>=50`（`backtest_auction.py:197-199`）；`overheat=False` 传给 price_verdict | **否** | 回测 93 个满仓(4.0%)；实盘 v3 0 个满仓，且 `view=='悲观'` 对轻仓的否决也没模拟 |
| 轻仓门槛 | `score_raw>=60 & (rr_now>=0.9 or rr_zone>=2.0)`，`band_hi>=40`；Δ LLM 悲观→观望；ATR/过热/温度闸门 | 同分/同 rr/band，但无 LLM 悲观、无 `thr_full_rr` 设置读取（常量 1.4/0.9） | 近似 | 实盘 DB 设置 `thr_full_rr=1.4/thr_light_rr=0.9` 目前与常量一致；但 DB 若改设置，回测不同步 |
| `full_gates` | `score_raw>=82 & band_hi>=85 & mkt_adj>-6 & not overheat & temp>=50`（`engine.py:367-382`）；只在竞价/重估/重筛作 `gates_ok` 用，不是 `score_and_level` 内 | `_auction_verdict` 里 `gates_ok = score>=82 & band_hi>=85 & mkt>-6 & temp>=50`（246-248，**未含 not overheat**，依赖 `_signal_on` 已剔除） | 近似 | 一致部分：用于区分 出手/谨慎出手；差异：实盘 `score_raw` 含 EPS，回测不含 |
| 降档顺序 | `final_level` → mkt_ok → 悲观覆盖 → ATR>6 → 过热 → 温度（盘后 t<30 全禁、t<50 禁满） | `_signal_on`：先 temp<30 return None；再 big_day；band；满仓（含 temp>=50）/轻仓；再 ATR→过热（满→轻、轻→None）。**没有“轻仓遇 temp 30~50 降级”，只有满仓的 temp>=50；无 mkt_ok 降级、无悲观覆盖** | 部分 | 见温度差异；实盘盘后 `apply_temp_cap` 对轻仓的 t<30 禁买与回测一致（但数值不同） |
| `price_zones` 字段 | `compute_features` 有 `hi20_fresh`（`engine.py:97-108,131`），`price_zones` 用它把 `tp1` 压到 `min(tp1, close*1.08, hi20*0.995)`（573-575）；有 `ma10_prev/mean9_prev/close_10ago`（146-151） | `backtest.compute_features_frame` **没有 `hi20_fresh`**（`backtest.py:49-164` 无此列）→ `fr.get('hi20_fresh')` 恒 None；`ma10_prev/mean9_prev/close_10ago` 有（100-101,108）但 `price_zones` 并不用它们（只用于 `pullback_floor/dynamic_buy_lo` 展示） | **否** | 对“近3日刚创20日高且冲高回落≥3%、收盘<高点95%”的票，实盘 `tp1` 更低→`rr_now/rr_zone` 更低→可能挡住轻仓/满仓；回测 `tp1` 更高 |
| 价格取整 | `score_and_level` 把 zones 的 buy_lo/buy_hi/tp1/tp2/sl round 到 2 位（`app.py:219-229`）；`rr_now/rr_zone` 用取整前值 | 不取整（`price_zones` 返回值原样）；`_signal_on` 直接用 | 轻微 | 竞价用取整后的买卖区与 sl/tp1，边界可差 ≤0.005 元 |
| topN/排序 | `screener` 按 `score_raw` 降序取前 10（`screener.py:267-268`）；`get_picks` 也按 `score_raw`（`quantdb.py:609`）；rescreen 重排 `score_raw`（`app.py:1462`）；`score_adj` 只展示/不排序 | `backtest_auction.run`：先全市场 `_signal_on` 收集买入档，再 `sort(key=(level满仓?0:1, -score, code))[:10]`（293-294）；`backtest.py` 周频按 `score` 取 topN（320） | **否** | 见发现 1；另 `score_adj` 在 live 不用于排序（v2.2 已改，口径一致的是 raw），但 `conclusions.quant_score` 存的是 **score_adj**（`app.py:327`），与 `score_raw/score_adj` 列名容易混 |
| 竞价范围 | `codes ∪ 最新screen_picks` 中“有最新 v3 结论”的票；picks 里只查买入档；自选里不论档位都查（可出“可试探”）；**watchpool 买入档不在内** | 当日全市场买入档 top10（无自选概念） | **否** | 实盘可买集 = 回测集的极小子集；watchpool 的 23 个买入档(12-11~12-14)从不参与竞价 |
| 竞价价 | 腾讯 `f[5]` 今开；失败回退 spot 最新价（`auction.py:117-137,204`） | `kline.open`（`backtest_auction.py:237`,276） | 近似 | 腾讯 9:25 是否已更新为竞价价待验证；回退“最新价”在 9:25–9:30 可能是昨收/集合竞价参考价→gap 失真 |
| gap 门槛 | `gap>=7% → 观望`；买入实际需 `px∈[buy_lo,buy_hi)` 且 `gap>0`；`thr_lo=2%` 只用于“可试探”；`over_buy` 仅 0.5–1.5% 窄带 | 同 signals 逻辑；`THR_LO=2.0` 同样未用于买入；成交 `gap` 全在 0–0.5% | 代码逻辑一致，但**与策略文案/假设不一致** | 回测/实盘都几乎只在“平开~微高开”买；不是高开 2–7% 追强 |
| 竞价量能 `vr` | 9:25 时 `spot.amount/前日全天额`；`valid` 才计算；spot 缓存可能来自早于 9:25 的快照（`spot_map_cached` 只校验 `ts` 日期与 `data_date`，不校验时分）；只在 出手 vs 谨慎出手 间起作用 | 固定 `vr=THR_VOL=0.01`（245），`vr_ok=0.01`、`vr_strong=0.015`；所以永远“达标”但永不“强” | **否** | 回测完全没验证放量；实盘放量与否也不阻止买入（zone_light 不看 vr） |
| 涨跌停/停牌可成交性 | 买入：`abs(pct)<9.75` 前置剔除；竞价 gap 7% 上限；卖出无任何实盘执行 | 买入：`_auction_verdict` 只要求开盘在买区(gap>0 且<0.5%)→自然不会涨停；卖出/持有 T+3 close：**无停牌/跌停可卖判断**，`_ret_after` 遇停牌日直接 None 丢样本 | 回测缺 | 卖出端乐观；停牌样本被删导致幸存者偏差 |
| 滑点/费用 | sim 实际：买 `max(金额*0.0001,5)`；卖 `max(...)+0.0005*金额`；`fee_pct_of` 展示含 0.05% 滑点=0.12%@5万；`ledger` 恒 0 费 | `backtest_auction` r1/r5 为**毛收益**（不扣费）；`v3_long_eval` 统一扣 `FEE=0.127` 个百分点（单边？见下） | 否 | ledger/实盘不扣费；回测研究扣 0.127%/笔（T+3、T+5 等所有行都减一次）；未按小资金最低 5 元建模 |
| 执行时点 | 9:25–9:30 看完竞价才给 verdict；用户看到后最早 9:30 后下单；实盘没有自动下单 | T 日收盘定档 → T+1 **开盘价**成交（`_auction_verdict` 用 open 当竞价价、`_ret_after` 用 open 当买价） | **否（执行前视）** | 用 9:25 竞价结果决定、却按同一开盘价成交，现实中不可同时实现；9:30 后的成交价可能更高 |
| 退出规则 | 无 T+3。盘后 `立即止损`/盘中 reassess `立即止损`/sim playbook（止盈止损、移动止损关闭）。`ledger` 只记 T1/T5 | `v3_long_eval`/lead `portfolio_lab`：T+3（买入后第 3 个交易日收盘卖），5 仓、50/50、每日 rank1；`backtest_auction` 只输出 r1/r5 | **否** | 研究收益来自一个实盘不存在且无法提示的卖出规则 |
| 组合/仓位 | 设置 `pos_full_pct=50`, `pos_light_pct=50`（DB 已改，默认 100/50）；无自动仓位/槽位；用户手填 sim 数量 | 回测 50/50 权重，最多 5 仓（`v3_long_eval.py:84-107`）；实盘可以同时买多只、无 slots 限制 | 否 | 回测组合收益与实盘可执行组合不同 |
| 持有窗口/样本命名 | ledger `T1` = 买入后第 2 个交易日收盘；`T5` = 第 6 个；`_judge_one` 的 `hold` 是“买入日之后第 hold 个交易日” | r_h 同定义（`_ret_after`: j=i+hold，买日 open→第 hold 个交易日 close）；T+3 = 买后第 3 个交易日收盘，即信号日后第 4 个交易日 | 定义一致（但 live 无 T+3 输出） | 名称易混：T+1 不是“次日卖”，是“买入次日收盘”（T+2 相对信号日） |

---

## 3. 竞价→买入环节的逐问回答

1. **`auction.py` 对哪些票做竞价检查？** `watch = codes`（全部，不论档位）+ `picks = screen_picks 最新 date 的代码`（只取其中 `latest_conclusions` 的买入档）。两者都必须有**当前 v3.0 的、未被 superseded 的**最新结论。当前结果只有 2 只（603667、603868，均观望）。见 §1.4 与 `_q12.py`。
2. **是不是“只买 top10 里且出现在 watchlist 的票”？** **不是**。是 `watchlist ∪ picks` 的并集：自选池的票即使不在 top10，只要结论是买入档就会进竞价；top10 里的票只要是最新买入档也会进（不需要在自选）。但反过来，**不在 top10、也不是自选买入档的票（尤其 watchpool 买入档）永远不会被竞价检查**。当前 picks 是 12-17 的旧名单、且其中 0 只买入档；watch 的 2 只都观望 → 没有可买提示。
3. **`_map_signals` 拒绝哪些？** `zone_weak`（signals 说“轻仓尝试/现价可买（轻仓）”）被映射为观望；`below_zone`、`stop`、`tp1`、`chase_abort`、`watch`、`overheat_block`、`level_block` 全部观望。回测 `_auction_verdict` 用了同一套映射（254-261）——这一点实盘/回测一致。
4. **`gap>=7%` 拒绝**：`auction.py:182-183, 234-235`；回测同样 `THR_HI=7.0`（在 price_verdict 之前由 `gap>=thr_hi` 处理？注意回测 `_auction_verdict` **没有** `gap>=thr_hi` 的显式 check，只依赖 price_verdict；由于 px 远超 buy_hi 时会先 chase_abort → 同样观望。因此结果等价）。但 `gap 2–7%` 对买入档不是“通过”，而是“越上沿不追”；只有观望档才可能显示“可试探”。
5. **`vr` 来自 `spot.amount`（9:25 时是什么口径）**：`datalayer._parse_spot_row` 取 akshare `stock_zh_a_spot` 的“成交额”字段（`datalayer.py:57-68`），`spot_snapshot` 用 `latest_bar_target(now)` 写 `data_date`（701）；9:25 时 `latest_bar_target` 因 `<9:30` 返回上一交易日，所以 `data_date` 是昨日、`ts` 是今日 9:25 的写入时刻。**这个 amount 是新浪快照的“今日累计成交额”**：如果快照是 9:25:xx 拉取，通常是集合竞价成交额（9:25 撮合后）；但若 spot 表里是 **今天更早（如 9:10 或上一交易日盘后）写入** 的缓存，`spot_map_cached` 只校验 `ts` 日期==今天、`data_date==上一交易日`（`datalayer.py:636-650`），会把昨日全天额当成今日竞价额 → `vr≈1.0` 甚至更大，放量门槛失真、`over_buy` 追强也会误开。`check_auction` 自身不强制刷新 spot。**（9:25 时新浪 amount 是否已为竞价额、单位/时点，待实盘验证）**
6. **`_tencent_open`**：`auction.py:117-137`；HTTP 明文批量 `qt.gtimg.cn`，取 `f[5]` 为今开；解析失败/空 → 回退 `s['price']`。9:25 刚过腾讯 `f[5]` 是否已更新为竞价价、以及 fallback 用的是不是最新价，**待验证**；回退价会让 `gap` 与真实竞价价不一致。
7. **`max_chase_px`**：买区上沿×1.01（`engine.py:491-494`）。signals 顺序：stop → tp1 → chase_abort → over_buy → 买区内 → below_zone。实盘/回测都传。由于 chase_abort 在 over_buy 前，越上沿>1% 全部观望。
8. **实时大盘/温度修正**：实盘竞价页在 `_map_signals` 之后再做：过热→观望（229-231,245-248）；`_temp<50` 且出手→谨慎出手（249-251）；`live_market.index_now()` ≤-1.5% 买入→观望、≤-0.7% 出手→谨慎（252-257）；可试探前还要 `_idx is None or _idx > -1.5`（266-268）。回测完全没有实时大盘/实时温度修正，只用了收盘的温度/`mkt` 代理。**回测里没有对应“昨日温度 50.3 但今日开盘跌 2%”这类情形。**
9. **“可试探”只是提示**：是。注释 258-259 明说；不改结论档位、不进台账（ledger 只认出手/谨慎出手）、不下单。会写入 `auction_hist.verdict='可试探'`，仅此而已。

---

## 4. 回测近似偏差清单（`backtest_auction.py` 为主）

| # | 偏差 | 代码/证据 | 方向（对收益） |
|---|---|---|---|
| B1 | **用 T+1 `open` 当竞价价**，但 `_auction_verdict` 需要看到 open 才决定“值得买”；这等价于“先看到 9:25 开盘/竞价结果，再以同一开盘价成交”。实盘用户只能 9:25–9:30 看到 verdict 后于 9:30 后成交 | `backtest_auction.py:237`、`270-277`；`auction.py:204,237-244` | 乐观（强势票 9:30 常高于 9:25；回测按更低价入场） |
| B2 | **`vr` 固定 0.01**，没有任何真实竞价量能；`vr_ok=0.01`、`vr_strong=0.015`，恰好总是“过线但不强” | `backtest_auction.py:41,245,251` | 中性偏乐观（省掉缩量/放量筛选，且让“出手”只由 gates 决定） |
| B3 | **没有涨跌停/停牌可成交性（卖出端）**：T+1 买入由“开盘在买区”隐含不是涨停；但持有到 T+3/T+5 的卖出没有检查跌停/停牌，停牌日 `_ret_after` 直接返回 None → 该 horizon 样本被剔除 | `backtest_auction.py:264-280` | 卖出端乐观 + 样本幸存者偏差 |
| B4 | **没有滑点/冲击成本**，r1/r5 为毛收益；`v3_long_eval` 统一扣 0.127 个百分点/笔（非按金额/最低 5 元） | `backtest_auction.py:312-333`；`v3_long_eval.py:18, 88` | 乐观 |
| B5 | **top10 截断 + level 优先排序**：`cands.sort(level 满仓先, -score)[:10]`——先有“满仓”再取 10，与实盘 screener 的 score top10 完全不同；而回测每日通过竞价的实际只有 1.88 笔，说明“top10”名义大、成交少 | `backtest_auction.py:288-301`、`_q11.py` | 选择性偏差：回测的 10 个候选是“level 最优的 10 个”，实盘是“score 最高的 10 个里的少数” |
| B6 | **三道过滤缺失 / 事后施加**：见 §2。`v3_long_eval.py:69-72` 的 `rk` 是在过滤后的原顺序上 cumcount，不是 live 的“每日第 1 名” | `v3_long_eval.py:69-72`；`screener.py:214-228` | 2020–2026 的“267 笔”与 2015–2026 的“357 笔 + rank1(305 笔)”结论都不能直接外推到实盘 |
| B7 | **无 EPS 加分**；无 ST/市值/换手/价格/±9.75% 前置过滤；池子是“现在还在库”的 60/00 全票 | §2；`backtest_auction.py:151-167` | 回测票池与实盘不同，含未来才知道的幸存票 |
| B8 | **温度/大盘代理公式不同**（发现 2） | `backtest_auction.py:45-126` | 回测温度普遍高于实盘（12-15~18：+20~+25 分），会在实盘“冰点禁买”的日子继续交易 |
| B9 | **没有 LLM**：满仓用 band_hi 代理、无悲观否决、无 fallback 中性；`_auction_verdict` 还把 `overheat=False` 传给 signals（`_signal_on` 已处理轻仓过热返回 None，但结果仍与实盘 `_over` 二次检查不完全同路径） | `backtest_auction.py:197-220, 249-253` | 回测有 93 满仓 vs 实盘 v3 0 满仓；轻仓也比实盘多 |
| B10 | **缺 `hi20_fresh`** → `price_zones` 的 `tp1`、`rr_now/rr_zone` 与实盘不同；回测里 close/ma 取整仅 `_r` 函数，zones 内不再 round；实盘对 zones 再 round 2 位 | `backtest.py:49-164`；`engine.py:573-575`；`app.py:219-229` | 回测 rr 偏高时更易通过轻仓线（或反之） |
| B11 | **rank1 时点**：`rk = f.groupby('buy_date').cumcount()+1` 是“过滤后 CSV 中第一行”，CSV 行序是 backtest `run()` 的 `cands` 顺序（level→score→code）后追加的；不是实盘每日按 score 的第一名，也不是过滤后重新按 score/level 排序 | `v3_long_eval.py:72`、`v3_t1_t10_trades.csv` 行序 | “只做每日第 1 只”的组合收益依赖这个非实盘排序 |
| B12 | **区间/起点**：`backtest_auction.START='2024-09-26'`（默认跑出 704 笔）与 `v3_long_eval` 用的 2015/2020 CSV 不是同一份；`v3_opt_eval.py:43` 只看 h=5/10，没有 T+3；`screener.py:215-216` 的推荐指标是 T+5，而 `v3_long_eval`/lead 用 T+3 | `backtest_auction.py:28-29`；`v3_opt_eval.py:34-43`；`_q15.py` | 口径/期限被混用，容易把 T+5 的 53.6% 当成 T+3 业绩 |
| B13 | **费用描述不一致**：`backtest_auction` docstring 说“费用单边万2.5+卖出千1，另给净收益”，实际 report 不扣费，r1/r5 为毛；`v3_long_eval` 用 0.127 个百分点但未说明含滑点/最低佣金 | `backtest_auction.py:13, 316-328`；`v3_long_eval.py:18` | 口径不可对账 |
| B14 | **研究特征窗口与实盘 EMA/RSI 起点不同**：实盘 `get_kline(...,400)` 重置了 EMA/RSI 的起点；回测从 `start-420天`/`2014` 起算；长期收敛但临界值可能抖分，未重跑 `cross_validate`（`backtest.py:167-197` 有校验函数但非强制） | `screener.py:121`；`backtest_auction.py:153`；`backtest.py:167-197` | 低（待量化） |

**结论**：`backtest_auction` 的收益数字，更准确的名字是“**T 日收盘在 level/score 排序的 top10 买入档中，次日开盘恰好落在买区上半部（gap≈0~0.5%）的股票，按开盘价无滑点买入、按 T+1/T+5 收盘计的毛收益**”，不是实盘“放量高开 2–7% 竞价确认”的收益。`v3_long_eval` 的 267 笔 T+3 净收益，是这一集合再事后加三道过滤得到的——与实盘“先过滤再 top10、并把 LLM/温度闸门放在 top10 之后”的链路不是同一个统计对象。

---

## 5. Bug / 风险清单（带最小修复）

> 严重度：高=直接改变是否买入/收益不可信；中=导致漏信号、数据不一致、执行偏差；低=边界/展示/可维护性。行号基于当前工作树。

### 高

| ID | 位置 | 问题 | 影响 | 最小修复 |
|---|---|---|---|---|
| H1 | `auction.py:152-165`；`screener.py:265-268`；`backtest_auction.py:288-294` | 竞价范围/选股顺序与回测不同：实盘只对 `codes ∪ picks(买入档)`，且 picks 是“score top10 里剩余买入档”；回测是全市场买入档按 level→score top10 | 实盘几乎无票可买；回测收益无法复用 | 统一一个候选生成函数：先对全部通过前置过滤的票算 level，再按 live 的排序（或改回测按 score-only top10）取 top10；`check_auction` 至少把 `latest_conclusions` 中全部买入档（或 watchpool）纳入，而不是仅 picks |
| H2 | `auction.py:141-145,228,249-251`；`market_temp.py:20,58-147`；`backtest_auction.py:45-84`；`eypai.py:127-204` vs `backtest_auction.py:87-126` | 实盘/回测温度计与大盘因子公式不同（7项 vs 5项、分位窗口不同、缺 lb/散户情绪；mkt 缺罗盘 rate/veto） | 12-15~18 实盘 temp<30 全部禁买，回测 temp 48~50 照常交易；12-18 mkt -6 vs -2 | 把 `market_temp.compute` 抽成可传 `as_of` 的共享函数，回测按日期切片直接调用；`mkt_history` 若无法还原罗盘 rate/veto，应在回测报告标注并用同一可复现代理，不要称“同口径” |
| H3 | `backtest_auction.py:226-262`；`signals.py:118-155`；`static/index.html:347,354`；`auction.py:258-268` | “竞价确认”实际是 open 落在买区上半部（gap 0–0.5%），不是 2–7% 高开放量；回测 vr 恒 0.01；UI/注释与代码不符 | 研究/产品对策略的理解错误；回测执行价不可得 | ① UI/注释改成真实规则；② 回测入场改为“9:25 判定后下一可成交价（如 9:30 首分钟/开盘价+滑点）”做敏感性；③ 用真实 `auction_hist` 或分钟数据重建竞价量能，而不是常数；④ 若设计就是高开 2–7% 追强，需在 `signals.price_verdict`/`_map_signals` 真正实现（并回测） |
| H4 | `screener.py:214-228`；`v3_long_eval.py:69-72`；`v3_opt_features.py:78`；`screener.py:232-235`；`app.py:170-182` | 实盘新增三道过滤+EPS，回测没有；研究在成交后才过滤、K 线池/ST/市值/换手/涨跌停过滤也没有 | “267 笔(2020–2026)/357 笔(2015–2026)”不能代表实盘；EPS 让实盘阈值实际 81/59；filter 后 rank1 非实盘排序 | 回测在**候选阶段**复刻完整 `screener.screen`（可把 `screen()` 的候选构建抽成纯函数供回测调用），把 EPS 加分同步到回测或从实盘移除；重新产出 top10 与指标；`screener.py:215-216` 注释标明 T+5 |
| H5 | `ledger.py:119-155`；`auction.py:180,232-233,294-306`；`app.py:606-607`；`ledger.py:100-107` | 台账要求 `auction_hist`，而它只在 9:25–9:30 手动刷新竞价页时写；无调度、无回填；`check_day` 只在跑批开头；台账只有 T1/T5、fee=0，无 T+3 | 实盘 0 条记录，无法验证研究收益；T+3 策略完全没有实盘执行/提示 | ① 后台在 9:25–9:30 自动抓一次并落 `auction_hist`（或把 `check_auction` 放进定时任务）；② `ledger` 增加 T+3 行 + 费用字段；③ 收盘后跑批时先补跑所有“有结论但无台账”的日期；④ 把 T+3 卖出规则接入盘中/盘后提示（如 14:50 对持有满 3 日的票发“今日收盘卖”提醒） |
| H6 | `engine.py:573-575` vs `backtest.py:49-164` | 回测 `price_zones` 缺 `hi20_fresh`，`tp1`（进而 rr/level）与实盘不同 | 部分票回测 rr 偏高/偏低，档位不同 | 在 `compute_features_frame` 里按 `engine.compute_features` 逐行补 `hi20_fresh`（可用 rolling 同逻辑），并对 `price_zones` 做一次逐日对照测试（如 `cross_validate`） |

### 中

| ID | 位置 | 问题 | 影响 | 最小修复 |
|---|---|---|---|---|
| M1 | `app.py:617-627`；`quantdb.py:858-878` | `clear_picks` 后即使 `screen()` 返回空也照写/照标；`mark_superseded` 不限定 date、只按 code，会改动历史行 | 12-18 picks 被清空、12-18 screen 全部 superseded、历史 12-17 行被改；看板 picks 退回 12-17；竞价范围用旧 picks + 新结论 | ① `picks` 为空时不要 `clear_picks` 旧有效榜单，记错误并保留上一份；② `mark_superseded` 加 `date=?` 且只对本次实际写入的 date/source；③ 非交易日/数据日未变化时不重写历史 |
| M2 | `app.py:973`；`quantdb.py:836-855` | `overview` 用 `latest_conclusions` 不过滤日期/版本；watchpool/rescreen 的旧买入档掉榜后不 re-analyze、不 superseded、永久显示 | 当前 17 条 12-11~12-15 的“轻仓尝试”仍被当最新结论；用户可能照旧信号买 | 前端/接口给 buy-level 加 `data_stale/age` 过滤（如仅展示最新交易日或 ≤1 个交易日），watchpool 结论过期即降级；`overview` 与 `check_auction` 共用同一有效期函数 |
| M3 | `reassess.py:99-107`；`app.py:1995-2002` | 盘中 reassess / 持仓卡片范围只看 `codes ∪ picks` 或只 sim_holding；`settings.holdings`（真实持仓）可缺席 | 603236 这类持仓没有盘中“立即止损/减仓”提示；真实持仓只有盘后结论 | `keep |= settings.holdings ∪ sim_holding`；`_build_holding_rows` 同时读真实 holdings（区分真实/模拟）；持仓的止损价来源固定为买入时/最新一条结论并明确展示 |
| M4 | `app.py:2266-2268`；`app.py:2183-2200, 341-342` | 模拟盘全卖后 `remove_code` 自动移出自选；`codes` 同时充当“自选池/竞价范围”，只剩 2 只 | 竞价范围随模拟买卖漂移；用户原本关注的自选被删除（默认 8 只现已丢 6 只） | 自选池与模拟持仓解耦：sim 买入可加入独立“持仓观察池”，卖出不删除用户 `codes`；竞价范围用独立配置/显式关注列表 |
| M5 | `auction.py:166,204-217`；`datalayer.py:627-663,686-725` | `check_auction` 不刷新 spot；`spot_map_cached` 只校验日期不校验时点；9:25 前写入的 spot 会被当竞价快照，`vr≈1.0`；`_tencent_open` 失败回退最新价 | 竞价 gap/vr 可能用错数据；触发误判/漏判 | `check_auction` 进入时强制 `spot_snapshot(min_interval=0)` 或至少拒绝 `ts` 早于 9:25 的快照；记录 spot `ts` 到 row/auction_hist；腾讯 open 缺数据时不要用 spot 回退并标“待确认”，或改用 9:25 集合竞价接口 |
| M6 | `screener.py:104-114`；`v3_opt_features.py:78`；`v3_long_eval.py:59-63` | `amt_pct` 定义差 1 个样本（含不含当前值）；实盘不校验最新 emo 日期；去 NULL 后窗口缩短 | 阈值边界翻转；emo 延迟时用昨日 amt | 抽一个 `amt_pct` 函数，统一 `rolling(250,min_periods=60).apply(x<=x[-1])` 语义；查询 `emo_daily` 时要求 `date=signal_date`，缺失则按不达标 |
| M7 | `screener.py:218-235` vs `backtest.py:140-149` | `vol_ratio` live round(2) 后比、研究 raw 比；NaN 处理不同（live 0/1.0，research fillna(1.0)） | 边界票 507 vs 505、pos60 1661 vs 1649 | 统一“先 round 再比”或“都用 raw”，并在特征计算层统一 NaN→1.0；回测用同一函数 |
| M8 | `quantdb.py:819-822` | `save_conclusion` upsert 的 `upd` 排除 `lookahead/created_at`；后来回填/重跑的结论不改 lookahead；同 `(code,date,session,source)` 重跑覆盖 LLM/score | 先 9:25 前生成、9:30 后被重算的结论仍 lookahead=0；同一日结论被后来 LLM 改写（`updated_at` 变） | `upd` 中允许按新 `created_at` 重新计算 `lookahead`（或另存 `first_seen/analyzed_at` 并取更严者）；关键字段变更时保留 `score_prev/revised` 并可追溯；盘后重跑应提示会改写 |
| M9 | `app.py:170-184, 327, 333`；`quantdb.py` schema `quant_score` | `conclusions.quant_score` 写的是 `score_adj`，而 `score_raw` 是另一列；`screen_picks.score` 是 `score_raw`；`rr_stars` 用 `rr_now` 而文档按 `rr_zone` | 下游研究/报表易把 quant_score 当 raw 或把 rr_stars 当回踩赔率 | 统一命名/补注释；`rr_stars` 用 `rr_zone` 或文档说明；导出字段改名 `quant_score_adj`（兼容期双写） |
| M10 | `ledger.py:76, 124-128`；`ledger.py:185-210` | `fee=0.0` 写死；`check_day` 的结论未按 source 过滤（watchpool 买入档也会进台账候选）；`stats` 只按 lookahead 过滤，v2 旧样本可混入 | 台账收益为毛收益、口径不纯 | ledger 增加 fee 参数按 `ledger_pos_amount/comm_fee` 计；`check_day` 加 `source IN ('screen','watchlist','rescreen_pm',...)` 白名单；stats 加 `engine_version=当前` 或分版本展示 |
| M11 | `auction.py:188-225` | `base` 取 `kline date<today` 最近一根，不校验是否为上一交易日/is_synthetic；停牌/合成 bar 时 prev_close 错 | gap/买区基准失真 | 要求 `base.date == 上一交易日` 且 `is_synthetic=0`，否则标“数据不完整”跳过；`base_date` 写入 row |
| M12 | `app.py:2291-2299`、`app.py:615,670`、`app.py:133-137`（`/api/run` 盘中） | `run_pipeline` 在盘中手动跑时 session=intraday 但 `screener.screen` 未用 `live_features=True`，`score_and_level` 未 `intraday=True`；只用 `patch_today_from_spot` 的合成 bar、不做量比时段归一 | 盘中手动跑批得到错误分数/档位，可能写进 `session='intraday'` 被后续 rescreen_pm/最新结论采用 | `/api/run` 盘中走 `/api/rescreen` 同一路径（live_features=True + normalize_intraday + reuse_llm）；或禁掉盘中 `/api/run` 的 do_screen |

### 低

| ID | 位置 | 问题 | 最小修复 |
|---|---|---|---|
| L1 | `engine.py:146-151,514-528` | `mean9_prev = df['close'].iloc[-9:].mean()` 名为“前9日”但**含当日**；`dynamic_buy_lo` 用 `(mean9*9+px)/10` 实际把当日价算了两次、与“明日 MA10”注释不符 | 改为 `df['close'].iloc[-10:-1].mean()`（若语义是前 9 日），重算 `dynamic_buy_lo/pullback_floor`；当前仅用于展示，风险低 |
| L2 | `app.py:219-229` | zones 原地 round 2 位后才传 signals，边界价（buy_hi/sl/tp1）可能比 threshold 略偏 | 统一在 `price_zones` 返回前按 category 取整一次，signals 用同一份 |
| L3 | `app.py:302-303, 282-286`；`engine.py:594-599` | `level=轻仓尝试` 可与 `action=等回踩/不参与` 并存；竞价只看 level 不看 action | 展示层与竞价层统一：竞价前检查 `action` 或把 `zones.action` 纳入 level；至少 UI 明确两者含义 |
| L4 | `screener.py:261-264` | 单只打分异常 `continue` 静默；无失败计数/告警；全部失败返回空导致 M1 | 统计失败数并写 `progress/log`；空结果视为失败不覆盖 |
| L5 | `screener.py:187`、`_bd_min` 208-213 | `screen_big_day_min` 只判断 >0，阈值仍写死 5%；`trendpool` 的 `tp_pos60_min` 未在 SETTING_SPEC 中却可读 | 按配置值比较（或文档注明仅开关作用）；把 `tp_pos60_min` 入白名单 |
| L6 | `app.py:304-315`；`quantdb.py:221-239` | `is_lookahead` 对 intraday 同日恒 0（合理），对凌晨补跑按下一交易日 9:30 判断；`created_at` 是第一次写入时间且被保留，跨日重写不重算 | 同 M8 |
| L7 | `auction.py:269-285` | `head` 用 `c['buy_lo']…` 未处理 None；ETF/停牌时 `format` 可能异常；`_spot_now` 情绪只统计 00/60（注释如此，但 `spot` 全市场含其他前缀？只按前缀跳过 688/300 统计，可接受） | 对 None 做格式兜底；情绪统计口径写明 |
| L8 | `app.py:994-995` | `rr_stars` 用 `rr_now`，引擎文档按 `rr_zone`；只是星级展示 | 改参数或改文档 |
| L9 | `backtest_auction.py:13, 316-328` | 文档称“给出净收益”，report 未扣费；r1/r5 是毛 | 文档/输出补净收益列，或明确标注毛收益 |

---

## 6. 关键验证数据（可复现）

### 6.1 DB 快照

```
kline 4,939,884 rows, date 1990-12-19 ~ 2026-12-18
spot 5,582 rows, data_date=2026-12-18, ts=2026-12-20T14:50:06
codes 2: 603667 五洲新春, 603868 飞科电器
conclusions 441; screen_picks 70 (7 dates: 12-09..12-17); ledger 0; auction_hist 0
sim_pos 23 (1 holding: 603868, buy 12-17 @38.06, 300股)
task_runs 29; latest: 2026-12-20 11:27:03→11:31:49 n=34
emo_daily / eypai_daily / bench_daily max = 2026-12-18
```

当前 settings（`settings` 表）：`thr_full_score=82, thr_light_score=60, thr_full_conf=70, thr_full_rr=1.4, thr_light_rr=0.9, screen_top_n=10, screen_big_day_min=5, screen_vr_min=2, screen_pos60_max=0.9, screen_amt_pct_min=50, auction_open_lo=2.0, auction_open_hi=7.0, auction_vol_ratio=1.0, pos_full_pct=50, pos_light_pct=50, trailing_stop=0, holdings=603893,603236,603667`。

### 6.2 交易日结论分布（`_q2.py`、`_q5.py`）

- v3 盘后各日 `screen` 买入档：12-11 **1** 个（603915 轻仓）；12-14 **2** 个（601216、601918，均轻仓）；12-15/16/17/18 **0**。总 3 个，**0 个满仓**。
- v3 盘后 `watchlist` 买入档：12-11 3 个（002602、002895、603667）；12-14 3 个（002597、603179、603713）；之后 0。
- v3 盘后 `watchpool` 买入档：12-11 13 个、12-14 10 个 → **共 23 个，全部不在 `codes ∪ picks`，竞价永远看不到**。
- v3 盘中 `rescreen` 买入档：12-11 3、12-14 7、12-15 8、12-17 5、12-18 13；这些在盘后都被 `rescreen_pm` 重算，12-18 的 13 个全部变“观望”。
- 12-18 v3 盘后 `rescreen_pm` 13 条（全部观望）对应的盘中轻仓：600888 83.3、000063 82.5、601216 82.0、000088 81.3、600776 81.1、603296 79.3、605099 77.8、600094 74.4、002831 73.7、600583 73.0、601882 72.3、601609 72.1、002250 71.5。

### 6.3 温度/大盘对照（`_q9.py`、`_q14.py` 复算）

| 日期 | 实盘 temp（复算） | 回测 temp | 实盘 mkt | 回测 mkt | 实盘档位结果 |
|---|---|---|---|---|---|
| 12-11 | 50.3 | 66.7 | — | 3 | 可轻仓（≥30, <50 实际仅轻仓） |
| 12-14 | 42.9 | 64.5 | — | -2 | 轻仓可；实际 3 个 screen/watchlist 轻仓 |
| 12-15 | **27.2** | 48.4 | — | -8 | 盘后 0 买入档 |
| 12-16 | **15.1** | 39.7 | — | -8 | 盘后 0 买入档 |
| 12-17 | **25.1** | 50.2 | — | -8 | 盘后 0 买入档 |
| 12-18 | **28.8（冰点）** | 49.8 | **-6** | -2 | 盘后 0 买入档；13 个盘中轻仓全降观望 |

> 实盘 12-18 的 28.8 与 `market_temp.compute(db)` 实际输出（28.8, 冰点）完全一致；历史日复算使用同公式 + 当日 `ext_json` 的 sentiment/mainline。`mkt` 列为 `eypai.market_factor` / `mkt_history` 的值；历史日未逐日打印，12-18 为实测。

### 6.4 回测 2307 笔 vs 三道过滤（`_q7.py`、`_q15.py`）

```
v3_t1_t10_trades / v3_trades_features: 2307 笔, 1230 个信号日
level: 轻仓尝试 2214, 满仓猛干 93
tag:   zone_light 2208, zone_full 99;   verdict: 谨慎出手 2208, 出手 99
gap:   min 0.00, p25 0.11, median 0.21, p75 0.34, max 0.50;  >=2%: 0 笔
vr:    全部 = 0.01
逐日成交数: 1笔 544 日, 2笔 391 日, 3笔 216 日, 4笔 64 日, 5笔 13 日, 6笔 2 日 (均值1.88)

三重过滤 (vr>=2 & pos60<=0.9 & amt_pct>=50) 后: 267 笔 / 229 个信号日 (11.6%)
  2020:55, 2021:42, 2022:17, 2023:41, 2024:26, 2025:61, 2026:25
  其中 满仓 12 / 轻仓 255
  净费(0.127pt) T+1: n=267 win=51.7% mean=+0.89% PF=1.73
                 T+3: n=267 win=50.9% mean=+1.56% PF=2.02
                 T+5: n=267 win=53.6% mean=+2.14% PF=2.09  ← screener.py:215-216 注释的三项
                 T+10: n=267 win=51.3% mean=+2.09% PF=1.69
未过滤全部 2307 笔: T+3 n=2299 win=45.2% mean=+0.11% PF=1.05
按单条件: vr>=2 n=505; pos60<=0.9 n=1649; amt_pct>=50 n=1494

2015-2026 长表 (v3_long_all_trades_withfeat.csv 3881 笔 -> 同 mask 357 笔, 341轻仓/16满仓, rk==1 305 笔)
  净费(0.127pt) 357 笔: T+3 win=51.3% mean=+1.17% PF=1.68; T+5 win=52.1% mean=+1.42% PF=1.64
  (lead 的 portfolio_lab.py 读的是 v3_long_filtered_trades.csv 的 357 笔, 不是 267 笔组)
```

`amt_pct` 实盘公式 vs 研究公式（1230 个信号日，2020–2026）：最大绝对差 **0.40pp**；1 日跨过 50 阈值（2023-07-12：research 50.0 / live 49.6）；通过数 1494 → 1491（3 笔差异）。

### 6.5 当前竞价范围（`_q12.py`）

```
codes = ['603667','603868']  (均 12-18 watchlist 观望)
picks date = 2026-12-17: 000026,000088,000700,000811,000837,601799,603355,603596,603626,603893
picks 中有最新 v3 结论的: 000026 观望, 000088 观望, 000700 观望, 000837 观望, 603893 观望
   (000811/601799/603355/603596/603626 已被 superseded=1，不在 latest_conclusions)
picks 中买入档: []     → check_auction 的 hot = 仅 603667、603868（均观望）
```

### 6.6 12-20 周日重跑覆盖（`_q10.py`）

- 12-20 10:03–10:07 的 run（task 28，n=43）更新了 12-18 的 screen 结论：002145、600776 的 `updated_at=10:05:07/09`，并新建 601606、600850、603728、600877、002389、601777、000815、000810 等 `created_at=10:05` 的 screen 行（→ 该 run 的 picks 非空）。
- 12-20 11:27–11:31 的 run（task 29，n=34）只更新 watchlist/watchpool/holding/rescreen_pm，**没有任何 screen 行的 `updated_at` 落在 11:xx**，且 `screen_picks` 没有 12-18 → 该 run 的 `screen()` 返回空（或 do_screen 空写）；12-18 全部 17 条 screen 现在 `superseded=1`（含 10:05 新建的），`screen_picks` 最大日期退回 12-17。
- 注：日志在 14:45 重启后已被截断（quantdesk.log 仅 421 字节，stdout.log 98 字节），无法用日志复核 task 28/29 的 `picks` 行数；上面的推断由 `created_at/updated_at` 与 `screen_picks` 缺失共同支持，根因“空 picks 导致 clear+supersede”为高可信推断（非直接日志证实）。

### 6.7 过期买入档（`_q13.py`）

`latest_conclusions`（不过滤版本）当前共 152 条，买入档 **17 条**，日期全部早于 12-18：

```
12-11 watchpool 000623,000778,000999,002091,002507,002563,600642,601390 (轻仓)
12-11 watchlist 002602 (轻仓); 12-11 rescreen 600845 (轻仓)
12-14 watchpool 002603,600150,600267,600276,601577 (轻仓); 12-14 watchlist 603713 (轻仓)
12-15 rescreen 002372 (轻仓)
```

（这些 `updated_at` 为 12-14 早上或 12-15，说明它们最后一次被盘后批 rerun 时改了 `updated_at`，但 `date` 仍是旧信号日。）

---

## 7. 待验证 / 数据限制

1. **9:25 时 akshare `stock_zh_a_spot` 的“成交额”是否已经是集合竞价成交额**，以及腾讯 `f[5]` 在 9:25:00–9:30:00 何时更新为今开——需要一次真实交易日 9:25–9:30 的采样；本审计只能确认代码路径与风险。
2. **12-20 11:27 那次 `screen()` 为什么返回空**（网络/spot 快照/`ext_quote`/`sync_code` 超时），日志已截断；代码路径确定，触发原因待验证。
3. **回测的 `amt_pct/zbr/mkt` expanding 分位与实盘 260 日窗口分位**在更早日期的逐日差异未全量重算（只实测 12-18 的 mkt 与 12-15~18 的温度复算）；方向明确但幅度需全量对照。
4. **`v3_t1_t10_trades.csv` 的生成脚本**不在仓库（注释提到 `v3_weight_grid_t1_t10.py` 输出，可核对）；我以当前仓库的 `backtest_auction.py` 对同一池子的口径阅读其逻辑，未重跑 2307 笔的全量回测（耗时且可能依赖网络）。
5. **`research_opt/lead/portfolio_lab.py` 的 50/50、5 仓、T+3 组合**是否已代表最终研究口径，由 lead 决定；本报告只核对“研究成交集合/过滤/排序”与实盘不一致，不评价 T+3 本身优劣。
6. `daily` 的 `kline.amount` 与 `spot.amount` 单位一致（元）已抽查 603868/000088/600888/000063，差异仅取整；未覆盖 ETF。
7. 本报告未审计 LLM 提示词/模型质量、暗盘/模拟炒股 UI 展示、ETF 拆分等非本任务范围。

---

## 8. 一句话总结

**当前实盘 v3 的“选股→竞价→买入”是一个“score top10 → LLM/温度/大盘闸门 → 自选∪榜单买入档 → 9:25–9:30 手动刷新竞价页 → 仅在买区上半部才提示”的小流量、强人工链路；研究回测则是“全市场公式定档 → level 优先 top10 → 次日开盘在买区即成交 → T+3 收盘卖、事后加三道过滤”。两者的候选集合、排序、市场温度、LLM/闸门、竞价成交近似、费用与卖出规则均不一致，且实盘台账为 0、无 T+3 执行。因此回测的 T+3 收益（无论 2307 笔原始版、267 笔 2020–2026 过滤版，还是 357 笔 2015–2026 过滤版/305 笔 rank1）目前不能被当作实盘可获得收益的估计；在用同一套 live 候选函数重跑并让实盘自动记录竞价/成交之前，只能作为“研究方向”而非“实盘预期”。**
