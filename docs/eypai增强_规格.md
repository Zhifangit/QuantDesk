# eypai 增强三件事 规格（12-11）

已探明可用端点（公开 JSON，无需登录）：
- `data/sentiment.json`：散户情绪温度。字段 day, score100(−100恐慌~+100亢奋), level, bull_ratio, bear_ratio, extreme_ratio, n_items, top_bull/top_bear(dict)
- `data/mainline_daily.json`：主线日更。字段 date, market{zt_count,lianban,max_h,yest_lianban_mean,rotation,prism},
  sectors[{name,sw,pool_src,sw_mapped,tier,tier_label}], concept_hot[{rank,name,change_pct,code}], bias_reversal, history
- `data/basis_conv.json`：期指基差收敛/放大。date, main_sym, by_sym{IF/IH/IC/IM...}, sign, improve_pt
- `data/event_cal.json`：事件日历。trade_date, today[], by_date, rest_days, cats
- `data/tech_linkage_daily.json`：科技联动。latest{tli,state,state_label,advice,...}, recent[]
- `data/etf_share_summary.json`：ETF 份额申赎。days[{date,inflow_yi,n_buy,n_redeem,...}]
- 已接入：`eyupai_score_result_v8.json`（新增字段 vix_mild、_lhb_warn）、`data/market_leader_live.json`
  （顶层 sentiment/outlook/nh_basis 未用；leaders 的 zt10/nh_days/score/alive 未存）
- 404（不可用）：position_v4/top20_conc/treemap_today/exec_flow_today/gzh_rating/hk_four_factor/data_source_health

## 任务 A（子代理1）：数据层
文件：eypai.py、quantdb.py、tests/test_eypai.py（新建或改现有）
1. quantdb 新表：
   `ext_json(name TEXT, date TEXT, payload TEXT, updated TEXT DEFAULT '', PRIMARY KEY(name,date))`
2. eypai.sync_ext(db)：
   - 拉上面 6 个端点 + score_result_v8，逐个存 `ext_json`（name 分别 sentiment/mainline/basis_conv/event_cal/tech_linkage/etf_share/score）
   - 失败逐个 try/except 记日志，不阻塞；返回成功数量
   - 在现有 sync() 里顺带调用（或由 app 跑批时调用），不要重复拉 leader/sc 两个已拉的
3. 现有 sync()：leaders 追加字段 zt10、nh_days、score、alive；eypai_daily 增列 vix_mild/_lhb_warn（迁移）
4. eypai 读接口（供上层用，纯读库）：
   - `get_ext(db, name)` → dict|None（取最新 date）
   - `leaders_full(db)` → list（含 zt10/nh_days/score/alive）
5. 测试：用固定 fixture dict 测解析/入库（不联网）；`qt test` 全过。

## 任务 B（子代理2）：市场温度计 + 满仓闸门
文件：market_temp.py（新建）、engine.py、tests/test_market_temp.py（新建）
1. `market_temp.compute(db)` → dict(score=0~100, level, parts=[(名称, 贡献)], advice)
   加权（用 emo_daily 最近 260 日做分位，ext_json 的 mainline market/sentiment 补充）：
   - 涨跌家数比 red/(red+green) 20
   - 涨停-跌停差 (zt-dt) 分位 20
   - 连板高度 maxboard 分位 20
   - 炸板率 zbr 低分位（反向） 15
   - 成交额 amt 分位 15
   - 连板家数 lb 分位 10
   数据缺失项跳过并降权归一。level：≥70 过热/强、50~70 健康、30~50 偏弱、<30 冰点
   advice：冰点="禁止新开仓"、偏弱="只轻仓"、健康="正常"、强="可正常/警惕追高"
2. engine.full_gates(f, thr_full_score=82, temp=None)：temp 不为 None 且 temp<50 → 不给满仓（False）
3. engine 新增 `apply_temp_cap(level, temp)`：temp<30 且 level 是买入档 → '观望'；30<=temp<50 且 level=='满仓猛干' → '轻仓尝试'；其余不变
4. 测试覆盖：温度分档、temp 闸门、apply_temp_cap；`qt test` 全过。

## 任务 C（子代理3）：主线行业 + 风险标签
文件：factors.py、risk_tags.py（新建）、tests/test_risk_tags.py（新建）
1. factors.ind_factor 升级：保留原板块涨幅分位逻辑（±4），再叠加主线：
   - 读 ext_json('mainline') 的 sectors；若个股所属 board 命中 tier=='S' 或 tier_label 含"主线核心" → 额外 +2，tier=='A' → +1，命中但 tier 弱(如 'D'/'退潮') → -1
   - 总分仍限幅 ±4；why 里加"主线行业(S): 半导体"之类
   - 名称匹配：board 与 sector.name 互相包含即算命中（大小写/空值安全）
2. risk_tags.py：`build(db)` → list[dict(tag,level,text)]
   - 龙虎榜预警：score._lhb_warn 为 True → ('龙虎榜预警','warn','有龙虎榜/资金异动预警')
   - 散户情绪极端：sentiment.score100<=-60 → ('散户情绪恐慌','info','反向参考：恐慌至极可能是底部区')；>=60 → ('散户情绪亢奋','warn','反向参考：亢奋区注意退潮')
   - 期指基差：basis_conv.sign 显示贴水扩大（sign>0 且 improve_pt<0，或字段含义按 payload 判断）→ ('期指贴水扩大','warn',...)
   - 事件：event_cal.today 中 impact 最高的事件 → ('今日事件','info',title)
   - engineering：数据缺失返回 []；不抛异常
3. 测试：fixture ext_json 数据测 risk_tags 与 ind_factor 主线加成；`qt test` 全过。

## 公共约束
- Python：`C:\TradingAgentsCN\vendors\python\python.exe -X utf8`；测试：`cmd /c C:\QuantDesk\qt.bat test`（当前 73 例，必须全过）
- 不发网络请求（除 eypai.sync_ext 运行时）；测试一律用 fixture；不改 data/；不改前端；不改评分四维
- 每个子任务完成后报告：改动文件、新增表/函数、测试尾部、问题（≤150字，简体中文）
