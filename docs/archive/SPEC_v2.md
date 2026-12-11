# QuantDesk v2 设计契约（改造前制定；**最终实现以代码为准**，2026-12-09 已按实际代码同步一次）

## 0. 目标
修复评估报告中的 P0/P1：
1. 价位线可执行（tp1 结构性阻力、sl 收紧封顶、赔率按现价/回踩分别计算）
2. 四色增加赔率门槛 + 操作建议（现在买 / 等回踩 x 买 / 不参与）
3. 台账 T+1 / T+5 分离、按 created_at 折算信号日、扣费用滑点、剔除前视样本
4. 盘中三模块加时间窗守卫
5. 数据质量门禁（合成 bar / ETF 拆分 / 当日 bar 覆盖率 / 复权一致性）
6. 结论幂等、WAL、请求级连接、静态文件、输入校验、日志落盘、前端转义

## 1. 引擎（engine.py v2）

### compute_features(kline, min_bars=60)
- 少于 60 根返回 None（v1 是 30，导致 ma60=NaN → JSON 500）
- 新增特征：`atr_pct`、`vol_ratio_prev`（今量/前5日均量，不含当日）、`hist_prev`（MACD 柱前值）、`pos_in_60d`（真 60 日低点计算，裁剪到 0~1）、`ma20_dev`（close/ma20-1）
- `zones` 内含：buy_lo/buy_hi/tp1/tp2/sl/rr_now/rr_zone/action/atr_N/risk_pct/target_pct

### quant_score(f) → (score_raw 0~100, detail)
- 趋势 25：close>ma20 8；ma20>ma60 7；ma5>ma10>ma20 10
- 动能 25：dif>dea 8；hist 环比放大 4；dif>0 4；RSI12 50~75 → 9；45~50 或 75~82 → 4（>85 或 <40 → 0）
  - **v1 的 `hist>0` 与 `dif>dea` 数学等价，重复给 18 分的问题已消除**
- 量能 25（**v2.2 修正**）：vol_ratio ≥1.5→12 / ≥1.2→10 / ≥1.0→7 / ≥0.85→4；
  放量上涨(vr≥1.2 且 pct>0) +8；收盘在当日振幅上半部(day_close_pos≥0.6 且 pct>0) +5；
  放量下跌(vr≥1.5 且 pct<0) −4；缩量回调(vr<0.85 且多头) +4；封顶 25
  > v2.1 及以前量能上限只有 18（12+6），四维实际满分 93，满仓 80 线被隐性抬高 7 分
- 位置 25：距20日高平滑 15（`1 - clamp((hi20-close)/(0.05*hi20),0,1)`）；MA20 乖离健康(0~10%) 5；52周位置 0.3~0.95 → 5
- 分数封顶 100

### price_zones(f)（结构性价位 + 诚实赔率）
```
N   = max(atr20, close*0.015)
sl  = max(ma20*0.99, close-1.6*N)   # 收紧取较高者
sl  = max(sl, close*0.92)           # 风险封顶 -8%
sl  = min(sl, close*0.97)           # 至少 3% 缓冲
tp1 = max(close + 2.4*N, close*1.06, hi20*1.01)   # 1.5 倍止损距离 + 至少 +6% + 20日高上方1%
tp1 = min(tp1, close + 6.0*N, close*1.30)
tp2 = max(close + 4.0*N, tp1*1.10, hi60 if hi60>tp1*1.02 else 0)
tp2 = min(tp2, close*1.60)
buy_hi = close*1.005                # 可小幅追
buy_lo = max(ma10, close-1.2*N, close*0.96, sl*1.005)   # 回踩买区，不超过 -4%，且须高于止损
if buy_lo >= buy_hi: buy_lo = close*0.985
rr_now  = (tp1-close)/(close-sl)
rr_zone = min(20, (tp1-buy_lo)/(buy_lo-sl))   # 封顶，防噪声值
action  = '现价可买' if rr_now>=2.0 else ('等回踩 %.2f 再买' % buy_lo if rr_zone>=2.0 else '不参与')   # v4：与代码 RR_ACTION/RR_ZONE_ACTION=2.0 对齐
```

### final_level(score_raw, view, conf, risk, below_sl, rr_now, rr_zone, mkt_adj, thresholds)
```
if below_sl: 立即止损
if view=='悲观': 观望（持仓则立即止损）
满仓猛干: score≥thr_full_score 且 乐观 且 conf≥thr_full_conf 且 risk≤0.55 且 rr_now≥thr_full_rr 且 mkt_adj>-6
轻仓尝试: (乐观 或 score≥thr_light_score) 且 (rr_now≥thr_light_rr 或 rr_zone≥2.0)   # v4：与代码 RR_ZONE_ACTION=2.0 对齐
其余观望
```
新增设置项：`thr_full_rr=1.4`、`thr_light_rr=0.9`、`reassess_vr30=8`（8→量能达标 1.0×）
**注意：阈值用 score_raw（四维原始分），大盘/行业/RS 因子不再整体平移阈值。**

## 2. 存储（quantdb.py v2）

- 连接：`journal_mode=WAL`、`synchronous=NORMAL`、`busy_timeout=5000`、`timeout=30`
- `init_db()` 只在进程启动/首次调用时跑 schema + 迁移 + 默认设置（GET 请求不再写库）
- `connect()` 返回连接，调用方负责 `close()`（新增 `db_ctx()` contextmanager）
- `conclusions` 新列：`rr_now, rr_zone, action, score_raw, score_adj, mkt_adj, ind_adj, rs_adj, engine_version, data_date, is_synthetic, lookahead` + 唯一索引 `UNIQUE(code,date,session,source)`（幂等，跑批覆盖写）
- `ledger` 新列：`horizon('T1'|'T5')`、`entry_px`、`fee_pct`、`lookahead`；唯一键 `(code,sig_date,chk_date,horizon)`
- 迁移时：去重 conclusions（保留每个 (code,date,session,source) 的最大 id）、老 ledger 行标记 horizon='T1'

## 3. 台账（ledger.py v2）

- 对每个结论只写 **2 行**：T+1（信号后第 1 个交易日）、T+5（信号后第 5 个交易日）
- 信号日 = `date`；若生成时间晚于「date 之后第一个交易日的 09:30」→ `lookahead=1`（跨零点补跑仍算合法样本），`stats()/health_report()` 默认排除
- 入场价 = 次日**开盘价**（更接近真实成交），费用 = 佣金 0.025% + 印花税 0.05%(卖) + 滑点 0.05% → `fee_pct` 默认 0.12
- `ret_pct` = (卖出收盘/入场价-1)*100 - fee_pct
- `stats()` 只统计 horizon='T1' 且 lookahead=0；T+5 单列
- `health_report()` 增加：数据质量段、样本按交易日聚合的警示、20 笔以下不给调参建议；删除写死旧参数的文案

## 4. 盘中模块时间窗

| 模块 | 窗口 | 超窗行为 |
|---|---|---|
| auction | 9:25–9:30 | **v2.2 与重估对齐**：高开≥2% 必然已越买区上沿(收盘×1.005)，此时不给「出手」——放量→「谨慎出手(追强·轻仓)」，缩量/量能未知→「观望」；回踩进买区才「出手」；超窗 `window_ok=false`，行保留但 verdict 标注"非竞价时段·仅供参考"，量能列置空 |
| reassess | 9:30–11:30 / 13:00–15:00 | **B 方案**：现价 + 时点修正量能 + 位置×强弱；量能达标线由 `reassess_vr30` 推导（`vr_ok=clamp(setting/8,0.6,2.5)`，`vr_strong=1.5×vr_ok`，默认 8 → 1.0/1.5）；买区内 强势+vr≥vr_ok+现价赔率≥thr_full_rr 可升满仓；超窗 `window_ok=false` 且不给 verdict |
| rescreen | 任意（标注数据日） | 返回 `bar_date`（打分实际用的日K日期），前端显式提示"打分基于 X 收盘" |

## 5. API 契约（前端按此渲染）

```
GET  /api/overview      conclusions[] 增加: level, action, rr_now, rr_zone, score_raw, score_adj,
                                       factors:{mkt,ind,rs,why[]}, data_stale, engine_version
GET  /api/kline/{code}  features 增加: atr_pct, vol_ratio_prev, pos_in_60d, ma20_dev, zones{...}, rs
                       features=None 表示历史不足 60 根
GET  /api/auction       {window_ok, window_msg, now, rows[], sentiment{up,down,limit_down,mood,ts}}
GET  /api/reassess      {window_ok, window_msg, at, vr_thr, rows[]}
GET  /api/rescreen      {at, date, bar_date, rows[]}  rows: level/action/score_raw/score_adj/rr_now/dup
GET  /api/ledger        {rows[], stats{t1:{...}, t5:{...}, dirty}}
GET  /api/healthcheck   {n, ok, sections[], advice[], data_quality[]}
GET  /api/dataquality   {items[], score}
GET  /api/healthz       {ok, db, basalt, latest_bar, spot_ts, uptime_s}
GET  /api/settings      数值型返回数字；POST 白名单校验，非法值 400
POST /api/run           {ok, running, started_at, task}
```

## 6. 前端（static/index.html）
- 全局 `esc()`，所有动态文本（股票名/标题/摘要/rationale/note）必须转义；`onclick` 只传 code，名字从 OVERVIEW 查
- `api()` 统一 `r.ok` 校验 + per-call 超时 + 错误横幅
- 单一轮询调度器（替换 timer 逻辑）
- 卡片/表格展示新字段：赔率(rr_now)、操作建议(action)、原始分/综合分、数据时点告警
- 竞价/再评估页根据 `window_ok` 显示红色/绿色时段提示
- K 线弹窗保留九转/MACD/dataZoom 全部行为，新增 ATR、赔率、操作建议行


---

## v2.2 增量约定（12-10）

1. **筛选·年内涨幅**：`ytd_ratio>=2` 由硬剔除改为设置项 `screen_ytd_max`（默认 **0=放行**，填 2 恢复旧行为）。
   理由：硬剔除与 RS/趋势/位置因子方向相反，评估侧已有 `overheat` 降级与 LLM 提示词约束。
   保留不动的相邻规则：`big_day_20`（主力异动证据）、涨跌停剔除、EPS>0、市值/换手区间。
2. **台账费用口径**：新增 `ledger_pos_amount`（默认 36667 = 11万/3仓），`fee = fee_pct_of(单仓金额)`；
   最低 5 元佣金仍生效；模拟盘仍按真实股数扣费。
3. **结论 superseded**：跑批后当日掉出榜单的 screen 结论标记 `superseded=1`，`latest_conclusions` 排除，不删数据。
4. **盘中重筛落库**：以 `session='intraday', source='rescreen'` 写入 conclusions，不进台账/IC。
5. **LLM 并发**：全局信号量 3，单只超时 60s，失败走量化兜底。
6. **RS 全域**：`qt expand-rs` 用腾讯轻量日K（400 根/只，约 27KB/0.3s）补齐全市场，可多次续跑。
7. **bar 定稿判定**：历史日期恒完整；当天需 15:05 后且 bar 写入时间晚于该日 15:05；合成 bar 永不算完整。
