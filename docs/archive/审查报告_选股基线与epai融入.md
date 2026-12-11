# QuantDesk 选股逻辑审查报告：基线统一 + epai 融入（只审查，不动手）

> 2026-12-12。范围：engine/screener/auction/reassess/factors/signals/market_temp/eypai/gelhon。
> 结论先行：**骨架已齐、数据接入已完备，主要问题不在"缺方法"而在"口径分裂"**——同一判定多处各写一份、门槛三处数字打架、文档滞后于代码。重构优先级：先统一基线，再谈方法论升级。

---

## 一、现状盘点结论（两路子代理交叉核实）

### 1.1 选股主链路（已确认实装）
- **四维评分** engine.quant_score v3.0：趋势/动能/量能/位置各25封顶100，每维内部去重（规格§一）。
- **价位线** price_zones：N=max(ATR20, close×1.5%)；sl=clamp(1.6×ATR, 3%, 8%)；tp1 三源取大封顶+30%；rr_now/rr_zone≥2.0 才给"现价可买"。
- **四色终评** final_level：满仓需 score≥阈值+档位+conf+risk+RR+mkt 七重闸；轻仓已去 LLM 依赖（v4/B2）。
- **判定单一来源** signals.price_verdict：auction/reassess/盘中重筛三模块已共用同一矩阵（三模块重构规格已落地）。

### 1.2 epai 接入现状（修正子代理B的误判）
- **已实装消费侧**：score_result_v8→大盘因子；emo_series→market_temp 七项温度计+满仓闸门；mainline.sectors→gelhon._mainline_hit 主线行业加成（S+2/A+1/D/E−1）；risk_tags.py 已建并被 app 挂载。
- **入库未消费**（4个）：basis_conv（期指贴水预警）、event_cal（事件日历）、tech_linkage（外盘联动）、etf_share（ETF申赎资金面）。
- **可用但无价值**：position_v4/treemap/exec_flow/gzh_rating 等全部 404。

---

## 二、对照主流量化方法论的差距清单

| # | 主流方法论要点 | QuantDesk 现状 | 差距等级 |
|---|---|---|---|
| G1 | **单一事实源**：评分/阈值/价位只有一处定义 | ❌ thr_full_score 三处不一致（设置默认82 / engine签名85 / 规格文"97分位重校"）；满仓判定 full_gates(严)与 price_verdict zone_full(松，无档位下限)并存 | **P0** |
| G2 | **文档=代码真相** | ❌ README 价位线仍是 v2 旧口径（封顶−8%/下限−3%、RR阈值1.4）；四色写"满仓≥80"而代码默认85；HANDOFF 写 v2.3 实际 v3.0 | **P0** |
| G3 | **因子经过统计验证**（IC/胜率检验，权重数据驱动） | ⚠️ 四维25×4权重为人工设定，无 IC 分析落地（台账v3只记走势，IC层按版本隔离但从未做过50笔级验证） | P1 |
| G4 | **反转/质量因子**（A股实证：反转强于动量，低波/价值/股息最优） | ❌ 无 EP/ROE 质量项入模（P1待命清单里有，未做）；无反转因子 | P1 |
| G5 | **组合层面风控**（行业重叠、相关性、仓位-波动联动） | ❌ 单票结论制，无持仓间行业重叠预警；trailing stop 有，但仓位大小不与 ATR/波动挂钩 | P2 |
| G6 | **外推验证纪律**（walk-forward、样本外冻结） | ⚠️ 冻结纪律存在但靠自觉；台账分段口径（v1/v2/v3混史）需注意 | P2 |
| G7 | **环境择时闸门** | ✅ 已有 market_temp 七项+温度闸+eypai veto——这块是领先的，不是缺项 | — |

**核心判断**：提高胜率的最大杠杆不是再加新因子，而是 G1/G2——把基线口径统一成一处真相，消除"严闸+松判并存"导致的信号矛盾；其次才是 G3（验证）与 G4（质量/反转）。

---

## 三、重构方案（基线 + 同步到其他模块）

### 3.1 基线唯一化（P0，纯收敛不改公式）
1. **门槛单一来源**：thr_full/thr_light/thr_rr 只从 settings 读，engine.final_level / full_gates / signals.price_verdict 三处签名默认值全部改为 `settings.get()` 传入，删除硬编码 85/65/1.4。
2. **满仓判定单一路径**：zone_full 的 gates_ok 必须包含 full_gates 全部条件（含 band_hi 档位下限），消除"full_gates严+verdict松"并存；一处定义，三模块只调用。
3. **文档对齐**：README 价位线段、四色段、HANDOFF 版本号按 engine v3.0 实况改写。

### 3.2 方法论升级（P1，需老大批量确认后再动）
4. 质量因子 EP/ROE 入评分（位置维或独立维度）；反转因子（20日跌幅分位）候选。
5. IC 验证流程：走势日志≥10日后跑因子-收益相关性，出权重修正建议（只报告不调参）。

### 3.3 epai 融入（剩余4端点，按性价比排序）
| 优先 | 端点 | 用法 | 形态 |
|---|---|---|---|
| 1 | basis_conv | 贴水扩大→risk_tags warn | 风险标签，不打分 |
| 2 | tech_linkage | bear 联动→科创系标的警示 | 风险标签 |
| 3 | event_cal | 今日高 impact 事件→页面提示 | info 展示 |
| 4 | etf_share | 净流入趋势→大盘因子辅助参考 | 不加减分，仅展示 |
（mainline tier 加成、sentiment 反向、market_temp 闸门已实装，无需重做）

---

## 四、待老大确认的改动清单（逐项授权）

- [ ] C1：门槛单一来源收敛（settings 唯一真值，删三处硬编码默认）——纯重构，不改公式数值
- [ ] C2：满仓判定统一（zone_full 接 full_gates 全条件）——会收紧盘中/竞价出手概率
- [ ] C3：README/HANDOFF/SPEC 文档对齐 v3.0 实况
- [ ] C4：epai 剩余4端点消费侧接入（basis/tech/event/etf → risk_tags+展示）
- [ ] C5：质量/反转因子入模（P1，涉及评分口径，需解冻授权）
- [ ] C6：IC 验证流程立项（只出报告不调参）

**建议执行顺序**：C1→C3→C2→C4（基线统一是其他一切的前提）；C5/C6 等走势日志满10日。