# QuantDesk · A 股量化决策台

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)
![LLM](https://img.shields.io/badge/LLM-Optional-22c55e)
![License](https://img.shields.io/badge/License-MIT-blue)

单机部署的 A 股量化研究系统。以**可复现的评分模型**替代主观判断，把「选股 → 定价 → 定档 → 复盘」做成一条有明确口径的流水线。

> **设计原则**
> **零依赖可运行** — 不接任何大模型也能产出完整结论，内置公式引擎兜底，永久免费、离线可用。
> **口径单一真值** — 评分、价位、档位阈值全部收敛到唯一实现，杜绝同一只票在不同页面给出不同答案。
> **可复现** — 公式版本随结论一起落库，任一条历史结论都能追溯到当时的计算逻辑。
> **只记事实** — 台账剔除前视样本，入场价取次日开盘，扣真实费率，不用回测美化结果。

---

## 目录

- [核心特性](#核心特性)
- [快速开始](#快速开始)
- [系统架构](#系统架构)
- [决策模型](#决策模型)
- [每日动线](#每日动线)
- [配置](#配置)
- [数据口径](#数据口径)
- [HTTP API](#http-api)
- [运维](#运维)
- [常见问题](#常见问题)
- [免责声明](#免责声明)

---

## 核心特性

| 能力 | 说明 |
|---|---|
| **全市场量化筛选** | 主板 + 非 ST + 市值/换手/价格前置过滤，候选约 640 只，按原始评分取前 N，不依赖成交额排序 |
| **四维评分体系** | 趋势 / 动量 / 量能 / 结构，各 25 分、满分 100；阈值只吃原始分，不被大盘情绪整体平移 |
| **结构化价位线** | 基于 ATR 的止损/止盈/买区，赔率可计算、可执行，封顶风险预算 |
| **四色决策** | 满仓猛干 / 轻仓尝试 / 观望 / 立即止损，规则显式可审 |
| **盘中三模块** | 竞价验真（9:25–9:35）、开盘再评估（9:30–10:40）、盘中重筛，均带硬时间窗守卫 |
| **环境因子双口径** | 盘后因子（鳄鱼罗盘/情绪，收盘定稿）用于盘后跑批与回测；盘中因子（实时指数/市场宽度/日内基差/成交动能）用于盘中重筛重估，盘中可激进放行、盘后重算覆盖 |
| **可复现台账** | T+1 / T+5 固定周期，次日开盘入场，扣 0.12% 费用，前视样本隔离 |
| **有效性验证** | RankIC、分层层收益、期望值、净值与回撤，用数据检验模型而非感觉 |
| **数据体检** | 自选/关注池覆盖率、快照新鲜度、复权连续性，异常项一目了然 |
| **模拟盘** | 11 万本金、最多 3 仓、整手交易、含费用，盘后自动跟随出结论 |
| **可选 AI 深析** | 任意 OpenAI 兼容接口；未配置时自动回落公式引擎，不中断流水线 |

---

## 快速开始

```bash
# 1. 安装依赖（Python 3.11）
pip install -r requirements.txt

# 2. 启动
#    Windows:  双击 start_quantdesk.vbs（无窗口，看门狗托管）
#    Linux/macOS: ./run.sh --daemon

# 3. 打开面板
#    http://127.0.0.1:4917
```

首次跑批建议在 **15:05 之后**点「盘后跑一轮」，系统会自动建库并完成全量同步（约 5–8 分钟）。

> **开箱即用的含义**：不需要 API Key、不需要本地模型、不需要额外配置。
> 持仓与自选默认为空，进入「设置」按需填写；空仓状态下系统只做选股与观察，不产生止损提示。

---

## 系统架构

```mermaid
flowchart TB
    subgraph DATA["数据层"]
        d1["新浪 / 腾讯日K<br/>全市场快照"]
        d2["鳄鱼罗盘 / 暗盘魔方<br/>情绪与基差"]
    end
    subgraph CORE["计算层"]
        c1["datalayer<br/>复权归一 · 补 bar 门禁"]
        c2["engine<br/>四维评分 · ATR 价位"]
        c3["factors<br/>RS 相对强度 · 大盘/行业 β"]
        c4["screener<br/>全市场筛选"]
    end
    subgraph DECIDE["决策层"]
        e1["score_and_level<br/>统一分析链路"]
        e2["LLM 深析<br/>可选 · 失败即兜底"]
        e3["四色结论<br/>+ 价位线 + 赔率"]
    end
    subgraph STORE["存储与呈现"]
        f1[("SQLite WAL<br/>结论幂等 upsert")]
        f2["Web 看板<br/>HTTP API"]
    end
    d1 --> c1
    d2 --> c1
    c1 --> c2
    c2 --> c3
    c3 --> c4
    c4 --> e1
    c2 --> e1
    e1 --> e2
    e2 --> e3
    e3 --> f1
    f1 --> f2
```

| 模块 | 文件 | 职责 |
|---|---|---|
| 主服务 | `app.py` | FastAPI；`score_and_level()` 统一分析链路；模拟盘；数据体检；`/healthz` |
| 存储 | `quantdb.py` | SQLite(WAL)；结论幂等 upsert；台账拆周期；设置白名单；迁移 |
| 数据 | `datalayer.py` | 新浪日K + 东财/腾讯补当日 bar；超时保护；ETF 拆分归一化；补 bar 三重门禁 |
| 量化引擎 | `engine.py` | 四维评分 25×4 → `score_raw`；ATR 结构化价位；赔率；四色终评 |
| 因子服务 | `factors.py` | RS 相对强度（Minervini ±3）+ 大盘 β（±10）+ 行业 β（±4） |
| LLM 深析 | `basalt_brain.py` | 任意 OpenAI 兼容接口；输出 clip 校验；重试；未配置即公式兜底 |
| 筛选器 | `screener.py` | 全市场预筛 → 打分 + 因子 → topN 入 `screen_picks`（不自动进自选） |
| 竞价策略 | `auction.py` | 9:25–9:35 快照；买区上下沿 + 破位判定 |
| 开盘再评估 | `reassess.py` | 9:30–10:00 首根 30 分钟 K 线；量能基准 = 信号日成交额 |
| 回测台账 | `ledger.py` | T+1/T+5 固定周期；次日开盘入场；扣费用；前视样本隔离 |
| 鳄鱼罗盘 | `eypai.py` | 大盘评级/风格/预警 + 情绪时序 + 期指基差 → 大盘因子 |
| 暗盘魔方 | `gelhon.py` | 格隆汇专栏 → 行业情绪；同花顺板块 + 新浪成分映射 → 行业因子 |
| 维护 CLI | `maintain.py` | `check / fix-etf / rebuild-ledger / vacuum / prune-kline / backup` |
| 前端 | `static/apple/` | 模块化页面：仪表盘、结论看板、台账、竞价、重估、模拟盘、设置、数据质量 |

---

## 决策模型

### 四维评分

| 维度 | 满分 | 关注点 |
|---|---|---|
| 趋势 | 25 | 均线排列、斜率、结构完整性 |
| 动量 | 25 | 涨幅强度、RSI、相对强弱 |
| 量能 | 25 | 量比、放量质量、换手健康度 |
| 结构 | 25 | 60 日位置、回撤幅度、平台形态 |

`score_raw` = 四维之和（0–100）。**阈值只吃原始分**，大盘/行业/RS 因子用于展示与「大盘否决」，不会整体平移阈值——否则市场一强，满仓数量会随情绪膨胀。

### 价位线（与 `engine.price_zones` 一致）

```
N        = max(ATR20, 现价 × 1.5%)
止损 sl   = 现价 − clamp(1.6 × ATR20, 3%, 8%)      # ATR 驱动，封顶 −8%
止盈 tp1  = max(现价 + 2.4N, 现价 × 1.06, 20日高 × 1.01)
           封顶 close + 6N、+30%；新鲜压力位时 ≤ 现价 × 1.08
　　 tp2  = max(现价 + 4N, tp1 × 1.10, 60日高)，封顶 +60%
买区 hi   = 现价 × 1.005
　　 lo   = max(MA10, 现价 − 1.2N, 现价 × 0.96, sl × 1.005)，距止损 ≥ 1 × ATR
赔率 now  = (tp1 − 现价) / (现价 − sl)              # 现价入场，封顶 20
　　 zone = (tp1 − buy_lo) / (buy_lo − sl)           # 回踩入场
```

### 四色结论

| 档位 | 触发条件 |
|---|---|
| 🟢 **满仓猛干** | 机器档位上限 ≥85（三条共振全中、60 日位置 <70%、RSI6 <80）且 `score_raw ≥ thr_full_score` 且 LLM 观点乐观（无 LLM 用公式观点）且 信心 ≥ `thr_full_conf` 且 风险 ≤ 0.55 且 现价赔率 ≥ `thr_full_rr` 且 大盘因子 > −6；另需过 full_gates（档位/大盘/不过热/市场温度 ≥50） |
| 🟡 **轻仓尝试** | `score_raw ≥ thr_light_score` 且（现价赔率 ≥ `thr_light_rr` 或 回踩赔率 ≥ 2.0）——**不依赖 LLM 观点** |
| ⚪ **观望** | 其余情形 |
| 🔴 **立即止损** | 持仓（设置 holdings ∪ 模拟盘）跌破止损线 |

**过热降级**：RSI6 ≥80 / 60 日位置 ≥95% / 20 日涨幅 ≥25% → 买入档降为观望。

### 环境因子双口径（v4.2）

大盘环境因子 `market_factor(db, mode)` 统一入口，两种口径同量纲（限幅 ±10）：

| 口径 | 数据源 | 用途 |
|---|---|---|
| `postmarket` | 鳄鱼罗盘得分率、炸板率分位、成交额分位、IF 基差 20 日变化（`emo_daily`/`eypai_daily`，收盘定稿） | 盘后跑批、回测、台账 |
| `intraday` | 五大指数等权涨跌幅、spot 涨跌家数比、IF/IM 日内基差、成交额时间进度（`live_market.py`，实时） | 盘中重筛、盘中重估 |

盘中模式默认「激进放行」——不看昨日收盘 regime 闸（温度/炸板率），但**满仓 8 道质量闸（机器档位≥85、分数、乐观、信心、风险≤0.55、赔率、大盘>−6、未过热）全部保留**。盘后跑批会把当日盘中买入档票以 `rescreen_pm` 用盘后因子重算定稿，自动顶替盘中结论，避免盘中口径残留。

---

## 每日动线

时间窗是硬约束，越窗页面会红条提示。

| 时间 | 动作 | 有效窗口 |
|---|---|---|
| 9:25–9:35 | 竞价策略 · 验真竞价 | **仅这 10 分钟**；越窗后量能列显示 `—` |
| 9:30–10:40 | 开盘再评估（取 9:30–10:00 首根 30 分钟 bar） | 越窗不给判定 |
| 10:00 后 | 盘中重筛 | 全天可跑；用实时盘中因子，档位详情标「盘中重筛·时点」 |
| **15:05 后** | 盘后跑一轮：同步罗盘/情绪/行业 → 数据体检 → 台账核对 → 全市场筛选 → 分析自选+筛选+预备池+模拟盘+当日盘中买入档 → 用盘后因子重算定稿 | 推荐 |

盘中「跑一轮」自动记为 `intraday`，仅作参考、**不进台账与 IC**；当日盘中买入档票会在盘后批中用盘后因子重算并顶替（source=`rescreen_pm`），确保看板最终显示的是盘后定稿口径。

---

## 配置

### LLM（可选）

系统对 LLM **完全可选**，两种模式：

| 模式 | 条件 | 行为 |
|---|---|---|
| **公式引擎**（默认） | 三项全空 | 不发外部请求，单只 <0.01 秒，结论完整 |
| **AI 深析** | 填了 API 地址 + 模型名 | 逐只生成自然语言解读；失败自动回落公式，不中断跑批 |

打开 **设置 → LLM 设置** 填写，点「保存并生效」，**即时生效、无需重启**：

| 字段 | 示例 |
|---|---|
| API 地址 | `https://desktop-uqaoqeb-2.tailfea84a.ts.net/v1/chat/completions` |
| API 密钥 | `sk-...`（本地模型可留空） |
| 模型名称 | `basalt` |

> 当前线上配置为 **basalt 单通道**（Tailscale Funnel + LiteLLM 远程推理）。basalt 不可用时自动回落本地公式，不中断跑批。可随时在设置页改成任意 OpenAI 兼容服务。

- 「🧪 连通测试」先验证再保存；「清空（改用本地算法）」一键回到零依赖模式
- 密钥仅写入本地 `llm_config.json`，页面不回显；留空保存 = 不修改已有密钥

**兼容任意 OpenAI 协议服务**：

```
DeepSeek     https://api.deepseek.com/chat/completions                           deepseek-chat
通义千问      https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions  qwen-plus
魔搭         https://api-inference.modelscope.cn/v1/chat/completions             Qwen/Qwen3-8B
本地 Ollama  http://127.0.0.1:11434/v1/chat/completions                          qwen2.5:14b
```

高级项（超时、重试、最小间隔、兜底策略）见 `llm_config.example.json`；环境变量 `QUANTDESK_LLM_URL` / `QUANTDESK_LLM_MODEL` / `QUANTDESK_LLM_KEY` 优先级更高。

### 策略参数

阈值、仓位、筛选区间、费率、移动止损等全部在 **设置页** 可视化调整，写入 SQLite `settings` 表，作为**唯一真值**被后端与前端共同引用。

---

## 数据口径

- **K 线**：新浪 qfq 日 K（收盘后更新滞后，东财/腾讯补当日）；ETF 走 `fund_etf_hist_sina` 并**自动归一化份额折算跳变**
- **当日 bar**：15:05 后用快照补，标记 `is_synthetic=1`；`sync_code` 覆盖最近 10 个交易日，**次日真实 bar 自动覆盖合成 bar**
- **结论来源**：`watchlist` / `screen` / `sim`；同一 `(code, date, session, source)` 只保留一条（跑批幂等）
- **台账**：只统计 `horizon='T1' AND lookahead=0`；入场价 = 次日开盘；收益扣 `ledger_fee_pct`（默认 0.12%）
- **参数冻结**：累计 40 笔且 ≥10 个交易日前不建议调参（体检页会提示）

---

## HTTP API

```
GET  /healthz                      健康检查（DB / LLM 通道 / 最新 bar / 任务状态）
GET  /api/overview                 结论看板总览（含 data_quality / risk_notice）
GET  /api/kline/{code}             K 线 200 根 + features（历史不足 60 根时 features=null）
POST /api/run    {session,screen}  跑批（幂等，可重复触发）
POST /api/run/reset                复位卡住的跑批状态
GET  /api/auction[?refresh=1]      竞价策略（含 window_ok / window_msg）
GET  /api/reassess[?refresh=1]     开盘再评估（含 window_ok / window_msg）
GET  /api/rescreen[?refresh=1]     盘中重筛（含 bar_date）
GET  /api/ledger                   台账 + T+1/T+5 统计
GET  /api/healthcheck[?refresh=1]  策略体检
GET  /api/dataquality              数据质量体检 {items, score}
GET  /api/analysis                 有效性分析（RankIC / 分层 / 期望值 / 净值回撤）
GET  /api/eypai                    鳄鱼罗盘 + 情绪 + 基差
GET  /api/gelh[?refresh=1]         暗盘魔方
GET|POST /api/watchlist            自选池（POST 代码须 6 位数字）
GET|POST /api/settings             设置（POST 白名单校验，非法值 400）
GET  /api/llm                      LLM 通道状态（脱敏）
GET  /api/llm/config               当前 LLM 配置（地址 / 模型 / 是否有 Key / 模式）
POST /api/llm/config               保存并热生效 {url, api_key, model}（全空 = 公式模式）
GET  /api/sim                      模拟盘
POST /api/sim/buy   {code, price?, shares}
POST /api/sim/sell  {code}
```

---

## 运维

```bash
qt check                # 数据体检（只读）
qt fix-etf              # 重拉 ETF 全历史并做拆分归一化
qt rebuild-ledger       # 清空干净台账并按 T+1/T+5 重算
qt backup               # 备份数据库
qt vacuum               # 收缩数据库
qt prune-kline 5        # 只保留最近 N 年 K 线（可把 154MB 降到约 20MB）
qt test                 # 运行测试套件
```

- **日志**：`data/quantdesk.log`（2MB × 5 轮转）；跑批记录在 `task_runs` 表
- **就绪探测**：`http://127.0.0.1:4917/healthz`
- **冷启动**：akshare 导入 + 启动迁移，30 秒内连不上属正常
- **沙箱自愈**：云平台沙箱休眠重建后进程会丢失，`~/.zshenv` 里的自愈钩子会在任意 shell 会话启动时检查端口并拉起服务——v3（线上链接，3001/3002）立即拉起，v4（3000/4917）延后 60 秒错峰，避免多进程冷启动抢数据库锁。冷启动头几十秒数据接口可能超时，预热后恢复。排查时用 `QD_SKIP_AUTOSTART=1` 可跳过自愈。

---

## 常见问题

**Q：跑批要多久？**
全市场约 640 只候选打分 + 逐只深度分析，一轮 10–15 分钟。看板日志面板会实时刷新，不必手动刷新页面。

**Q：没有 GPU / 没有 API Key 能用吗？**
能，且是默认模式。公式引擎产出完整结论（评分、价位、四色、赔率），只是没有自然语言解读。

**Q：数据会上传到服务器吗？**
不会。持仓、自选、台账全部保存在本地 `data/quant.db`，除行情接口外无其他外部请求。

**Q：能不能公网访问？**
技术上可以（`QUANTDESK_HOST=0.0.0.0`），但系统**没有鉴权**，公网暴露等于公开持仓。建议仅绑本机，或置于反向代理鉴权之后。

**Q：为什么改了代码没生效？**
`.py` 改动需重启服务（Python 启动时已加载模块）；`.js` / `.css` 只需刷新页面。

---

## 免责声明

本项目为**研究与工程实践**用途，不构成任何投资建议。A 股市场存在显著风险，历史统计不代表未来收益。

行情数据来自新浪、腾讯、同花顺、格隆汇等公开接口，其可用性与使用条款由数据提供方决定，使用者应自行确认合规性。作者不对因使用本软件产生的任何直接或间接损失承担责任。

---

## License

[MIT](LICENSE)
