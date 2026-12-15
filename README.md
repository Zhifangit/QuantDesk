# QuantDesk 量化台 — 最新可部署版（2026-12-16 · v4.1 审计修订）

> 轻量 A 股量化系统：Python(FastAPI) 服务端 + SQLite + 单页网页前端。
> 本包为 **2026-12-16 第二次审计修订**（引擎 **v4.1**）。**先读 `docs/AUDIT_ROUND2_20261216.md` 与 `docs/CHANGELOG_20261216_V41_AUDIT.md`**。

> ⚠️ v4.0 的「218 笔 / +106.0% / 胜率 81.7% / 回撤 -12.0%」被复算发现含现金-槽位前视（现实口径 211 笔 / +75.1% / CAGR 4.81% / 回撤 -15.66%），且 v4.0 迁移 SQL 语法错误会让旧库继续沿用「20 日大阳」过滤；下文 v4.0 描述仅作历史说明。

## 版本

| 项 | 值 |
|---|---|
| 引擎版本 | **v4.1**（代码内 `engine.VERSION`），审计修订 |
| 修订日期 | 2026-12-16 |
| 策略 | **超跌反转共振 + 候选 B 出场**（超卖 RSI6≤35 + 低位 60日位置≤0.30 + 缩量量比≤1.2；止损 3.5N、止盈 close+6N、满 30%/轻 15%、topn=5） |
| 对应更新说明 | `docs/CHANGELOG_20261216_V41_AUDIT.md`、`docs/AUDIT_ROUND2_20261216.md`；v4.0 历史见 `docs/CHANGELOG_20261215_V4.md` |
| 回测（real 现金顺序，fixed，全样本内） | 候选 B：122 笔 / 总 **+225.0%** / CAGR **10.39%** / 回撤 **-10.1%** / 胜率 **56.6%** / 盈亏比 **1.94** / PF **2.49**。**这是全样本内研究候选，严格 walk-forward 仅 4.64%，不是稳健的 10% 证明** |

## 核心能力

- **盘后跑批**：全市场同步、**反转四维评分（超跌/超卖/缩量/低位）**、四色档位（满仓/轻仓/观望/止损）、买区/止损/止盈/赔率。
- **regime 闸（v4.0 新增）**：市场温度 ≥55 **且** 炸板率 ≥23.9 才允许开新仓；不通过当日主榜空仓。
- **盘中决策**：竞价（9:25–9:30）、盘中重估、盘中重筛，均带刷新按钮与按日期缓存。
- **反转预备池**：逼近超卖/低位/缩量但尚未达入场线的票，与主榜互斥（原蓄势池语义已升级）。
- **价量背离诊断（只读）**：华泰 7 因子，不参与打分、不改档位。
- **模拟炒股**：持仓应对策略、实盘同步、实时价、止盈位、重估按钮。
- **PWA**：可添加到安卓/iOS 主屏幕，离线回退缓存快照。

## 本版（v4.1）相对 v4.0 的修订

- 修复 `quantdb` v4 迁移 SQL 语法/一次性迁移、`screen_top_n` 默认 5、旧库 20 日大阳过滤残留、regime 阈值贯通、LLM 前注入、缺失 fail-closed；详见 `docs/CHANGELOG_20261216_V41_AUDIT.md`。
- 出场/仓位从 5N/2N/20-10 改为 **3.5N / close+6N（无 15% 封顶）/ 30-15**，作为研究候选 B；详见主报告 §3。

## v4.0 原始改造（历史说明）

1. **策略方向整体反转**：从「多头排列 + 放量上涨 + 逼近20日高」的追涨评分，改为「**超卖 + 低位 + 缩量**」的超跌反转共振；四维语义改为 超跌趋势 / 超卖动能 / 缩量量能 / 低位位置（键名不变）。
2. **入场条件**：`rsi6≤35`、`pos60≤0.30`、当日涨跌幅 ∈[-7%,-3%]、`ATR20≥2.5%`；股票池主板非ST、流通市值≥100亿、价格2~200。移除「20日内≥5%大阳」硬过滤与 EPS 软加分。
3. **档位由共振驱动**：三条全中 → 满仓档（85~100 乐观）；二条 → 轻仓档（70~84 中性）；一条 → 40~69；无/风险≥2/regime 不通过 → 0~39 观望。
4. **风险项显式建模**：放量下跌、20日跌>30%、MA60乖离≤-35%、ATR>10%、RSI6≤5、温度<55、炸板率<23.9；命中 1 条满仓降轻仓，≥2 条直接观望。
5. **价位与仓位（v4.1 已改为候选 B）**：止损 `close-3.5N`、止盈 `close+6N`（N=max(ATR20, close×1.5%)；取消 15% 封顶）；满仓档 **30%** / 轻仓档 **15%**；topn=5（v4.0 原为 5N/2N、20%/10%、默认 topn=10）。
6. **阈值重校**：`thr_full_score 25 / thr_light_score 15 / thr_full_rr 0.30 / thr_light_rr 0.25`（旧库自动迁移，手工值不覆盖）。
7. **前端零改动**：`static/apple/*` 未修改，JSON 字段全部兼容；已知 5 处纯展示文案差异见 `docs/CHANGELOG_20261215_V4.md` §5。

> 完整明细（研究结论、规格、回测/稳健性表、迁移、回滚）见 `docs/CHANGELOG_20261215_V4.md`。

## 目录结构

```
QuantDesk/
├── app.py                 FastAPI 主服务（所有 /api 接口、静态路由、PWA manifest/SW、内置守护线程）
├── engine.py              评分与档位、止损/止盈/赔率、过热、满仓闸门、移动止损（VERSION 在此）
├── divergence.py          ★ 华泰 7 因子价量背离只读诊断
├── screener.py / signals.py / reassess.py / auction.py / eypai.py ...  业务模块
├── quantdb.py / datalayer.py / factors.py / market_temp.py / ledger.py 数据层
├── static/
│   ├── index.html
│   ├── echarts.min.js     （图表库，本地）
│   └── apple/             单页前端（index.html + 各 js/css + PWA 图标/manifest/sw）
├── docs/                  变更日志与交接文档（已脱敏）
├── tools/keepalive.sh     常驻守护脚本（Linux，备用；新版 app.py 已内置守护线程）
├── llm_config.json        空模板（默认公式模式，无密钥）
├── llm_config.example.json 配置示例
├── rs_baseline.json / rs_universe.txt  RS 固定基准
├── requirements.txt       Python 依赖
├── run.sh                 Linux/macOS 启动
└── start_quantdesk.* / stop_quantdesk.*  Windows 启动/停止脚本
```

## 快速部署

### 1. 环境

- Python 3.11（依赖见 `requirements.txt`）：`pip install -r requirements.txt`
- 首次运行会新建 `data/quant.db` 并同步全市场数据（约 5–8 分钟）。

### 2. LLM（完全可选）

**默认无需任何大模型**：`llm_config.json` 是空模板，全部结论由内置公式产出（数据同步、筛选、价位线、台账不受影响，只是没有自然语言解读）。

需要 AI 解读时，二选一：
- 网页「设置 → LLM 设置」填 API 地址 + 模型 + 密钥，保存即时生效；或
- 把 `llm_config.example.json` 改为 `llm_config.json` 并填写。

> 任何 OpenAI 兼容接口均可（DeepSeek / 本地 Ollama 等）。密钥只写本地文件，不回显。

### 3. 启动

- **Linux/macOS**：`bash run.sh`（默认 127.0.0.1:4917，`QUANTDESK_HOST` / `QUANTDESK_PORT` 可覆盖）
- **对外服务**：设 `QUANTDESK_HOST=0.0.0.0 QUANTDESK_PORT=3000`
- **常驻（Linux）**：新版 app.py 已内置守护线程，正常启动即可自愈；也可备用 `tools/keepalive.sh`。
- **Windows**：双击 `start_quantdesk.vbs` 静默启动。

### 4. 访问

浏览器打开 `http://127.0.0.1:3000/`（或你配置的端口）。若部署到带鉴权网关的环境，按网关要求携带访问参数——本包未内置任何分享码。

## 使用要点（持仓应对）

1. 在「模拟炒股」录入你的持仓（代码 / 成本 / 股数），或直接用买入下单。
2. 现价默认走实时快照（带「实」角标）；非交易时段显示收盘价。
3. 看「应对」列：止损离场 / 止盈落袋 / 保本锁定 / 盯保护位 / 减仓观察 / 持有观察。
4. 点「⟳ 重估持仓」用最新盘中判定刷新；「止盈」「止损」列告诉你到多少卖、跌到多少走。
5. 现金如需对齐实际，在设置里改 `sim_cash_override`（>0 即作为现金基准）。

## 升级须知

- 前端 js/css/html 刷新即生效；后端 `.py` 需重启服务。
- PWA 用户：Service Worker 约 30 分钟内自动更新，或强制刷新。
- 已有 `data/cache_*.json` 按日期校验、隔夜失效；需强制重算请点各页刷新按钮。
- 从旧版（v3.x）升级到 v4.0：
  - 覆盖后端 `.py`、`test_*.py`、`README.md`、`docs/CHANGELOG_20261215_V4.md`；**保留 `data/` 与 `llm_config.json`**；
  - 旧库 settings 中仍是旧默认值的阈值会自动迁移到 v4 默认（`82/85/80→25`、`60/65→15`、`1.4→0.30`、`0.9→0.25`、`pos_* 100/50→20/10`、`big_day 5→0`），**手工改过的值不动**；
  - 旧 `v3.0` 结论保留但 `engine_mismatch=1`，交易决策接口只认 `v4.0`；升级后需重跑一轮盘后批生成新结论；
  - 升级当天建议删除当天 `data/cache_*.json` 或点各页刷新；
  - 回滚：用 `work/backup_v3/` 覆盖回后端并重启。
- 新增设置项：`regime_temp_min/regime_zbr_min`、`ent_rsi6_max/ent_pos60_max/ent_pct_min/ent_pct_max/ent_atr_min`、`wp_* / tp_enabled`；`sim_cash_override`、`trailing_*` 为旧有项。

## 安全与隐私

- 本包**不含**任何个人持仓、分享码、LLM 密钥、内网/Tailscale 地址、个人财务数据；`llm_config.json` 为空模板，`data/` 未打包。
- 系统无鉴权门控，请仅绑定 127.0.0.1 或放在有鉴权的反向代理之后，不要直接暴露公网。

## 已知限制

- 背离诊断、持仓应对均为只读辅助，因子/策略有效性未经长期回测验证，不构成买卖建议。
- v4.0 回测股票池按「当前」流通市值筛选，存在时点偏差；日线触及语义未计滑点；2015–2019 样本仅 31 笔。
- 定时任务配置在部署平台侧，不随本包分发；如需同等自动化请按 `docs/CHANGELOG_20261214.md` 的时间表自行配置。
- 无 systemd/cron 环境下，保活依赖 app.py 内置线程 + 首次启动方式。

---

完整变更见 `docs/CHANGELOG_20261215_V4.md`（v4.0 策略改造）与 `docs/CHANGELOG_20261214.md`（v3.x 历史）。
