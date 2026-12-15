# QuantDesk v4.0 · 选股策略全面改造（超跌反转共振）

| | |
|---|---|
| **引擎版本** | `engine.VERSION = 'v4.0'`（此前 v3.0） |
| **发布日期** | 2026-12-15 |
| **改造范围** | 仅后端选股策略（评分/筛选/档位/价位/风控/提示词）；**前端 UI 与 JSON 结构零改动** |
| **约束** | 前端读取的字段名与结构完全兼容（见 §7） |
| **回测基准** | 生产镜像口径（含费用、T+1 开盘买、涨停/跳空过滤、TOP N=5） |

---

## 一、为什么要改（研究结论）

回测研究报告集（2026-12-15 复算）的核心发现：

1. **原 v3.0「四维追涨」评分在 2015–2026 样本上期望偏低**（旧研究基准 n=313、总 +94.9%、胜 79.9%、每笔 +3.25%），且方向与「低位反转」信号天然冲突：v3.0 要求「多头排列 + 放量 + 逼近 20 日高」，而真正的超跌反转入场日本身就是缩量下跌。
2. **方向反转为「超跌反转共振」后，胜率与期望同时提升**：以 `rsi6≤35`（超卖）× `pos_in_60d≤0.30`（低位）× `vol_ratio≤1.2`（缩量）三条共振构建入场，在 `temp≥55 且 炸板率≥23.9` 的 regime 下，**每笔期望从 +3.25% 提到 +4.0% 左右，胜率 81.7%**，且逐年分布更均匀（负年合计 -2.0%）。
3. **阈值面平坦**：满仓分线 tFS∈[15,35]、轻仓分线 tLS∈[10,25] 的邻域网格总收益只在 +101%～+109% 之间波动（§4.D），不是「捏出来的尖峰」。
4. **风险项（over）必须显式建模**：放量下跌、20 日跌 >30%、MA60 乖离 ≤-35%、ATR>10%、RSI6≤5 五类超跌陷阱，加上 regime 两项，构成「风险/环境项」；命中 ≥2 条或 regime 不通过直接压到 0~39 档。

---

## 二、v4.0 策略规格（唯一口径 · 与回测逐项对齐）

### 2.1 日级 regime 闸（`market_temp.compute` + `engine.regime_ok`）

- `market_temp` 重写为 **expanding 全历史分位**（每项 `len>20` 才计入，权重归一）：
  `W_RED .20 / W_ZTDT .15 / W_MB .12 / W_ZBR .10 / W_AMT .13 / W_LB .10`
- **regime 通过 = `temp ≥ 55` 且 `zbr ≥ 23.9`**（`engine.REGIME_TEMP_MIN / REGIME_ZBR_MIN`，settings 可调：`regime_temp_min / regime_zbr_min`）
- 不通过 → `screener.screen(mode='main')` 直接返回 `[]`（**当日主榜空仓、不开新仓**）；`allowed_bands` 返回 `[[0,39]]`；`final_level` 强制 `观望`
- 实测（生产只读库 2026-12-14）：`score(temp)=52.9, zbr=49.02, level='偏弱'` → regime 不通过 → 主榜空仓 ✓

### 2.2 入场特征（`screener.py`，全部 settings 可调）

| 条件 | 默认 | settings 键 |
|---|---|---|
| RSI6 ≤ | 35 | `ent_rsi6_max` |
| 60 日位置 ≤ | 0.30 | `ent_pos60_max` |
| 当日涨跌幅区间 | [-7, -3] | `ent_pct_min` / `ent_pct_max` |
| ATR20% ≥ | 2.5 | `ent_atr_min` |
| 股票池 | 主板 60/00 非 ST、流通市值 ≥100 亿、价格 2~200、`|涨跌|<9.75` | `fmv_min` 等原键 |

- **移除**：`20 日内 ≥5% 大阳` 硬过滤（`screen_big_day_min` 默认 0=关闭）、EPS 软加分（`eps_bonus` 恒 0）
- **排序**：`score_raw` 降序（同分按 code 升序）
- **预备池（watchpool）** 语义改为「反转预备池」：`rsi6≤45 & pos60≤0.40 & vr≤1.5 & atr_pct≥1.5 & score_raw≥20`，且剔除已达主榜入场线的票；`wp_*` settings 可调
- **趋势池（trendpool）** 默认禁用（`tp_enabled=0`），保留代码可恢复

### 2.3 反转四维评分（`engine.quant_score`，0~100，每维 0~25，返回键不变）

```
q       = clip((35 - rsi6) / 35, 0, 1)                     # 超卖强度
trend   = round(25 * sqrt(q) * 0.6, 1)                     # 超跌趋势 0~15
momentum= round(25 * q, 1)                                 # 超卖动能 0~25
volume  = clip(12 * clip((3-vr)/2.7, 0, 1) + 12.5*q, 0, 25) # 缩量量能
position= clip((p_hi + p_dev + p_250) * (1 + clip(q-0.5,0,1)*0.6), 0, 25)
          p_hi  = 15 * clip(dev60/12, 0, 1)   dev60=(ma60-close)/close*100
          p_dev = 5  * clip(((ma20-close)/close*100)/6, 0, 1)
          p_250 = 5  * clip((0.85 - pos60)/0.55, 0, 1)
```
- 分位参考 `[5,10,25,50,75,90,95] ≈ [29.7, 33.9, 40.4, 48.7, 58.1, 66.1, 69.4]`
- 四维之和 = `score_raw`（无任何加分；`eps_bonus` 字段保留为 0）

### 2.4 反转共振三条 + 风险/环境项（`engine.resonance` / `is_overheat`）

- 三条：① **超卖** rsi6≤35 ② **低位** pos60≤0.30 ③ **缩量** vr≤1.2
- 风险/环境项（7 条，任一命中即 `over`）：
  放量下跌(vr≥2.5 且 pct<0) / 20 日跌幅>30%(chg20≤-30) / MA60 乖离≤-35% / ATR20>10% / RSI6≤5 / 市场温度<55 / 炸板率<23.9

### 2.5 档位映射（`engine.allowed_bands`）

| 条件 | 档位区间 | 含义 |
|---|---|---|
| over≥2 或 regime 不通过 | `[0,39]` | 观望 |
| 3/3 共振 | `[85,100]` | 乐观 · 满仓档 |
| 2/3 | `[70,84]` | 中性 · 轻仓档 |
| 1/3 | `[40,69]` | 中性 |
| 0/3 | `[0,39]` | 悲观 |

### 2.6 价位 / 赔率（`engine.price_zones`）

```
N      = max(atr20, close * 1.5%)
sl     = close - 5.0*N                      # 宽止损，不设 8% 上限，靠仓位控风险
tp1    = min(close + 2.0*N, close * 1.15)
tp2    = min(max(tp1*1.15, close + 3.5*N), close * 1.45)
buy_hi = close * 1.02                       # 允许 +2% 跳空
buy_lo = min(max(close - 1.5*N, sl*1.005, close*0.961), close*0.985)
rr_now = (tp1-close)/(close-sl) ≈ 0.40 ;  rr_zone = (tp1-buy_lo)/(buy_lo-sl)
```
- `RR_ACTION=0.35`、`RR_ZONE_ACTION=0.35`、`rr_zone` 上限 3.0
- `rr_stars` 重标定：≥1.0→5 星、≥0.8→4、≥0.6→3、≥0.4→2、其余 1
- `pullback_floor` / `dynamic_buy_lo` 按 5N 止损与现价几何重写（entry = max(sl*1.005, close-1.5N)，cancel = sl）
- **出场语义（回测同口径）**：止损用 low 触价、止盈用 high 触价；T+1 开盘买；涨停开盘或跳空 >2% 跳过

### 2.7 终评与降档（`engine.final_level` + `app.score_and_level`）

```
满仓猛干 = band_hi≥85 & score_raw≥thr_full_score(25) & 观点乐观 & conf≥thr_full_conf(70)
           & risk≤0.55 & rr_now≥thr_full_rr(0.30) & mkt_adj>-6 & 未过热(over==0) & regime通过
轻仓尝试 = score_raw≥thr_light_score(15) & (rr_now≥thr_light_rr(0.25) 或 rr_zone≥RR_ZONE_ACTION)
           & band_hi≥40 & 观点!=悲观 & regime通过
```
生产附加闸（与回测 C 口径一致）：
- `over` 命中 1 条 → 满仓→轻仓；命中 ≥2 条 → 已由 band 0~39 压为观望
- `ATR20>6%` 的满仓票 → 降为轻仓（回测 B vs A：+122.6%→+109.1%，回撤 -12.5%→-10.3%，胜率/期望不变）
- `regime` 收盘口径不通过 → 买入档全部观望；盘中口径只做「满仓→轻仓」
- 仓位：**满仓档 20% / 轻仓档 10%**（`pos_full_pct=20, pos_light_pct=10`，旧为 100/50）

### 2.8 默认阈值（`quantdb.DEFAULT_SETTINGS`）

| 键 | v4 默认 | 旧值 | 依据 |
|---|---|---|---|
| `thr_full_score` | **25** | 82 (v3) | 反四分位 p5≈29.7，25 保留三共振满仓档全部信号 |
| `thr_light_score` | **15** | 60 (v3) | 只剔除评分极弱（<p1）的信号 |
| `thr_full_rr` | **0.30** | 1.4 | 反转口径 rr_now 理论 0.40，0.30 仅排除 ATR 极端 |
| `thr_light_rr` | **0.25** | 0.9 | rr_now 最低 0.20 |
| `thr_full_conf` | 70 | 70 | 不变（满仓仍需乐观 + conf≥70） |
| `pos_full_pct` / `pos_light_pct` | **20 / 10** | 100 / 50 | 5N 宽止损，靠分仓控风险 |
| `screen_big_day_min` | **0** | 5 | 主榜不再要求大阳 |
| 新增 `regime_temp_min` / `regime_zbr_min` | 55 / 23.9 | — | regime 闸 |
| 新增 `ent_rsi6_max` / `ent_pos60_max` / `ent_pct_min` / `ent_pct_max` / `ent_atr_min` | 35 / 0.30 / -7 / -3 / 2.5 | — | 入场特征 |
| 新增 `wp_enabled` / `tp_enabled` / `wp_rsi_max` / `wp_pos60_max` / `wp_vr_max` / `wp_score_min` | 1 / 0 / 45 / 0.40 / 1.5 / 20 | — | 预备池/趋势池开关 |

**迁移（`quantdb._migrate`）**：旧库中仍为旧默认值的键会被 UPDATE 到 v4 默认（`82/85/80→25`、`60/65→15`、`1.4/1.5→0.30`、`0.9→0.25`、`100/50→20`、`50/100→10`、`screen_big_day_min 5→0`）；**手工改过的值不动**（只在仍为旧默认值时才改）。

---

## 三、改动文件清单

| 文件 | 改动 |
|---|---|
| `engine.py` | **全文重写 v4.0**：`VERSION='v4.0'`；`quant_score` 反转四维、`position_breakdown` 低位语义、`is_overheat` 7 项风险/环境、`resonance` 三条+over、`allowed_bands` 档位映射、`_regime_bad`/`regime_ok`、`full_gates`（+zbr）、`apply_temp_cap`（收盘/盘中双口径）、`intraday_level_guard`、`rr_stars` 重标定、`price_zones` 5N/2N、`pullback_floor`/`dynamic_buy_lo`、`final_level`（+temp/zbr/overheat） |
| `market_temp.py` | **全文重写 v4.0**：expanding 全历史分位、6 项权重、`zbr` 输出、level 阈值 70/55/40、advice 对齐 regime |
| `quantdb.py` | `DEFAULT_SETTINGS` / `SETTING_SPEC` / `_migrate` 三处：v4 默认阈值 + 新键 + 旧值迁移 |
| `screener.py` | **全文重写 v4.0**：regime 闸、反转入场过滤、预备池语义、趋势池默认关、移除 EPS 与 big_day、score_raw 排序 |
| `signals.py` | `price_verdict` 反转语义重写（买区下半部=强、量能未失控=缩量口径、越上沿不追；tag 词表与返回结构不变） |
| `auction.py` | `_gates_ok` 传 zbr、`_map_signals` 加 `zone_weak`、`check_auction` 注入 regime、过热→风险口径、温度闸改 regime、`price_verdict` 补传 `rr` |
| `reassess.py` | `_feat` 注入 `market_temp/zbr`、`full_gates` 传 temp/zbr |
| `basalt_brain.py` | `PROMPT_VERSION='v9'`；SYSTEM 改反转三条+风险项+新档位；`_fmt_features` 加反转共振/机器档位/超跌深度行；`formula_risk`/`formula_view` 重写；`fallback_result` 去掉强制中性/信心上限 |
| `app.py` | `score_and_level`：regime 前置注入、`final_level(... temp/zbr/overheat)`、移除 EPS 软加分、风险降档文案、band_veto 改 85 线；`overview`/`kline` 注入 regime；`rescreen._deep` 用 `engine.is_overheat` + `full_gates(..., zbr=)`；`_wp_live` 档位改共振驱动；`_build_detail` 反转标签；watchpool 文案 |
| `test_smoke.py` | 路径改相对（不再硬编码 `C:\QuantDesk`）；用 `score_raw` |
| `test_v4.py` | **新增** 13 项单测（评分/共振/档位/regime/价位/终评/signals/默认设置） |
| `README.md` | 版本块与核心能力更新为 v4.0 |
| `docs/CHANGELOG_20261215_V4.md` | 本文档 |
| `docs/HANDOFF.md` | 顶部新增「⚠ v4.0 交接提示」指向本文档（旧 §2/§3/§5 为 v3 历史口径，未重写） |

**未改动**：`static/apple/*`（前端零改动）、`datalayer.py`、`factors.py`、`ledger.py`、`eypai.py`、`gelhon.py`、`analysis.py`、`divergence.py`、`risk_tags.py` 等。

---

## 四、回测验证（生产镜像口径 · 2026-12-15 冻结）

口径：股票池 主板非 ST、流通市值≥100 亿（1033 只，存在时点偏差需声明）；2015-01-01~2026-12-14；T+1 开盘买；佣金万 1（最低 5 元）+ 印花千 1；涨停/跳空>2% 跳过；TOP N=5；满仓档 20% / 轻仓档 10%。

### A) 定稿配置（exp37 C，生产完整口径）

| 指标 | 值 |
|---|---|
| 信号数 | 2005（满仓档 611 / 轻仓档 1394） |
| 成交笔数 | **218** |
| 累计收益 | **+106.0%** |
| 最大回撤 | **-12.0%** |
| 胜率 | **81.7%**（止盈 178 / 止损 40） |
| 每笔期望 | **+3.99%** |
| 均盈 / 均亏 | +9.89% / -22.26% |
| 负年合计 | -2.0%（9/12 年为正） |
| 中位持有 | 17 个交易日 |
| 盈亏平衡比 `win×avg/100` | 3.26 |

逐年：`{2015:13.9, 2016:-0.5, 2017:2.0, 2018:3.4, 2019:5.2, 2020:3.6, 2021:17.9, 2022:-0.7, 2023:11.8, 2024:6.1, 2025:14.9, 2026:-0.8}`
逐年笔数：`{2015:11, 2016:5, 2017:4, 2018:6, 2019:8, 2020:23, 2021:34, 2022:28, 2023:18, 2024:28, 2025:31, 2026:22}`

### B) 对照组（同一信号集、同一模拟器）

| 方案 | 笔数 | 总收益 | 胜率 | 每笔期望 | 说明 |
|---|---|---|---|---|---|
| **v4.0 定稿 C** | 218 | +106.0% | 81.7% | +3.99% | 生产完整口径（含 atr>6% 降档 + 风险降档 + mkt 闸） |
| A 仅 final_level | 236 | +122.6% | 82.2% | +4.17% | 无 atr/风险降档 |
| B +atr 降档 | 218 | +109.1% | 81.7% | +3.99% | 换回撤 -12.5%→-10.3% |
| D 仅风险降档 | 236 | +115.8% | 81.7% | +3.99% | |
| E 无 mkt 闸 | 236 | +131.6% | 82.2% | +4.17% | 上限参考 |
| 研究基准（旧 v3 追涨） | 313 | +94.9% | 79.9% | +3.25% | 报告原基准 |
| score=100-rsi6 | 235 | +132.6% | 82.1% | — | 评分函数对照 |
| score=-atr_pct | 246 | +67.0% | 76.8% | — | 评分函数对照 |

> 结论：**风险降档/mkt 闸不是「砍收益」，而是把负年从 -4.2% 压到 -2.0%、把单笔最大回撤段削掉**；定稿配置在「胜率 81.7% + 每笔 +3.99%」这个平衡点上，且不依赖单一阈值尖峰。

### C) 分段与样本外（exp37）

| 段 | 笔数 | 总收益 | 回撤 | 胜率 | 每笔 |
|---|---|---|---|---|---|
| 2015–2019 | 31 | +25.7% | -2.6% | 90.3% | +7.92% |
| 2020–2023 | 101 | +38.7% | -15.0% | 78.2% | +3.22% |
| 2024–2026 | 82 | +32.4% | -11.5% | 81.7% | +3.25% |

### D) 稳健性（exp38）

**1) 交易级 bootstrap（5000 次按笔重抽）**

| 统计量 | 95% CI | 中位 |
|---|---|---|
| 胜率 | [76.1%, 86.7%] | 81.7% |
| 每笔期望 | [+2.19%, +5.66%] | +3.99% |
| 盈亏比（总盈/总亏） | [1.42, 2.90] | — |

`P(每笔期望>0)=100%`、`P(胜率>50%)=100%`。

**2) 邻域网格（tFS × tLS，tFR=0.30，tLR=0.25，生产 C 口径）** —— 几乎全平坦：

| tFS \ tLS | 10 | 15 | 20 | 25 |
|---|---|---|---|---|
| 15 | +108 | +108 | +109 | +109 |
| 20 | +108 | +108 | +109 | +109 |
| 25 | +106 | +106 | +107 | +105 |
| 30 | +103 | +103 | +104 | +102 |
| 35 | +102 | +102 | +103 | +101 |

邻域明细（周边 7 组）：笔数 218~219、总收益 +102.9%~+107.7%、回撤 -12.0%~-12.2%、胜率恒 81.7%、每笔 +3.99%~+4.00%。

**3) walk-forward（逐年：只用该年之前数据选参 → 只在该年评估）**

- 2018–2026 共 9 年：合计 180 笔、总 +84.8%、加权胜率 84.5%
- 选参几乎稳定落在网格下界（tFS=15、tLS=10~20、tFR/lLR=0.25/0.20），说明「阈值越低、信号越多」方向单调，**当前 25/15 是保守取值而非过拟合最优点**
- 2016、2017 因训练样本 <20 笔未参与（样本过少不选参）

**4) 年度分布 / leave-one-year-out**

- 年收益均值 +6.4%、中位 +4.4%、正年 9/12、最差 -0.8%、最好 +17.9%
- 去掉任意一年后：总收益 +71.7%（去 2025）~ +110.1%（去 2024），胜率 79.0%~84.2%，每笔 +3.44%~+4.51%（**无单年依赖**）

**5) 成本敏感度（费用×0.5/1/2/3）**：+107.5% / +106.0% / +102.8% / +99.7%（胜率、每笔不变，因每笔 ≥5 元佣金结构）

**6) 单变量剔除（topn 敏感度）**

| topn | 笔数 | 总收益 | 回撤 | 胜率 | 每笔 |
|---|---|---|---|---|---|
| 3 | 148 | +69.9% | -10.7% | 81.1% | +3.85% |
| **5（默认）** | 218 | +106.0% | -12.0% | 81.7% | +3.99% |
| 8 | 313 | +132.2% | -19.4% | 80.5% | +3.61% |
| 10 | 370 | +151.3% | -22.0% | 80.0% | +3.52% |

> topn=5 是回撤/收益平衡点；要更高总收益可把 `screen_top_n` 调到 8~10，代价是回撤翻倍、每笔期望下降。

### E) 研究局限（必须如实声明）

1. 股票池按「当前」流通市值 ≥100 亿筛选，**存在时点偏差**（未用历史逐日市值）；实际盘中 universe 可能含更多中小票。
2. 回测用日线触及语义（low/high），未计滑点与盘中流动性冲击；T+1 开盘价成交假设在极端行情可能偏乐观。
3. 2015–2019 样本仅 31 笔，分段高胜率（90.3%）统计意义弱；2020 后每年 18~34 笔才是主要证据。
4. 单一策略、单一市场（A 股主板）；未做参数集融合或跨品种验证。
5. 本系统无鉴权，不构成投资建议。

---

## 五、前端零改动 & 已知展示差异（cosmetic）

前端 `static/apple/*` **未修改**，所有字段名/结构保持兼容（`resonance(n_hit,total,hits,missing,over)`、`pos_detail(total,p_hi,p_dev,p_250,dist_hi_pct,ma20_dev,pos250,pos60,prox_src)`、`conf_band/conf_bands/conf_offband`、`score_detail{trend,momentum,volume,position}`、`zones/...`、`rr_now/rr_zone/rr_stars/max_chase/pullback_floor/buy_lo_dyn`、`eps_bonus`、`overheat` 等）。以下 5 处为**纯展示文案不一致**（不影响档位与交易判定）：

1. **四色推导中的 `rrz>=2.0`**（`detail.js:189`）：v4 下 `rr_zone` 上限约 1.0，`rr_zone>=2.0` 永不成立 → 前端轻仓路径仅靠 `rr_now>=thr_light_rr(0.25)`；与后端 `rr_now>=0.25 || rr_zone>=0.35` 相比，**后端更宽**（`rr_zone` 在 0.35~1.0 时会多给轻仓）。实测 `rr_now` 最低 0.20、仅 1.6% 信号 <0.30，两者差异极小。
2. **`pos_detail` 面板的旧提示文案**（`detail.js:163-167`）：`p_hi` 现在表示「深度超跌 dev60」、`p_250` 表示「60 日位置」；条件文案「距20日高已超5%」「52周位置<30% 深跌起步不得分」在 v4 下语义已变，仅在 `p_hi===0`（未超跌）或 `p_250===0 && pos250<0.30` 时误显。**数值与总分仍正确**。
3. **`detail.js:193` 硬编码仓位文案**：「满仓猛干→单票全仓」「轻仓尝试→单票半仓（`T.pos_light_pct ?? 50`%）」。v4 实际仓位是 **20% / 10%**（`pos_full_pct / pos_light_pct`）；文案中的 `T.pos_light_pct` 会读到 10，但「半仓/全仓」字样仍写死在 js 里，请以设置页数字为准。
4. **`detail.js`「满仓闸门已过，但过热/风控降档→观望」**：v4 下 `over` 命中 1 条时后端由「满仓→轻仓」并给 `overheat=1`，前端会显示「满仓闸门已过但过热/风控降档→观望」，实际档位为轻仓（`ov.level` 显示正确）。
5. **`eps_bonus`**：v4 已移除 EPS 软加分，接口返回 0（前端 216 行按 falsy 不渲染），无残留显示。

> 后端文案已同步修正（不改前端、不影响判定）：`app._live_px_overwrite` 中 `zone_weak` 的 `_why` 原为「今日下跌未企稳 / 仍在买区下半部」，与 v4 语义（`zone_weak` = 买区**上半部**、赔率偏低）相反，已改为「买区上半部({zp:.0f}%)，赔率偏低」，并按降档后档位分别追加「封顶轻仓（与再评估同口径）」或「不构成买入档，转观望（与再评估同口径）」；`over_buy` 文案由「追高降档」改为「反转不追高，降为观望」。

**兼容性验证**：`engine.allowed_bands` 在 regime 不通过时返回 `[[0,39]]`，前端 `_bandHi<40` → `full=false, light=false` → 显示「观望路径」，与后端 `final_level` 一致 ✓

---

## 六、测试与验证

```
python test_v4.py      # 13 项单测：评分/共振/档位/regime/价位/终评/signals/默认设置
python test_smoke.py   # 真实库取 603893 特征 → basalt → 终评（需 pandas/numpy）
```

- 全模块 `py_compile` 通过（9 个改动文件）
- 生产只读库端到端（`score_and_level`，不写库）：2026-12-14 温度 52.9 → regime 不通过 → 3 只样本全部 `观望`、`band (0,39)`、`pos_detail.total` 与 `score_raw` 自洽 ✓
- `market_temp.compute` 在真实只读库：`score=52.9, zbr=49.02, level='偏弱', data_date='2026-12-14'` ✓
- 未运行 `app.py` 服务端集成（D 盘环境未安装 fastapi），已用桩模块完成 `import app` 与 `score_and_level` 真实调用验证

---

## 七、运维与回滚

- **升级**：覆盖后端 `.py` + `test_*.py` + `README.md` + 本文件；保留 `data/` 与 `llm_config.json`。重启服务生效。
- **旧结论**：`engine_version='v3.0'` 的结论保留在库中；看板按 `engine_mismatch=1` 标注，交易决策类接口（竞价/重估/重筛）只认 `v4.0` 结论；需重跑一轮盘后批生成 v4 结论。
- **缓存**：`data/cache_*.json` 按日期失效；升级当天建议点各页刷新按钮或删除当天的 cache 文件。
- **回滚**：用 `work/backup_v3/`（完整 v3 备份）覆盖回后端文件并重启；settings 里已被迁移的阈值需手工改回（或从备份库恢复）。
- **参数调整**：全部阈值在「设置」页可改（`SETTING_SPEC` 白名单已含新键）；`quantdb._migrate` 只在旧默认值上做一次性迁移，不会覆盖手工值。

---

## 八、给后续维护者的三条提醒

1. **`allowed_bands` / `confidence_band` / `final_level` 依赖 `feats` 内已注入 `market_temp` 与 `zbr`**。任何新调用点在调它们之前必须先补这两个字段（`overview`、`kline`、`rescreen`、`reassess`、`auction` 均已处理）。
2. **`signals.price_verdict` 是唯一价格判定**，竞价/重估/重筛都走它；改语义只改这一处，不要在各模块另写矩阵。tag 词表（`stop/tp1/chase_abort/over_buy/zone_full/zone_light/zone_heavy_down/zone_weak/below_zone/watch/overheat_block/level_block`）被 `auction._map_signals` 与 `app._live_px_overwrite` 依赖，不可增删。
3. **`thr_full_score` 不再是「满仓线」唯一闸**：满仓 = 三共振档位（band_hi≥85）+ 分数 + 乐观 + conf + risk + rr + mkt + regime + 未过热，缺一不可；单独调 `thr_*` 不会把观望票变满仓。
