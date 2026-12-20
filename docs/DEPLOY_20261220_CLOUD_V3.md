# 云平台改造版 v3 部署记录（2026-12-20）

## 1. 结论

- 已通读《QuantDesk 量化研究报告总集（2026-12-20）》：Markdown 1685 行，另含 HTML、15 张图、63 个 v3 CSV、85 个 v4 CSV、68 个 v3 脚本、63 个 v4 脚本。解压件在 `C:\QuantDesk\_reports\QuantDesk_研究报告总集_20261220\`。
- 已将最新云平台改造包 `QuantDesk-v3-带数据库版-20261220_1797738634745626808.zip` 部署到 `C:\QuantDesk`，含最新 `data/quant.db`（最新 K 线 2026-12-18）。
- 旧版 v4.1 已完整备份到 `C:\AI\qd_audit\backup_QuantDesk_v41_20261220\`（含旧 `data/quant.db`）。
- 服务已在本机启动：<http://127.0.0.1:4917>，app + watchdog 均在运行。

## 2. 报告要点（决定本次部署口径）

报告明确“若有冲突，以第三部分（尤其 §21/§25）和最终定稿为准”。

### 2.1 v3（本次部署的版本，最终定稿）

- 信号：原主榜 + **三道过滤**
  1. 个股量比 ≥ 2（`screen_vr_min=2`）；
  2. 60 日位置 ≤ 0.90（`screen_pos60_max=0.9`）；
  3. **全市场成交额**近 250 日分位 ≥ 50%（`screen_amt_pct_min=50`，取 `emo_daily.amt`；§25 纠错：不是个股成交额）。
- 买点：盘后筛出（或盘中重筛）→ 次日 9:25 竞价确认 → 开盘价买。
- 仓位：**每天只买排第 1 的那只**（同日第 2 只不买），每只 **50%** 资金（满仓/轻仓档都是 50%）。
- 卖点：**买入后第 3 个交易日收盘卖（T+3）**。
- 2020–2026 样本内：100 万 → 509.2 万，年化 27.11%，MDD -10.94%，胜率 51.1%，盈亏比 2.17，PF 2.27。
- **2015–2026 长历史验证（357 信号）**：年化 13.2%（只做第 1 只）/ 14.7%（全部信号），MDD -29%/-31%；
  2015–2019 五年单笔期望 0.00%、PF 1.00（白做），2015 单年 -28%~-30%。
  → 真实预期应按 **年化 10~15%、回撤约 30%**，不要按 2020–2026 的 27% 外推。
- 样本内 + 多重比较（801 组过滤条件里挑出）+ 未计滑点，先小仓/纸面验证。

### 2.2 v4.2.1（报告里的主力方向，但**本次 zip 是 v3**）

- 急跌收阳：当日跌幅 ≥6%、收盘>开盘、ATR20≥2.5%；共振三条 = RSI6≤35 / 60 日位置≤0.30 / 量比≥1.2；
  爆量(≥2.5)剔除；regime 闸关闭；竞价确认后开盘买，最多 5 只；仓位 20/30；建议 T+5~T+10。
- 报告强调 v4 仍属样本内、因子 IC 不达标、2020–2023 超额≈0，先小仓/纸面。
- 本次 zip 的 `engine.VERSION='v3.0'`、看板卡片为「v3 盈亏比优选」，因此按 zip 部署 v3，不混入 v4 代码。

### 2.3 关键纠错（部署时已按最终口径核对）

- §20/§21：v3 过滤版仓位不是 20/30 而是满仓档≥轻仓档（曾改 30/20），最终采用 **50/50 + 只买每日第 1 只 + T+3**（§23/§24）。
- §22：T+4 + 100/100 是“不管回撤”的全局最优（年化 43.96%、MDD -32.49%），但用户反馈无法实盘，未采用。
- §24：同日多只时 rank1 明显强于 rank2/rank3 → 只买第 1 只；T+3 均亏最小、盈亏比最高。
- §25.1：第三道过滤为全市场成交额分位（`emo_daily.amt`），此前按个股成交额实现是错的；zip 代码已是修正版。
- §25.4：12-18 全市场成交额分位仅 1.6%（<50%），过滤后主榜 0 只；`screen_picks` 停在 12-17 属正常。

## 3. 源包校验

| 项目 | 值 |
|---|---|
| 部署 zip | `QuantDesk-v3-带数据库版-20261220_1797738634745626808.zip`（169,336,669 字节） |
| zip SHA-256 | `7E5EB5B215234963B8E4C6B06D6A4A4003045AD4702C8C076850BF086DE20A70` |
| 报告 zip SHA-256 | `3FAF54D84F7AB1DE496CA6FC9BEDDF4154D031B8A7ED9333106B3A665CB48279` |
| zip 完整性 | `zipfile.testzip()=None`；204 个文件逐条 SHA-256 校验，204/204 与解压件一致 |
| 重复/乱码文件名 | 16 个 docs 乱码名经 SHA-256 比对均为正常文件名（`docs/archive/…`）的重复副本，已剔除不部署 |
| 部署后数据库 | 621,109,248 字节；integrity_check=ok；kline 最大日期 2026-12-18；1076 只；4,939,884 行 |

## 4. 实际部署内容

- 以 zip 内 `build_v3_db/QuantDesk/` 为准，整体替换 `C:\QuantDesk` 的代码、静态资源、文档、工具与 `data/quant.db`。
- 清理了旧 v4.1 专属文件（`test_v4.py`、`run_paper_batch.py`、v4 审计/发布说明 `docs/CHANGELOG_20261215_V4.md` 等、`DEPLOY_INFO.txt` 旧版）；
  这些都在备份目录可找回。
- 保留并恢复的本地文件：
  - Windows 启动器：`start_quantdesk.ps1`、`start_quantdesk.bat`、`start_quantdesk.vbs`、`stop_quantdesk.vbs`；
  - `requirements.txt`、`rs_universe.txt`（factors RS 固定清单需要，云 zip 未带）、`qt.bat`、`README-basalt-remote.md`；
  - `.gitignore`、`.gitattributes`、`LICENSE`、`exports/`、`data/concepts.json`、`git_branches.html`（共享/用户数据）。
- `llm_config.json`（gitignored）：保留本机原多通道配置（`basalt本地` 127.0.0.1:8080 `qwen4-35b-a3b`、`basalt远程`、`DeepSeek`），
  没有覆盖为 zip 内单通道配置；新 `basalt_brain.py` 支持 `providers` 数组，实测可用。zip 原配置另存于部署归档目录。

## 5. Windows 本地适配（已合入工作树）

| 位置 | 改动 | 原因 |
|---|---|---|
| `app.py` 末尾 `__main__` | 内置 3001/3002 保活线程仅 `linux` 启用；Windows 默认端口由 3002 改为 **4917**（Linux 仍 3002） | 云保活线程硬编码 `/root/.pyenv/...`、`ss -ltn`、`setsid`，Windows 无这些；本地端口与启动器/看门狗/README 统一 4917 |
| `start_quantdesk.ps1` | `Ensure-Watchdog` 的 `Start-Process` 增加 `-RedirectStandardOutput data\watchdog.out.log -RedirectStandardError data\watchdog.err.log` | 防止非交互启动时看门狗继承父管道句柄导致启动命令不返回；同时保留看门狗错误日志 |
| `DEPLOY.md` / `README.md` | 未改（保持云包原文） | 本文件与根 `DEPLOY_INFO.txt` 记录本地实际部署与适配 |

> 注：`test_smoke.py` 是云端冒烟脚本（硬编码 `sys.path` 为 `C:\QuantDesk`，并会联网同步 603893 写库）；本次未执行，避免改动数据库。

## 6. 部署前后状态

### 6.1 部署前

- `C:\QuantDesk` 为 v4.1.0 第二次审计修订版（git HEAD `dbdf30e`），服务未在运行（4917 未监听）。
- 旧 `data/quant.db`：517,951,488 字节，SHA-256 `64D71B2DDDD6E3EF69AEC8C273F5831C36B930D3F9EA93488181104537896DB8`；最新 K 线 2026-12-15，引擎 v4.1 结论。
- 已整目录备份到 `C:\AI\qd_audit\backup_QuantDesk_v41_20261220\`（129 文件，约 498 MB，备份 DB 哈希与原库一致）。

### 6.2 部署后设置（DB `settings` 与 `/api/settings` 一致）

| key | 值 | 含义 |
|---|---|---|
| `screen_vr_min` | 2 | 个股量比 ≥2 |
| `screen_pos60_max` | 0.9 | 60 日位置 ≤0.90 |
| `screen_amt_pct_min` | 50 | 全市场成交额近 250 日分位 ≥50% |
| `pos_full_pct` | 50 | 满仓档 50% |
| `pos_light_pct` | 50 | 轻仓档 50% |
| `screen_top_n` | 10 | 主榜取 10 只 |

### 6.3 运行验证（2026-12-20 14:55 之后）

- 进程：`pythonw.exe -X utf8 C:\QuantDesk\app.py` + `pythonw.exe -X utf8 C:\QuantDesk\watchdog.py`；监听 `127.0.0.1:4917`。
- `GET /healthz` → 200，`{"ok":true,"version":"v3.0","db":true,"latest_bar":"2026-12-18",...}`（约 0.25s）。
- `GET /api/overview` → 200，`latest_trade_date=2026-12-18`，`picks=10`（12-17 存量榜），`conclusions=152`。
- `GET /api/settings` → 200，上述三项过滤与 50/50 全部正确。
- `GET /api/dataquality` → 200，score=100（4 项全 ok）。
- `GET /api/ledger`、`/api/sim`、`/api/eypai`、`/api/gelh`、`/api/analysis`、`/api/healthcheck` → 均 200；
  `/api/watchpool` 首次冷缓存约 30s（akshare 进度条写 stderr），随后正常。
- `POST /api/llm/test` → 200，`{"ok":true,"model":"qwen4-35b-a3b","reply":"{\"ok\":1}","seconds":0.37}`。
- 静态资源：`/static/apple/board.js` 含「v3 盈亏比优选」「第 3 个交易日收盘卖」；`sw.js` 为 `qd-static-v9`。
- 无头 Edge 实际渲染：仪表盘正常；结论看板顶部蓝色卡片内容：
  > v3 盈亏比优选 · 按盈亏比优先 + 控回撤（2020–2026，仅参考）
  > ① 信号：原主榜 + 三道过滤——个股放量≥2倍、60日位置≤90%、全市场成交额在近一年前50%
  > ② 何时买：盘后筛出 → 次日 9:25 竞价确认 → 开盘价买
  > ③ 买多少：每天只买排第 1 的那只（同日的第 2 只不买），买 50% 资金；满仓/轻仓档都是 50%
  > ④ 何时卖：买入后第 3 个交易日收盘卖（T+3）
  > ⑤ 结果：100 万 → 约 509 万（7 年，年化 27.1%）；中途最多浮亏约 10.9%；胜率 51.1%、盈亏比 2.17
- 截图：`C:\AI\qd_audit\deploy_20261220\verify_dashboard.png`、`verify_board_page.png`。

## 7. 回滚

1. 运行 `stop_quantdesk.vbs`（或 `start_quantdesk.ps1 -Stop`）停止 app 与看门狗；
2. 将 `C:\AI\qd_audit\backup_QuantDesk_v41_20261220\` 下全部内容复制回 `C:\QuantDesk`（覆盖代码与 `data\quant.db`）；
3. 重新运行 `start_quantdesk.vbs`；或 `git checkout dbdf30e -- .` 只回滚受版本控制的代码（数据库仍需从备份恢复）。
