# QuantDesk 量化台 v2

轻量 A 股量化系统（无授权门控、无臃肿前端）。本地大脑 = basalt（RTX 5080 · qwen4-35b-a3b · `http://127.0.0.1:8080/v1/chat/completions`），零 API 成本。

> **v2 改造要点**（完整说明见 [`docs/archive/V2改造说明.md`](docs/archive/V2改造说明.md)，问题清单见 [`docs/archive/评估报告_v1.md`](docs/archive/评估报告_v1.md)）
> ① 价位线可执行：真实赔率中位 0.20 → 1.56，风险预算锁 -3%~-8%，止盈 ≥+6%
> ② 台账 T+1/T+5 分表、次日开盘入场、扣 0.12% 费用、剔除前视样本
> ③ 盘中三模块加时间窗守卫（竞价 9:25–9:35、再评估 9:30–10:40）
> ④ 结论幂等 / WAL / 日志落盘 / 数据体检 / 静态文件 / `/healthz` / 入参校验 / 前端转义
> ⑤ **v2.2（12-10）**：量能维补满 25（四维满分回到 100）；榜单按 `score_raw` 排序（与定档同口径）；
> 竞价与盘中重估对「越买区上沿」统一口径；重估量能达标线接入设置；清理死代码

## 远程部署（分支 feat/llm-basalt-remote）

本机请用 `main`：`llm_config.json` 保持直连 `http://127.0.0.1:8080/v1/chat/completions`，模型 `qwen4-35b-a3b`。
云端机器请用本包所在的 `feat/llm-basalt-remote` 分支配置：**先试本地 8080，失败自动降级到远程 Funnel**，无需改代码。

- base_url: `https://desktop-uqaoqeb-2.tailfea84a.ts.net/v1`
- 模型名: `basalt`
- 密钥: `sk-basalt-ff8bc6998f9ca1dcabedd32e`（`llm_config.json` 里已配好；分发前按需脱敏）
- 详细排错见包内 `README-basalt-remote.md`，部署步骤见 `DEPLOY.md`。

```bash
curl https://desktop-uqaoqeb-2.tailfea84a.ts.net/v1/chat/completions \
  -H "Authorization: Bearer sk-basalt-ff8bc6998f9ca1dcabedd32e" \
  -H "Content-Type: application/json" \
  -d '{"model":"basalt","messages":[{"role":"user","content":"你好"}],"max_tokens":64}'
```

## 访问

**http://127.0.0.1:4917**（v2 默认只绑本机；需要局域网访问再设 `QUANTDESK_HOST=0.0.0.0`，但请自行评估风险）

- 启动：`cmd /c C:\QuantDesk\start_quantdesk.bat`（后台运行，脚本会**等 `/healthz` 就绪**再开浏览器）
- 停止：`C:\QuantDesk\start_quantdesk.bat -stop`
- 盘中口径：交易时段（9:25–11:30 / 13:00–15:00）点「跑一轮」自动记为 `intraday`，只作盘中参考、**不进台账与 IC**；盘后批请在 15:05 后跑（未完成的当日 bar 会被自动重拉覆盖）
- 维护：`C:\QuantDesk\qt.bat check`（体检）/ `fix-etf` / `rebuild-ledger` / `backup` / `vacuum` / `prune-kline 5` / `test`
- 就绪检查：`http://127.0.0.1:4917/healthz`（含 DB / basalt / 最新 K 线 / 跑批状态）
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
| LLM 深析 | `basalt_brain.py` | 去锚定提示词；输出 clip 校验；重试；记录 `model/prompt_version` |
| 筛选器 | `screener.py` | 全市场预筛 → 打分 + 因子 → top10 入 `screen_picks`（不自动进自选） |
| 竞价策略 | `auction.py` | 9:25–9:35 快照；买区上下沿 + 破位判定；大盘情绪用新鲜快照 |
| 开盘再评估 | `reassess.py` | 9:30–10:00 第一根 30 分钟 K 线；量能基准 = 信号日成交额 |
| 回测台账 | `ledger.py` | T+1/T+5 固定周期；次日开盘入场；扣费用；前视样本隔离；策略体检 |
| 鳄鱼罗盘 | `eypai.py` | 大盘评级/风格/预警 + 11 年情绪时序 + 期指基差 → 大盘因子（带缓存） |
| 暗盘魔方 | `gelhon.py` | 格隆汇专栏 → basalt 提炼；同花顺90板块 + 新浪行业成分映射 → 行业因子（带缓存） |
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

- 🟢 **满仓猛干**：机器档位上限 ≥85（三条共振全中且60日位置<70%、RSI6<80）且 `score_raw ≥ thr_full_score` 且 basalt 乐观 且 信心 ≥ thr_full_conf 且 风险 ≤ 0.55 且 **现价赔率 ≥ thr_full_rr** 且 **大盘因子 > −6**；另需过 full_gates（档位+大盘+不过热+市场温度≥50）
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
GET  /healthz                      健康检查（DB/basalt/最新bar/任务）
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
