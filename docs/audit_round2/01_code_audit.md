# QuantDesk v4.0 第二次审计 · 代码与集成审计（task-1）

- 审计员：code-audit　日期：2026-12-16　审计对象：`C:\AI\qd_audit\QuantDesk`（10 个关键 .py 的 MD5 与 `D:\BaiduNetdiskDownload\QuantDesk` 逐一相同，本文行号对 D 同样适用）
- 方法：逐行静态审计 + 用 D 源快照（`code_audit/Dsrc`，不在 D 上写库）做临时库/纯函数动态复现 + 研究缓存 B0（2254 条 v4 信号）量化影响
- 证据/脚本全部在 `C:\AI\qd_audit\code_audit\`；本报告只写 `reports/01_code_audit.md` 与 `code_audit/`，未改任何源码或线上库

## 0. 一句话结论

**v4.0 的纯函数单测 13/13 通过，但“升级线上旧库 → 生产镜像”这条链断了两处**：`quantdb._migrate` 的 v4 迁移 SQL 在 SQLite 3.45.1 下语法报错，只迁了前 3 个键，`thr_light_rr / pos_full_pct / pos_light_pct / screen_big_day_min` 仍停留在 v3 旧值（旧「20 日大阳」过滤继续生效）；默认 `screen_top_n` 仍是 10 而不是回测/文档的 5。再加上 regime 阈值没有贯通到 engine、LLM 调用早于 regime 注入、market_temp 失败时 fail-open，“发布说明中的 218 笔/+106.0%/-12.0% 生产镜像”**不能**由当前默认升级路径复现。

## 1. 高优先发现（≤10）

| # | 级别 | 发现 | 证据 |
|---|---|---|---|
| 1 | **阻断** | **v4 迁移 SQL 语法错误，4 个关键旧设置没迁移**：`quantdb.py:429` `value IN ('0.9',)`（尾逗号）在本机 Python(sqlite 3.45.1) 报 `near ")": syntax error`，被 `except: pass`（433-434）吞掉，后面的 `pos_full_pct→20`、`pos_light_pct→10`、`screen_big_day_min→0` 全部未执行。真实线上 v3 settings 回放结果：`thr_light_rr` 仍 0.9、`pos_full_pct` 仍 100、`pos_light_pct` 仍 50、`screen_big_day_min` 仍 5。 | `probe_migration.py` / `probe_debug_sql.py` / `probe_sqlite_version.py`；本文 §2.1 |
| 2 | **高** | **`screen_top_n` 默认 10，不是 5**：`quantdb.py:110` = `'10'`，`_migrate` 无任何迁移；文档 RELEASE:121、CHANGELOG:9/239 写“5（默认）”。线上 v3 库该键本来就是 10 → 升级后仍 10。top10 回测为 370 笔/+151.3%/-22.0%/胜80.0%/每笔+3.52%（已复算）。 | `probe_migration.py`；`repro_exp37_utf8.txt:29-32` |
| 3 | **高** | **`regime_temp_min / regime_zbr_min` 只在 `screener._regime` 读 DB，engine 全部用常量/静态 DEFAULT**：`is_overheat`(310-315)、`_regime_bad`(377-386)、`regime_ok`(389-395)、`final_level`(755-759)、`apply_temp_cap`(485-492) 写死 `REGIME_TEMP_MIN/ZBR_MIN`；`full_gates`(424-437) 读的是 `quantdb.DEFAULT_SETTINGS` 而非 DB 设置。实测 DB 设 `regime_temp_min=60`、temp=57：`screener._regime=False`，但 `allowed_bands=85~100`、`is_overheat=False`、`full_gates=True`、`final_level=满仓猛干`、`apply_temp_cap=满仓猛干`。`auction.py:261-262`、`app.py:283-284` 的文案也仍用常量。 | `probe_engine.py` §1 |
| 4 | **高** | **regime 在 LLM / 公式兜底之后才注入**（与文档“前置注入”相反）：`app.score_and_level` 156-172 行先 `basalt_brain.analyze` / `fallback_result`，185-197 行才注入 `market_temp/zbr`。`basalt_brain._fmt_features`(483-494)、`_clean`(572-584)、`formula_view`(609-633) 内调用 `resonance/allowed_bands` 时看不到 regime → prompt 的“机器档位/风险项”、`conf_band`、`conf_offband`、公式兜底的 view/conf 都按“无环境项”算；regime 不通过日 3/3 会被 LLM 告知 85~100/乐观，之后 final_level 才改判观望。 | 代码行 + `probe_engine.py` §2 的无 regime 特征输出 |
| 5 | **高** | **缺少 market_temp/zbr 时 fail-open**：`allowed_bands`（`_regime_bad` 对 None 直接跳过）→85~100；`is_overheat` 跳过；`final_level(temp=None,zbr=None)` 不否决；`apply_temp_cap` temp=None 直接返回原 level；`intraday_level_guard` 无 temp 时也放行。实测 `base(market_temp=None,zbr=None)` → band 85~100、final_level=满仓猛干、guard=('满仓猛干',[])。而 `screener._regime` 异常时返回不通过、`full_gates` 也要求两者非 None——同一环境在“筛选闸”与“单票终评”方向相反。`score_and_level` 187-197 在 compute 异常时正是 `_t0=_zbr0=None` 后继续 final_level。 | `probe_engine.py` §2；`app.py:187-197,243-248` |
| 6 | **中** | **over=1 的文档/代码/回测三方不一致，且一个分支是死代码**：文档 CHANGELOG:105 写“over 命中 1 条 → 满仓→轻仓”。实际 `final_level(overheat=True)` 只到“轻仓尝试”(engine:763-770)，随后 `app.py:270-272` `elif overheat and level=='轻仓尝试'` 再压成“观望”；`app.py:267` 的 `if overheat and level=='满仓猛干'` 永远不可达（满仓条件 765 行要求 `not overheat`）。回测 exp37 `prod_levels` 26-29 的两行顺序赋值也是 over→观望（第一行 full→light，第二行把刚变 light 的也→watch）。若真按文档“over=1 仅 满仓→轻仓”实现：236 笔/+111.3%/-10.2%，不等于 C 的 218/+106.0%/-12.0%。 | `probe_quant.py` 输出；`exp37.py:17-26` |
| 7 | **中** | **`screen_amount_min` 是死设置**：只在 `quantdb.py:109` 默认值、`:168` SETTING_SPEC、`screener.py:63` 读进 cfg 出现；全仓再无引用，`screener.screen` 的 `amount_min_yi` 形参(60)也从未使用。设置页还展示“筛选·成交额下限(亿)”(settings.js:22) 默认 5。按 12-14 全天 kline.amount，1033 池中 918 只有数据，其中 564 只(61.4%) <5 亿 → 若真按 5 亿执行，股票池会少一大半，不是可忽略的漏项。 | 全文 grep；`probe_amount_kline.py`、`probe_screen_filters.py` |
| 8 | **中** | **回测“生产镜像”只镜像了部分变量**：回测 mkt 闸是 `HS300 20 日收益 clip±10 > -6`（exp33:113-114），B0 中 220/2254=9.8% 信号被它剔除；生产 `mkt_adj` 来自 `eypai.market_factor`（eypai.py:127-194：得分率/veto/炸板率分位/成交额分位/IF 基差，典型 0,±2,±3,±4,±5,±8）——完全不同的变量，≤-6 基本只在 veto/-8 复合时出现；回测里 `view/conf/risk` 是 `prod_view/prod_risk` 合成公式（exp33:73-101），生产是 LLM 或公式兜底（`formula_view` 对 over>0 给“中性”，与回测对所有 3/3 给“乐观”不同）。另回测未应用生产的 turnover 0.5~20、price、abs(pct)<9.75 过滤（12-15 09:32 快照 1033→891，仅作方向参考，盘中换手偏低）。 | exp33/exp37/exp18 行号；`probe_quant.py`、`probe_screen_filters.py` |
| 9 | **中** | **盘中量能归一有两套曲线**：`engine._intraday_frac`(500-517) 是线性 `(hm-570)/240`，`reassess._elapsed_frac`(50-71) 是 U 型 `_CURVE`。`screener.screen`(149-162) 用后者，`score_and_level(intraday=True)`→`engine.normalize_intraday`(520-529, app:133-139) 用前者；app 注释“与 screener 同源”不成立。10:30 同一 `vol_ratio=0.30`：screener 得 1.07/score 31.4，rescreen 得 1.20/score 30.8；10:00 时 engine frac=0.125<0.15 完全不归一，而 screener frac=0.20 已归一 → 排名与重筛明细可能不一致。 | `probe_engine.py` §4 |
| 10 | **中** | **主榜入场用 `f['pct_chg']`，但限价/展示用 `_eff_pct`（实时 spot pct）**：`screener.py:171-181` 只有 `spot.data_date==today` 时才取 `live_pct`；`:212-214` 入场判定仍只认 `f['pct_chg']`（日 K 的 close/prev_close），`:225-226` 的 `abs(_eff_pct)>=9.75` 与 `:243` 的 `pct` 用 `_eff_pct`。盘中 `min_valid` 被放宽到上一交易日(121-135)，若当日 K 线未同步/滞后，可能用昨日的涨跌幅通过 `[-7,-3]` 入场，而页面展示的是今日 spot 涨幅（或反之）。 | 代码行；`screener.py:121-135,171-181,211-226,243` |

补充（低优先，详见 §2/§3）：默认 `price_min=0/price_max=99999` 而 CHANGELOG:42 写“价格 2~200”；回测数据只到 2026-12-09（信号最晚 2026-12-02）而文档写回测到 2026-12-14；CHANGELOG §4.B 表中 B 行笔数应为 236（非 218，胜率 82.2%/每笔 +4.17%），D 行应为 218（非 236）；每次新进程都会重跑 `_migrate`，手工设成 80/82 的 `thr_full_score` 会在重启被改回 25；新 v4 的 regime_*/ent_*/wp_*/tp_enabled 在设置页没有输入框也没有进 saveSettings keys。

## 2. 详细证据与影响

### 2.1 迁移失败（阻断）

`quantdb.py:425-434`（v4 迁移块）逐条执行：

```python
c.execute("UPDATE settings SET value='25' WHERE key='thr_full_score' AND value IN ('82','85','80')")
c.execute("UPDATE settings SET value='15' WHERE key='thr_light_score' AND value IN ('60','65')")
c.execute("UPDATE settings SET value='0.30' WHERE key='thr_full_rr' AND value IN ('1.4','1.5')")
c.execute("UPDATE settings SET value='0.25' WHERE key='thr_light_rr' AND value IN ('0.9',)")   # ← 3.45.1 语法错
c.execute("UPDATE settings SET value='20' WHERE key='pos_full_pct' AND value IN ('100','50')")
c.execute("UPDATE settings SET value='10' WHERE key='pos_light_pct' AND value IN ('50','100')")
c.execute("UPDATE settings SET value='0' WHERE key='screen_big_day_min' AND value='5'")
```

- `C:\TradingAgentsCN\vendors\python\python.exe` 的 `sqlite3.sqlite_version == 3.45.1`，`IN ('0.9',)` 报 `OperationalError: near ")": syntax error`（`IN ('0.9')` 正常）。异常被 433-434 `except Exception: pass` 吞掉；_migrate 末尾 `c.commit()`(460) 把前面 3 条已执行更新提交，后面 3 条完全没跑。
- 用真实线上库 `C:\AI\qd_audit\data\quant.db` 的 35 个 v3 settings 原样回放到临时 sqlite 再 `qdb.get_conn(path)`，得到：

| 键 | v3 线上 | 迁移后 | 文档期望 |
|---|---|---|---|
| thr_full_score | 82 | **25** | 25 ✅ |
| thr_light_score | 60 | **15** | 15 ✅ |
| thr_full_rr | 1.4 | **0.30** | 0.30 ✅ |
| thr_light_rr | 0.9 | **0.9（未迁移）** | 0.25 ❌ |
| pos_full_pct | 100 | **100（未迁移）** | 20 ❌ |
| pos_light_pct | 50 | **50（未迁移）** | 10 ❌ |
| screen_big_day_min | 5 | **5（未迁移）** | 0 ❌ |
| screen_top_n | 10 | **10（本来就不迁）** | 5 ❌ |
| regime_*/ent_*/wp_*/tp_enabled | 不存在 | 新键插入默认 ✅ | — |

**影响**：`screen_big_day_min=5` 让 `screener.py:217-224` 的旧「20 日内 ≥5% 大阳」过滤继续生效（`big_day_20 or abs(live_pct)>=5`），与 v4“超跌反转”入场方向冲突。用 B0 的 2254 条信号做近似回测（`price.pkl` 复算 big_day_20；保留 `big_day_20` 或 `pct_chg<=-5`，模拟 `live_pct` 分支）：

| 方案（topn=5） | 笔数 | 总收益 | 回撤 | 胜率 | 每笔 |
|---|---|---|---|---|---|
| 文档 C（无 big_day 过滤） | 218 | +106.0% | -12.0% | 81.7% | +3.99% |
| 迁移失败后（legacy big_day 过滤） | 153 | +61.4% | -22.5% | 79.7% | +3.55% |
| topn=10（默认）且无 big_day | 370 | +151.3% | -22.0% | 80.0% | +3.52% |
| topn=10 且 legacy big_day | 268 | +63.1% | -32.4% | 75.4% | +2.20% |

（B0 上 big_day_20=true 仅 1028/2254=45.6%；该近似用的是 `pct_chg<=-5` 代替盘中的 `abs(live_pct)>=5`，仅用于量级说明。）
另：`pos_full_pct/pos_light_pct` 后端未见实际下单/仓位计算引用（仅设置页展示），所以其影响主要是展示/操作提示；`thr_light_rr=0.9` 因为 OR 另一支 `rr_zone>=0.35` 在 B0 中 2254/2254 恒真（rr_zone 最小 0.72），实际几乎无影响。**真正致命的是 `screen_big_day_min`。**

**修复**：① 把 `IN ('0.9',)` 改为 `value='0.9'`（或 `IN ('0.9')`）；② 每个 UPDATE 各自 try/except 或先 `SELECT` 再逐键改，不要一个语法错饿死后面全部；③ 给 `_migrate` 加一条“用 v3 settings 快照回放 → 断言 7 个键值 + screen_top_n”的回归测试（现有 test_v4.py 只断言 DEFAULT_SETTINGS 字面量，测不到）；④ 迁移带一次性版本标记（见 2.4）。

### 2.2 默认 top_n=10 与“默认 5”

- `quantdb.DEFAULT_SETTINGS['screen_top_n']='10'`（110），`SETTING_SPEC` 1~50（169）；`screener.py:66` `top_n = min(int(float(top_n or cfg['screen_top_n'] or 10)), 50)`。v3 线上就是 10，`_migrate` 没有这个键的 UPDATE；新库 INSERT 默认也是 10。
- 已复算：C topn=5 → 218 笔/+106.0%/-12.0%/81.7%/+3.99%；topn=10 → 370 笔/+151.3%/-22.0%/80.0%/+3.52%（`repro_exp37_utf8.txt:29-32`）。文档 RELEASE:121 写“screen_top_n=5 为平衡点”，CHANGELOG:239 表头写“**5（默认）**”，与代码和升级后线上库相反。
- 影响：升级后生产每天最多深析 10 只（而不是 5），实际体验 = 参数敏感度表里的 topn=10 行（回撤约翻倍、每笔期望下降），与“生产镜像 C”不是一回事。
- 修复：DEFAULT 改 5；对线上旧默认 10 做显式迁移（若产品决定保持 10，则改文档所有“默认 5/TOP N=5”并重算定稿表）。

### 2.3 regime 阈值未贯通 + LLM 时序 + fail-open

（1）**settings 只贯通到半张网**。`screener._regime`（44-57）用 `qdb.get_number(db,'regime_temp_min',…)`，正确；engine 侧：
- `is_overheat` 310-315、`_regime_bad` 380-385 用模块常量 55/23.9；
- `regime_ok` 389-395 用常量；
- `final_level` 755-759 用常量；
- `apply_temp_cap` 485-492 经 `_temp_floor`(460-468) 读 `DEFAULT_SETTINGS` 而非 DB 设置；
- `full_gates` 424-437 读 `DEFAULT_SETTINGS` 而非 DB 设置。
动态复现（`probe_engine.py` §1）：临时库 `regime_temp_min='60'`，`temp=57,zbr=30` → `screener._regime` 返回 `(False, 57.0, 30.0, '市场温度57.0/60…')`，而 `allowed_bands(f)` 返回 lo=85 hi=100、`is_overheat` 为 `(False, [])`、`full_gates(...)=True`、`final_level(...)=满仓猛干`、`apply_temp_cap('满仓猛干',57,zbr=30)='满仓猛干'`。若把阈值放宽到 50，则会出现相反：screener 放行、final_level 仍按 55 否决为观望。
**影响**：设置页/文档承诺 regime_* 可调，但只要改过，主榜筛选、单票分析、竞价/重估就会各说各话；即使不改（默认 55/23.9），后续任何调参都会踩坑。**修复**：engine 增加显式参数或由调用方统一传入 (tmin,zmin)，或让 `allowed_bands/_regime_bad/is_overheat/regime_ok/final_level` 都接受 thresholds；`full_gates`/`apply_temp_cap` 接收 DB 值；`auction.py:261-262`、`app.py:283-284` 同步。

（2）**regime 注入发生在 LLM 之后**（`app.py:156-197`）：
- 156-161 `basalt_brain.analyze(code,name,f,kl)` → 内部 `_fmt_features` 491 行 `allowed_bands(f)`、486 行 `resonance(f)`；`_clean` 575 行 `allowed_bands`、580 行 `resonance`。此时 `f` 还没有 `market_temp/zbr`。
- 162-172 无 LLM / 异常时 `fallback_result(f)` → `formula_view(f)` 617-633 行同样无 regime。
- 185-197 才 `market_temp.compute(db)` 并写 `f['market_temp']/f['zbr']`；198-200 行才 `resonance/conf_band`。
**影响**：LLM 拿到的“机器档位：85~100”“风险/环境项：无”、`allowed_bands`、`conf_offband` 在 regime 不通过日都是错的（3/3 会被按乐观档提示）；公式兜底的 `view=乐观/conf` 也按无 regime 生成（之后 final_level 因注入的 temp 才压成观望，结果可能仍对，但 `basalt_view`、`confidence` 与 `conf_band` 已不一致）；文档 RELEASE:37/CHANGELOG:141 “regime 前置注入”不实。**修复**：在 `compute_features` 之后、`basalt_brain.analyze` 之前完成 `_mt0.compute` 注入（把 185-197 整段上移到 140 行前）；`auction` 和 `reassess` 再核对顺序（auction 里 price_verdict 之前已注入 229-235，OK）。

（3）**fail-open**（`probe_engine.py` §2）：
| 输入 | allowed_bands | is_overheat | final_level | full_gates |
|---|---|---|---|---|
| base(全部正常, temp60/zbr30) | 85~100 | False | 满仓猛干 | True |
| base(market_temp=None) | 85~100 | False | 满仓猛干* | False |
| base(zbr=None) | 85~100 | False | 满仓猛干* | False |
| base(两者 None) | 85~100 | False | 满仓猛干* | False |

\* `final_level` 在 `temp/zbr` 为 None 时按 742-743 行注释“不触发 regime 否决”。`score_and_level` 的 187-197 try 块一旦 `market_temp.compute` 抛异常就把 `_t0,_zbr0` 置 None 继续走 final_level → 单票可以给满仓；而同刻 `screener._regime` 异常是返回不通过、主榜空仓（保守）。`intraday_level_guard('满仓猛干', base(temp=None,zbr=None), None)` 也返回 `('满仓猛干',[])`。`full_gates` 也要求 mt/zb 非 None → 两个“唯一口径”不统一。**修复**：`final_level`/`allowed_bands` 在 regime 缺失时应视为不通过（与 `regime_ok` 一致）；`score_and_level` 在 compute 失败时降级为观望而非继续。

### 2.4 迁移可重复执行 & 手工值被覆盖（低/中）

- `_init_db`(310-322) 每个新进程都会在 `INSERT OR IGNORE` 默认值**之前**调 `_migrate(c)`（315）；没有一次性标记。
- 实测：迁移后通过 `set_setting` 把 `thr_full_score` 设为 82（SETTING_SPEC 合法 0~100），模拟重启（清 `_INITED` 重新 `get_conn`）→ 又变回 25（`probe_migration.py` §C）。
- 手工值 80 在首次迁移就被 80→25（§B）；若修好语法，`pos_full_pct=50` 也会被 `IN ('100','50')` 改写成 20，`pos_light_pct=100`、`thr_light_score=60/65`、`thr_full_score=80/82/85`、`thr_full_rr=1.4/1.5`、`thr_light_rr=0.9`、`screen_big_day_min=5` 同理。文档“手工改过的不动”只对“值不等于任何历史默认”的手工值成立。
- 修复：settings 加 `schema_version`/migration flag，仅首次启动迁移；或迁移时按“线上是否 v3 全量指纹”判断；至少不要把 80/85 等仍可作为用户目标值的数字长期列为迁移源。

### 2.5 over=1 / over>=2 与回测-生产差异

- 回测 C（exp37.py:17-26）实际：`lv=final_level(...)`（`final_level` **不含 over**）；先 atr>6 满仓→轻仓；再 `lv[满仓 & ov]='轻仓尝试'`，紧接着 `lv[轻仓 & ov]='观望'`（第二行包含刚变的）→ **任意 over≥1 → 观望**。
- 生产 `score_and_level`：`final_level(..., overheat=is_overheat(f)[0])` 对 over=1 已不能满仓→返回轻仓；270-272 `elif overheat and level=='轻仓尝试'`→观望 → **任意 over≥1 → 观望**。两者结果一致（所以 C 的数字能被生产复述），但 `app.py:267` 的“满仓→轻仓”分支永远走不到，CHANGELOG:105 的“over 命中 1 条 → 满仓→轻仓”是错的。
- 量化：按文档实现（仅 满仓&over→轻仓，不把 light 再压 watch）：B0 上 236 笔/+111.3%/-10.2%/82.2%/+4.17%，与 C 218/+106.0%/-12.0% 明显不同。说明文档描述的机制不是 C 的机制。
- `over>=2`：生产 `allowed_bands` 有 `over>=2 → [0,39]`（engine:356-358），回测 `exp33.final_level` 的 `band_hi` 只看 nhit（exp33:107：3/3→100），没有 over>=2 这条（exp37:50 的注释“已包含在 band_hi 里”不属实）；但回测 exp37 的 over→watch 让 over≥2 的 3/3 也同样观望，所以最终档位“碰巧”对齐，而不是靠 band。若仅 `final_level` 单独使用（或未来改成 over=1→轻仓），over≥2 的 3/3 在回测会变轻仓、生产会观望，分歧就出现。B0 上：over≥2 共 26 条（3 共振 14、2 共振 12）；over≥1 共 249/2254=11.0%（3 共振 59、2 共振 190）。
- 另外 `allowed_bands` 的 over 是“风险/环境项”共 7 项（含 temp<55、zbr<23.9），回测 `over_any`(exp37:10-15) 只有 5 项；B0 已经过 regime 过滤（仅 temp≥55&zbr≥23.9），在 regime 通过日两者等价；但只要 regime 阈值被设置成宽松（见 2.3）就会分化。

### 2.6 其他生产/回测口径不一致（中/低）

- **mkt 闸不是同一个量**：回测 `mkt20`（`exp33.py:30,113-114`，HS300 20 日涨跌幅 clip±10）> -6；B0 中 `mkt<=-6` 有 220/2254=9.8%（mkt 分位 [0,5,50,95,100]=[-13.35,-7.46,-0.65,5.66,24.04]）。生产 `fac['mkt']` = `eypai.market_factor(db)`（`factors.py:226-233` → `eypai.py:127-194`）：得分率/veto、炸板率近 260 日分位、成交额分位、IF 基差 20 日变化，值域典型 {0,±2,±3,±4,±5,±8}，仅极端（veto -8 叠其他）≤-6 → `mkt_adj > -6` 在生产近乎恒真。两者不可互相代入，“mkt 闸”结论不能用回测数字给生产背书。
- **view/conf/risk 生产是 LLM，回测是合成公式**：exp33:73-101 `prod_risk`= `formula_risk` 同式；`prod_view` 对 `nh>=3` 一律“乐观”、conf 由 risk 插值；生产 `formula_view`（basalt_brain:609-633）在 over>0 或 regime 不通过时给“中性/悲观”，其余（LLM）无法在回测复现。LLM 的 `view`/`confidence`/`risk` 会直接决定 `final_level` 的满仓/轻仓（乐观+conf≥70+risk≤0.55），回测的 81.7% 不能证明“真实 LLM 输入下同样成立”。
- **回测股票池/过滤 vs 生产**：exp3:19-25 UNIV=1033（当前 spot 60/00 非ST & float_mv≥100，当前市值前视）；`exp18.mk`/`base_filter` 没有 turnover/price/amount；生产 `screener.py:91-100` 还要求 `e.turnover∈[0.5,20]`、`s.price∈[price_min,price_max]`、`abs(s.pct)<9.75`（12-15 09:32 快照 1033→891；因是盘中快照、换手偏低，仅作方向参考，不代表全天）。
- **价格区间文档不一致**：CHANGELOG:42 写“价格 2~200”；`DEFAULT_SETTINGS['price_min']='0'`、`price_max='99999'`（139-140）→ 默认等于没有价格过滤。
- **回测区间与文档不一致**：RELEASE:15/CHANGELOG:154 写 2015-01-01~2026-12-14；实际 `repro_exp37_utf8.txt:1` 为 `2015-01-05~2026-12-09`，B0 信号日期 `2015-01-05~2026-12-02`（`probe_quant.log`）→ 12-10~12-14 这 5 个交易日没有进回测。
- **单测 13/13 的覆盖缺口**：`test_v4.py:191-215` 只比较 `DEFAULT_SETTINGS` 字符串（含 thr_light_rr=0.25/pos=20 等）且不验证迁移结果、不测 screen_top_n；`TestFinalLevel` 不测 app.score_and_level 的 overheat 二次降档，也不测 settings 改动后的 engine 行为。所以 13/13 通过不能证明生产一致。

### 2.7 `screener.py` 细节 / 其它低优先

- `screen_amount_min`：见 #7；`amount_min_yi` 参数未用（60）。
- `_eff_pct` 与 `f['pct_chg']`：见 #10。
- 盘中量能归一：见 #9；`screener.py:160` 归一 `f['vol_ratio']` 后重算 `score_raw`，但入场判定 `f['rsi6']/pos_in_60d` 等未变；`app.score_and_level` 用 engine 线性曲线重算 → 同票同一时刻的 `score_raw` 两份（screener 排名 vs rescreen 详情）。
- `app.py:124-129` `screener.screen` 返回 `[]` 时（regime 不通过）`run_pipeline:622-632` 会 `clear_picks(data_date)` + `mark_superseded(..., [])` 把当日 screen 结论全部标 superseded → 主榜空仓行为正确；但 `watchpool` 仍会把“本来满足主榜入场线”的票剔出预备池（207-209）→ regime 不通过日这些票两边都不出现（设计如此，仅提示观察面变窄）。
- `app._live_px_overwrite`（1223-1296）用 `signals.price_verdict(..., gates_ok=False)` 重算，但只处理 tag ∈ {stop, over_buy, zone_weak}；v4 下 `zone_light`（下半区、量能未确认）会返回轻仓，但被 `continue` 跳过（1263-1265 注释称是有意“下半部不动”）。旧 `C_tests/test_audit_1210.py::test_live_px_overwrite_weak_zone_caps_light` 因此失败（旧口径），需在 v4 文档明确这是“展示层不动”而不是漏降档。
- `overview`（app.py:990）`rr_stars` 用 `rr_now`，而 `price_zones`/详情用 `rr_zone`（engine:656）→ 同一票总览与详情的星可能不一致（低）。
- `market_temp.compute`（60-161）：expanding 分位只用 `emo_daily` 截至最后一日的全历史（`qd_data.market_temp_history` 最后值 52.884 vs compute 52.9，zbr 49.02、level 偏弱、data_date 2026-12-14 均一致），无前视；`_CACHE` 只以 `MAX(date)` 为 key、不含 DB path/内容（多库同日期会串，低）；`data_date` 取 `max(emo_last, ext_json max)`，当前两者都是 12-14，若 ext 更新晚于 emo 会让“基于 X 收盘情绪”的文案日期早于/晚于实际数据（低）。
- `settings` 页没有 v4 新键：`static/apple/settings.js:20-30` fields 列表与 `:120` saveSettings keys 均无 `regime_temp_min/regime_zbr_min/ent_*/wp_*/tp_enabled`（`static/index.html:1193-1215` 同样）→ “阈值全部在设置页可改”不实，只能手调 API；`SETTING_SPEC`/`/api/settings` 本身支持这些键。
- `settings` 页面 `pos_full_pct` 标签仍写“满仓档%(单票全仓)”、`pos_light_pct`“单票半仓”（settings.js:24）；与 v4 的 20%/10% 语义不符（文案 cosmetic）。

## 3. 测试结果

### 3.1 v4 单测

- D 原目录 `test_v4.py`（`-X utf8 -B`，cwd=D）：**Ran 13 tests … OK**；C 工作副本同样 13/13。日志：`code_audit/test_v4_D.log`、`test_v4_C.log`；复跑：`python code_audit/run_tests.py`。
- 注意：13/13 只覆盖纯函数与 DEFAULT_SETTINGS 字面量；**没有**一条测试运行 `_migrate` 于 v3 旧设置、`screen_top_n`、`score_and_level` 的 regime 时序或 `screen_amount_min`。

### 3.2 把旧 C_tests 跑在 D 源快照上（选择性）

把 D 的 `*.py/json/txt` + `data/quant.db` + `static` 复制到 `code_audit/Dsrc`（不动 D），把 `C_tests/test_*.py` 放 `Dsrc/tests_old/` 后跑 pytest：**96 passed, 47 failed**（`old_tests_D.log`、`old_tests_D.xml`、`old_tests_summary.py`）。

| 文件 | pass/fail | 失败性质 |
|---|---|---|
| test_engine | 18/12 | 旧口径：8% 风险上限、rr_now≥1.0、buy_hi≤close*1.006、旧共振词、旧评分、旧 rr_stars、旧 dynamic_buy_lo、RSI6≥85 过热 |
| test_signals | 13/7 | 旧口径：v3 趋势语义（放量/追强/zone_weak 等） |
| test_auction | 4/6 | 旧口径：v3 auction_verdict 场景/旧 `_gates_ok`（需 temp/zbr/band） |
| test_market_temp | 2/6 | 旧口径：260 日滚动/0~100 计分/旧 full_gates temp 闸（v4 expanding、zbr、返回 score） |
| test_v23 | 4/7 | 旧口径：v3 评分（mom/…字段已不存在）、旧位置维 |
| test_v22 | 7/2 | 旧口径：conf_band 期望 70~84/大阳默认 5 |
| test_audit_1210 | 3/2 | 旧口径：_live_px_overwrite 旧 zone 语义、旧 auction_verdict；`_sim_cash`/设置页字段测试通过 |
| test_llm_multichannel | 9/3 | 1 条旧口径（fallback 强制中性/≤65 已按 v4 改掉，得“悲观”）；2 条环境（llm_config.json 为空/默认本地公式，`describe()['url']==''`） |
| test_concepts | 1/2 | **环境**：D 的 196KB 空库无概念数据，非 v4 口径 |
| 其他（test_analysis/eypai/live_market/risk_tags/v21） | 全 pass | — |

结论：失败绝大多数是**旧 v3 口径**（方向/阈值已改，属预期）；真正与 v4 行为直接相关且值得复核的两条是 `test_live_px_overwrite_weak_zone_caps_light`（v4 有意不改下半区，需文档化）和 `test_llm_multichannel::test_fallback_never_upgrades`（v4 有意去掉了强制中性/65 上限）。`test_concepts`/`describe`/`_endpoints` 是空库/空配置的环境差异，不算 v4 回归。

## 4. 关键数字表（复现汇总）

| 项目 | 数值 | 来源 |
|---|---|---|
| D test_v4 | 13 tests OK（0.02s） | `test_v4_D.log` |
| 旧测试 | 96 pass / 47 fail | `old_tests_D.log` |
| 线上 v3 settings | thr_full_score 82 / thr_light_score 60 / thr_full_rr 1.4 / thr_light_rr 0.9 / pos 100,50 / screen_big_day_min 5 / screen_top_n 10 | `online_settings_probe.py` |
| 迁移回放后 | 25 / 15 / 0.30 / **0.9** / **100,50** / **5** / **10** | `probe_migration.py` |
| topn=5 vs 10 | 218/+106.0%/-12.0%/81.7%/+3.99% vs 370/+151.3%/-22.0%/80.0%/+3.52% | `repro_exp37_utf8.txt` |
| legacy big_day 过滤（topn5） | 153 笔/+61.4%/-22.5%/79.7%/+3.55% | `probe_bigday.log` |
| 文档版 over=1→满仓→轻仓 | 236 笔/+111.3%/-10.2%/82.2%/+4.17% | `probe_quant.log` |
| B0 信号/over | 2254 条；over≥1 249(11.0%)：3共振59/2共振190；over≥2 26；atr>6(3共振) 350/1018 | `probe_quant.log` |
| mkt<=-6（回测） | 220/2254 = 9.8% | `probe_quant.log` |
| rr_zone / rr_now | rr_zone min 0.72，<0.35=0；rr_now<0.25=4；<0.30=36 | `probe_quant.log` |
| 迁移后 temp threshold 60 vs temp57 | 筛选拒绝；engine 全过 → 满仓 | `probe_engine.log` §1 |
| 线上 market_temp | score 52.9, zbr 49.02, level 偏弱, data_date 2026-12-14；研究函数最后值 52.884 | `probe_engine.log` §5 |
| 12-14 kline 全天 amount<5亿 | 564/918（池内 1033，918 只有当日 kline） | `probe_amount_kline.py` |
| 09:32 快照 SQL 过滤后 | 1033 → 891（换手/价格/abs pct；盘中参考） | `probe_screen_filters.log` |

## 5. 可复现命令（全部用 `C:\TradingAgentsCN\vendors\python\python.exe -X utf8`）

```powershell
$py = 'C:\TradingAgentsCN\vendors\python\python.exe'
& $py -X utf8 C:\AI\qd_audit\code_audit\run_tests.py             # D/C test_v4 → 13/13
& $py -X utf8 C:\AI\qd_audit\code_audit\online_settings_probe.py  # 线上 v3 settings/日期（只读）
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_migration.py        # 迁移回放、重启、默认
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_debug_sql.py        # 逐条 SQL；显示 IN ('0.9',) 报错
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_sqlite_version.py    # sqlite 3.45.1 验证
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_engine.py           # 阈值未贯通/fail-open/归一曲线/market_temp
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_quant.py            # B0 上 over/atr/mkt/rr、C/D/文档版对照
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_bigday.py           # legacy big_day 过滤的近似影响
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_amount_kline.py     # 全天 amount<5亿 占比
& $py -X utf8 C:\AI\qd_audit\code_audit\probe_screen_filters.py   # 09:32 快照 SQL 过滤
& $py -X utf8 C:\AI\qd_audit\code_audit\run_pytest_old.py         # Dsrc/tests_old 旧测试 96 pass/47 fail
& $py -X utf8 C:\AI\qd_audit\code_audit\old_tests_summary.py      # 按文件汇总
```

## 6. 局限

- 未真正启动 app.py（D 环境缺 fastapi 等，与文档 §6 同）；score_and_level 的 LLM 时序、overheat 二次降档由代码行 + 纯函数拆分证明，未做端到端 HTTP 调用。
- `probe_bigday.py` 是用 B0 信号集近似 `screen_big_day_min=5` 的过滤（`big_day_20` 由 price.pkl 复算，`live_pct` 用 `pct_chg<=-5` 代替）；未重跑整个选股/回测链（其他 agent 如做全量重跑应以那边为准）。
- 09:32 的 spot 快照换手/成交额是盘中值，`probe_screen_filters.py` 的 1033→891 只说明生产多了过滤条件，不代表全天分布；`probe_amount_kline.py` 用 12-14 全天 kline.amount，相对更可比（918 只而非 1033，缺 115 只 12-14 无 kline）。
- 回测缓存 `cache/sig_long.pkl` 只到 2026-12-09，12-10~12-14 的真实表现无法用现有缓存验证；`B0` 由 exp33 重建，日期 2015-01-05~2026-12-02，与 repro 的 T 行到 12-09 不矛盾。
- 线上 `C:\AI\qd_audit\data\quant.db` 全程 `mode=ro` 只读；迁移回放只在 `code_audit/tmp/*.db` 的 settings 快照上做，没有改动 D 或线上库；`Dsrc` 是 D 源码+static+196KB 空库的副本。

*（报告结束）*