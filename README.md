# QuantDesk 量化台 v3

轻量 A 股量化系统（无授权门控、无臃肿前端）。

**开箱即用，无需任何大模型。** 不填 LLM 配置时，全部结论由内置公式算法产出（数据同步、筛选、价位线、台账、回测完全不受影响，只是没有自然语言解读）。需要 AI 深析时，在「设置 → LLM 设置」填入任意 OpenAI 兼容接口即可。

> **v2 改造要点**（完整说明见 [`docs/archive/V2改造说明.md`](docs/archive/V2改造说明.md)，问题清单见 [`docs/archive/评估报告_v1.md`](docs/archive/评估报告_v1.md)）
> ① 价位线可执行：真实赔率中位 0.20 → 1.56，风险预算锁 -3%~-8%，止盈 ≥+6%
> ② 台账 T+1/T+5 分表、次日开盘入场、扣 0.12% 费用、剔除前视样本
> ③ 盘中三模块加时间窗守卫（竞价 9:25–9:35、再评估 9:30–10:40）
> ④ 结论幂等 / WAL / 日志落盘 / 数据体检 / 静态文件 / `/healthz` / 入参校验 / 前端转义
> ⑤ **v2.2（12-10）**：量能维补满 25（四维满分回到 100）；榜单按 `score_raw` 排序（与定档同口径）；
> 竞价与盘中重估对「越买区上沿」统一口径；重估量能达标线接入设置；清理死代码

## LLM 配置（可选）

系统对 LLM 是**完全可选的**，两种运行模式：

| 模式 | 条件 | 行为 |
|---|---|---|
| **本地公式算法**（默认） | 设置页三项全空 | 不发任何外部请求，结论由内置公式产出，速度最快（单只 <0.01 秒） |
| **大模型深析** | 填了 API 地址 + 模型名称 | 逐只调 LLM 给出自然语言解读；失败自动回落公式，不会中断跑批 |

### 怎么配

打开 **设置 → LLM 设置**，填三个字段后点「保存并生效」（**即时生效，无需重启**）：

| 字段 | 说明 | 示例 |
|---|---|---|
| API 地址 | OpenAI 兼容的 chat/completions 端点 | `https://api.deepseek.com/chat/completions` |
| API 密钥 | 服务商 Key；本地模型留空 | `sk-...` |
| 模型名称 | 该接口支持的模型名 | `deepseek-chat` |

- 「🧪 连通测试」可先验证 Key/模型是否可用，再保存。
- 「清空（改用本地算法）」一键回到零依赖模式。
- 密钥只写入本地 `llm_config.json`，页面不回显；留空保存表示"不修改已有密钥"。

### 兼容范围

任何 OpenAI 兼容接口均可，例如：

```
DeepSeek     https://api.deepseek.com/chat/completions            deepseek-chat
通义千问      https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions   qwen-plus
魔搭         https://api-inference.modelscope.cn/v1/chat/completions   Qwen/Qwen3-8B
本地 Ollama  http://127.0.0.1:11434/v1/chat/completions            qwen2.5:14b
```

高级选项（超时、重试、最小调用间隔、兜底策略）见 `llm_config.example.json`，也可用环境变量 `QUANTDESK_LLM_URL` / `QUANTDESK_LLM_MODEL` / `QUANTDESK_LLM_KEY` 覆盖。

## 访问

**http://127.0.0.1:4917**（默认只绑本机；需要局域网访问再设 `QUANTDESK_HOST=0.0.0.0`，但请自行评估风险）

- 启动：双击 `start_quantdesk.vbs`（**全程无窗口**，含看门狗；会自动等 `/healthz` 就绪）
  也可用 `start_quantdesk.bat`（会先弹一次控制台窗口）
- 停止：双击 `stop_quantdesk.vbs`，或 `start_quantdesk.bat -stop`
- 盘中口径：交易时段（9:25–11:30 / 13:00–15:00）点「跑一轮」自动记为 `intraday`，只作盘中参考、**不进台账与 IC**；盘后批请在 15:05 后跑（未完成的当日 bar 会被自动重拉覆盖）
- 维护：`C:\QuantDesk\qt.bat check`（体检）/ `fix-etf` / `rebuild-ledger` / `backup` / `vacuum` / `prune-kline 5` / `test`
- 就绪检查：`http://127.0.0.1:4917/healthz`（含 DB / LLM 通道 / 最新 K 线 / 跑批状态）
- 日志：`data/quantdesk.log`（2MB×5 轮转）；跑批记录在 `task_runs` 表
- 注意：冷启动慢（akshare import + 启动迁移），30 秒内连不上属正常

## 每日动线（时间窗是硬约束，超窗页面会红条提示）

| 时间 | 动作 | 有效窗口 |
|---|---|---|
| 9:25–9:35 | 「竞价策略」→ 🕘验真竞价 | **仅这 10 分钟**；超窗后量能列显示 `—`、verdict 标「非竞价时段」 |
| 9:30–10:40 | 「开盘再评估」（取 9:30–10:00 第一根 30 分钟 bar） | 超窗不给判定 |
| 10:00 后 | 盘中重筛（显示 `数据时点` 与 `打分基于 12-08 收盘`） | 全天可跑，但打分口径是日 K |
| 15:05 后 | 「盘后跑一轮」：同步罗盘/情绪/暗盘/行业 → 数据体检 → 台账核对 → 全市场筛选 → 分析自选+筛选+模拟盘 → 落结论 | 推荐 |

## 架构

| 模块 | 文件 | 职责 |
|---|---|---|
| 主服务 | `app.py` | FastAPI 手动触发跑批；`score_and_level()` 统一分析链路；模拟盘；数据体检；`/healthz` |
| 存储 | `quantdb.py` | SQLite(WAL)；结论幂等 upsert；台账拆周期；设置白名单；迁移 |
| 数据 | `datalayer.py` | 新浪日K + 东财/腾讯补当日 bar；超时保护；ETF 拆分归一化；补 bar 三重门禁 |
| 量化引擎 | `engine.py` | 四维评分 25×4 → `score_raw`；ATR 结构化价位；赔率 `rr_now/rr_zone`；四色终评 |
| 因子服务 | `factors.py` | RS 相对强度（Minervini ±3）+ 大盘 β（±10）+ 行业 β（±4），app/screener 共用 |
| LLM 深析 | `basalt_brain.py` | 任意 OpenAI 兼容接口；输出 clip 校验；重试；无配置时自动走公式兜底 |
| 筛选器 | `screener.py` | 全市场预筛 → 打分 + 因子 → top15 → 质量过滤 → `screen_picks`（不自动进自选） |
| 竞价策略 | `auction.py` | 9:25–9:35 快照；买区上下沿 + 破位判定；大盘情绪用新鲜快照 |
| 开盘再评估 | `reassess.py` | 9:30–10:00 第一根 30 分钟 K 线；量能基准 = 信号日成交额 |
| 回测台账 | `ledger.py` | T+1/T+5 固定周期；次日开盘入场；扣费用；前视样本隔离；策略体检 |
| 鳄鱼罗盘 | `eypai.py` | 大盘评级/风格/预警 + 11 年情绪时序 + 期指基差 → 大盘因子（带缓存） |
| 暗盘魔方 | `gelhon.py` | 格隆汇专栏 → LLM 提炼（无 LLM 时纯抓取）；同花顺90板块 + 新浪行业成分映射 → 行业因子（带缓存） |
| 模拟炒股 | `app.py` + 前端 | 11 万本金、最多 3 只、100 股整数倍、扣 0.12% 费用；盘后跑批跟随出四色 |
| 维护 CLI | `maintain.py` | `check / fix-etf / rebuild-ledger / vacuum / prune-kline / backup` |
| 前端 | `static/index.html` | 单文件：7+1 页签（含 📋 数据质量）、全局转义、统一请求、单一轮询 |

## 价位线口径（v3，与 engine.price_zones 一致）

```
N   = max(ATR20, 现价×1.5%)
止损 sl = 现价 − clamp(1.6×ATR20, 3%, 8%)        # ATR 驱动，封顶 −8% 下限 −3%
止盈 tp1 = max(现价+2.4N, 现价×1.06, 20日高×1.01)，封顶 close+6N、+30%；新鲜压力位时 ≤ 现价×1.08
　　 tp2 = max(现价+4N, tp1×1.10, 60日高)，封顶 +60%
买区 buy_hi = 现价×1.005
　　 buy_lo = max(MA10, 现价−1.2N, 现价×0.96, sl×1.005)，且下沿距止损 ≥ 1×ATR
赔率 rr_now  = (tp1−现价)/(现价−sl)                # 现价入场，封顶 20
　　 rr_zone = (tp1−buy_lo)/(buy_lo−sl)            # 回踩入场
操作 action = 现价可买(rr_now≥2.0) / 等回踩再买(rr_zone≥2.0) / 不参与
```

## 四色结论规则（阈值一律读 settings，单一真值）

- 🟢 **满仓猛干**：机器档位上限 ≥85（三条共振全中且60日位置<70%、RSI6<80）且 `score_raw ≥ thr_full_score` 且 LLM 观点乐观（无 LLM 时用公式观点）且 信心 ≥ thr_full_conf 且 风险 ≤ 0.55 且 **现价赔率 ≥ thr_full_rr** 且 **大盘因子 > −6**；另需过 full_gates（档位+大盘+不过热+市场温度≥50）
- 🟡 **轻仓尝试**：`score_raw ≥ thr_light_score` 且（现价赔率 ≥ thr_light_rr 或 回踩赔率 ≥ RR_ZONE_ACTION=2.0）——**不依赖 LLM 观点**（v4/B2）
- ⚪ **观望**：其余
- 🔴 **立即止损**：持仓（设置 holdings ∪ 模拟盘持仓）跌破止损线
- 过热降级：RSI6≥80 / 60日位置≥95% / 20日涨≥25% → 买入档降观望（is_overheat 唯一口径）

> 阈值吃的是 `score_raw`（四维原始分 0~100）。大盘/行业/RS 因子只做展示与"大盘否决"，不再整体平移阈值——否则大盘一强，满仓数量会随情绪膨胀。

## 数据口径

- K线：新浪 qfq 日K（收盘后更新滞后，东财/腾讯补当日）；ETF 走 `fund_etf_hist_sina` 并**自动归一化拆分跳变**
- 当日 bar：15:05 后用快照补，标记 `is_synthetic=1`；`sync_code` 覆盖最近 10 个交易日，**次日真实 bar 自动覆盖合成 bar**
- 结论来源：`watchlist` / `screen` / `sim`；同一 `(code,date,session,source)` 只保留一条（跑批幂等）
- 台账：只统计 `horizon='T1' AND lookahead=0`；入场价 = 次日开盘；收益扣 `ledger_fee_pct`（默认 0.12%）
- 参数冻结：**40 笔且 ≥10 个交易日**之前不要调参（体检页会提示）

## API

```
GET  /healthz                      健康检查（DB/LLM通道/最新bar/任务）
GET  /api/overview                 结论看板总览（含 data_quality/risk_notice）
GET  /api/kline/{code}             K线200根+features（历史<60根时 features=null）
POST /api/run {session,screen}     跑批（幂等，可重复点）
POST /api/run/reset                复位卡死的跑批状态
GET  /api/auction[?refresh=1]      竞价策略（含 window_ok/window_msg）
GET  /api/reassess[?refresh=1]     开盘再评估（含 window_ok/window_msg）
GET  /api/rescreen[?refresh=1]     盘中重筛（含 bar_date）
GET  /api/ledger                   台账 + T+1/T+5 统计
GET  /api/healthcheck[?refresh=1]  策略体检
GET  /api/dataquality              数据质量体检 {items,score}
GET  /api/analysis                 有效性分析（RankIC/分层/期望值/净值回撤）
GET  /api/eypai                    鳄鱼罗盘+情绪+基差
GET  /api/gelh[?refresh=1]         暗盘魔方
GET|POST /api/watchlist            自选池（POST 代码须 6 位数字）
GET|POST /api/settings             设置（POST 白名单校验，非法值 400）
GET  /api/llm                      LLM 通道状态（脱敏，不回 Key）
GET  /api/llm/config               当前 LLM 配置回填（地址/模型/是否有 Key/模式）
POST /api/llm/config               保存 LLM 配置并热生效 {url,api_key,model}（三项留空=公式模式）
GET  /api/sim                      模拟盘
POST /api/sim/buy {code,price?,shares}
POST /api/sim/sell {code}
```

## v2 首跑实测（2026-12-09 凌晨，暂存实例）

- 数据体检：`/api/dataquality` 会返回 error/warn/ok 明细；首跑前 prod 库存在 2 个既有问题（ETF 拆分跳变、结论数据日落后），跑完 `maintain.py fix-etf` 后清零
- 跑批：EPS 5,851 只 / 快照 5,224 只（v1 是 3,194，`sync_ext` 覆盖已补 30/68 开头）/ 行业 90 板块 / 成分映射 8,622 只
- 台账：旧 20 行自动标记为前视样本（保留留档、不计统计）；新样本从下一次盘后批开始累计
- 单次盘后批耗时：约 5~8 分钟（数据同步占大头，LLM 单只约 2 秒）

## 已知坑（维护备忘）

- **改 `.vbs` / `.bat` 必须纯 ASCII**：cmd 按 GBK、wscript 按 ANSI 解析，文件里出现 UTF-8 中文会吞掉行尾换行，报 `800A0401 语句未结束`
- **改 `.py` 必须重启服务才生效**（Python 启动时已把模块读进内存）；改 `.js` / `.css` 只需刷新页面
- **长驻服务要由看门狗托管**：`pythonw` + `CREATE_NO_WINDOW` 起进程才不受终端会话回收影响；看门狗已改为 psutil + socket 探测，不会再弹控制台窗口
- **配置里的 `--good` / `--bad` 绑定涨跌语义**（A 股红涨绿跌），不能当通用"健康/成功"色用
- 东财 EM 接口白天/盘后基本全断 → 新浪+腾讯+同花顺兜底；v2 已把东财兜底改成 qfq + 成交量×100，接口恢复后不会口径错乱
- 新浪日 K 收盘后 17~19 点才更新 → 盘后跑批若在 15:05~17:00 之间跑，当日 bar 是快照补的合成 bar（已标记、次日覆盖、不计回测）
- ECharts 首帧 markLine 标签错位 → `setTimeout(()=>chart.resize(),60)` 修复（保持）
- zrender 每次 mousemove 重设行内 cursor → 自定义光标必须 class+`!important`
- inside dataZoom `moveOnMouseMove:true` = 悬停平移（要按住拖必须 false）
- 连续计数类指标（九转/连板）取数窗口 ≥ 序列长+预热，否则窗口起点信号必丢
- 改公式必须升 `engine.VERSION` 并落库，否则台账无法复现（v1 就是因此 20 行对不上）
- `maintain.py prune-kline 5` 可把 DB 从 154MB 降到约 20MB（指标最长只需 250 交易日）
- `qt expand-rs`：补齐全市场日K（腾讯轻量源，400 根/只），供 RS 全市场百分位，可多次续跑
- 台账费用按 `ledger_pos_amount`（默认 36667=11万/3仓）计，最低 5 元佣金仍生效
- 年内翻倍票默认放行（`screen_ytd_max=0`；填 2 恢复旧版硬剔除）
- **跑批耗时长是正常的**：全市场约 640 只候选打分 + 逐只 LLM 分析，一轮 10~15 分钟；看板日志面板已自动刷新，不必手动 F5

## v3.2 策略优化（2026-12-20）

> ⚠️ **红队复核与用户口径更正（2026-12-20 晚，最终版）：** 文档中的 55.4%/+1.805%/CAGR 13.63%/Sharpe 2.01 **只在 frozen 1,073 只研究票池复现**（未含 fmv≥100亿，不是用户原策略），不能作预期。
> 用户裁定：**保留原策略 `fmv≥100亿`（不炒小炒差），去掉换手 0.5–20% 限制**（当前快照换手不代表历史每日，历史无逐日换手数据）；取消 v32_universe 冻结。
> 按最终口径（00/60 主板非ST + fmv≥100亿，1,025 只）重算：旧基准 285 笔 49.5%/+0.94%/PF1.47/CAGR 8.06%/MDD -38.41%/Sharpe 0.86；**S2 170 笔 54.1%/+1.52%/PF2.04/CAGR 11.07%/MDD -11.20%/Sharpe 1.65**；S1 227 笔 51.1%/+1.30%/CAGR 11.47%/MDD -11.91%/Sharpe 1.52。2015–2016：S2 7 笔 +2.95%，旧基准 18 笔 -3.67%（小样本）。
> 已恢复 `fmv_min=100`、`turnover_min=0`、`turnover_max=100`。详见 [docs/OPT_20261220_REDTEAM.md](docs/OPT_20261220_REDTEAM.md)（§0.2）。
>
> **网格复核（T+1…T+90 × 仓位 0–100%，真实收盘逐日盯市）：** 见 [docs/OPT_20261220_GRID_T1_T90_POS.md](docs/OPT_20261220_GRID_T1_T90_POS.md)。真实收盘下当前 T+3/50% 为 CAGR 9.75%、MDD -13.65%、Sharpe 0.83（169 笔共同样本；全 170 笔 11.04%/-13.65%/0.92）；**T+2/50% 为 10.71%/-10.77%/1.07（全 170 笔 11.91%/-10.77%/1.15）**，4 段滚动前推全为正；长持有（≥20）与仓位≥80% 风险调整更差。T+3 的线性 Sharpe 1.65 已被真实收盘 Sharpe 0.92 取代。**用户确认后已采用 T+2 / 单票 50%：看板文案、台账新增 T2（保留 T1/T3/T5）、文档已同步**；T+1 为更稳备选（全 170 笔 CAGR9.69%、MDD-9.16%、Sharpe1.17）。
>
> **当前主策略 S3（2026-12-21 用户确认采用 filter-first F1_jinji；命名统一 S3/S4/S5…）**：**全票池先判可买入，再按分数取每日第1**；筛选榜仍展示公式可买档 top15（仅展示，不截断主榜）。过滤：全市场成交额近250日分位 **≥56%**、量比 **2.0–6.0**、pos60 **≤0.92**、ATR20 **≤4.5%**、ret60 **≤26%**、市场情绪 **jinji_ma5 ≤32.22**（2021–25 90分位）；`fmv≥100亿`、不限换手；竞价仍“出手/谨慎出手”；T+2、50%×5槽。研究见 [research_opt/opt_2026/REPORT.md](research_opt/opt_2026/REPORT.md)：2021–2026 358笔、胜率53.1%、均值+1.21%、PF1.85、CAGR46.69%、MDD-11.38%、Sharpe1.94、Calmar4.10；2026留出 CAGR60.2%/Sharpe2.09；逐年全正；0.3%费仍CAGR40.1%/Sharpe1.72。**DSR≈0.849 未过显著性门槛、参数事后筛选，先纸面/小仓 A/B，不构成收益承诺。**
>
> **看板口径（S3）**：`筛选榜（公式可买档 top15）` = 先按分数展示的原始候选（`screen_top`；`quality_pass=1` 只表示通过质量/情绪过滤、供展示，不等于主榜 picks）；`买入信号（主榜）` = 最新交易日 `screen_picks` 且结论为满仓/轻仓的票（**S3 每日至多1只=全票池过滤后按分数第1**，不含自选/观察池/重筛的“可试探”）。旧页面“待深析”来自 `overview.picks` 回退到 12-17 旧榜且 12-17 结论被 superseded；已修为只取 latest_trade_date，竞价页加“来源=主榜/自选”列并只把主榜票当买入信号。
>
> **盘中重估 / 盘中重筛（v3.2.2 重构；重筛 v4 新增去量能轻仓榜）**：盘中重估只重估两个榜——筛选榜（screen_top top15，公式可买档）和买入信号（screen_picks@最新交易日），显示原档位→现价判定（`verdict`/`signal_changed`），不再扫自选/持仓/预备池；盘中重筛主结果只找“现价当下就有买入信号（level 为满仓/轻仓且通过质量过滤）”的票，**没有则 fallback：展示观望中分数最高的一只（仅观察、不买）**。预备池 `watchpool/trendpool` 暂不参与主策略/盘后深析/结论池/重估/重筛/买入信号，仅保留独立观察页；不再出现“买入信号 26 只”。
>
> **盘中重筛新增「轻仓候选榜（去量能限制）」（v4，2026-12-21）**：`/api/rescreen` 在原有 `rows` 之外返回 `light_rows`。候选口径：**去掉个股量比 2.0–6.0 与全市场成交额近250日分位≥56% 两条量能限制**，保留 `pos60≤0.92`、`ret60≤26`、`ATR20≤4.5%`、`jinji_ma5≤32.22`（盘中 emo 尚未更新时 jinji 用最近已落库交易日；不要求 emo 覆盖当日）；按实时 `score_raw` 降序取 **top15**。**只有分数第1名** 会用实时价 + `signals.price_verdict` / 盘中守卫判定（最高只给“轻仓尝试”、可给“观望”）；**第2–15名一律仅备选观望**，避免把一榜公式可买候选都当轻仓买入信号（与主策略“每天只买排名第1”一致）。不调用 LLM、不写 `conclusions`、不进入 `screen_picks`/竞价/台账。前端在盘中重筛页单列该榜并实时更新价格/买区位置；主榜 `rows` 与 fallback 逻辑不受影响。
>
> **两个信号榜（S3 起）：** ① **正常买入信号（主榜）** = `screen_picks`@最新交易日且结论为满仓/轻仓；S3 只保存**全票池过滤后按分数排名第1的唯一1只**（`screen_picks` 每日至多1行，台账/竞价也只认它）。② **待量能观察** = 筛选榜 top15 中「量比2–6、60日位置≤92%、60日涨幅≤26%、ATR20≤4.5%、jinji_ma5≤32.22」等其他质量/情绪条件全部通过，**只差全市场成交额近250日分位≥56%** 的票（`screen_top.need_volume=1`，仅观察，不是买入信号）。
>
> **档位统一口径（v3.2.3）：** 除盘中重筛页的「轻仓候选榜（去量能限制）」独立展示外，只有 **主榜 `screen_picks`@最新交易日** 可以是满仓/轻仓；自选股、持仓、重筛主结果、screen_candidate 等非主榜票即使个股分析给出买入档，`/api/overview`、看板 KPI、我的自选、竞价页也一律按 **观望** 展示（`level_orig` 保留原档供调试），不再出现“主榜 0 只但我的自选显示轻仓尝试”。盘后批对自选（source=watchlist）且不在 picks 的票也直接保存为观望；603868 飞科电器 12-18 已由轻仓尝试改为观望（自选仅保留评分/理由/等回踩文字作观察）。

- 完整报告与落地记录见 [docs/OPT_20261220_V3_STRATEGY.md](docs/OPT_20261220_V3_STRATEGY.md)；研究证据在 `research_opt/`。
- 当前主策略 **S3**（filter-first）：T 日收盘先对**全部公式可买档**施加质量/情绪过滤 **量比 2.0–6.0、60日位置≤0.92、全市场成交额近250日分位≥56%、60日涨幅≤26%、ATR20%≤4.5%、jinji_ma5≤32.22** → 再按（满仓优先, score_raw 降序, code）取**每日第1只**（其余通过票只展示，不进主榜/台账/竞价）；T+1 竞价沿用现行规则（买区上半部、gap>0）→ T+1 开盘买、**T+2 收盘卖**；每笔 50%、最多 5 仓、闲置现金按 2% 年化。筛选榜 top15 仅按分数展示公式可买档，不再用于事前截断。
- **票池**：00/60 主板非 ST、`ext_quote.float_mv≥100亿`、不限换手（不再冻结 `v32_universe`；旧 1,073 冻结已废止）。fmv 用当前快照过滤历史属近似。
- 回测（S3，2021–2026，净费 0.127%，真实收盘）：358 笔，胜率 53.1%、单笔均值 +1.21%、PF 1.85；组合 50%×5槽 **CAGR 46.69%、MDD -11.38%、Sharpe 1.94、Calmar 4.10**；2026 留出（用≤2025阈值）CAGR60.19%/MDD-10.57%/Sharpe2.09。逐年：2021+107.9%、2022+15.6%、2023+35.7%、2024+8.5%、2025+75.6%、2026(至12-18)+60.2%。详见 `research_opt/opt_2026/REPORT.md`。
- 风险提示：D 是从 155,520 组联合网格中按跨期稳健性事后筛出的固定候选，不是自动选参；2015–2020 与 2023–2026 留出表现较好，但 **2022 年 -0.7%（基线 +8.9%）、2026 年 26.4%（基线 33.0%）跑输基线**；参数搜索/当前 fmv 快照仍有偏差，不能外推；先纸面/小仓验证。
- 运维：Windows 上 `POST /api/run` 由独立子进程 `run_paper_batch.py` 跑批（避免 akshare 的 py_mini_racer 在服务线程 V8 abort）；台账新增 T+3。**2026-12-21 起台账只记录“我们出手”：必须是竞价页落库的 `auction_hist` 出手/谨慎出手，入场价用竞价价；没有竞价确认（含没打开竞价页）不入账，已移除按次日开盘价自动补记。** 旧台账已于 2026-12-21 清空，从下一交易日起重新记录。
- 复现：`python -X utf8 backtest_strategy.py`（约 6 分钟）与 `python -X utf8 tests/test_v32_strategy.py`（约 1 秒）。
