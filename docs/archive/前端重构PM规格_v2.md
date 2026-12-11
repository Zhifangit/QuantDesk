# QuantDesk 前端重构 v2 — PM 需求规格

## 目标
完全重做一个独立前端页面（`static/index2.html`），苹果高级风，不沿用旧版任何视觉资产。旧版 `index.html` 保留不动作为回退。验证通过后由用户决定是否切换。

## 功能范围（8 个页签，全部保留）
1. **结论看板**：市场温度/今日主线/大盘罗盘(鳄鱼派)/市场情绪/基差/环境因子 + 我的自选(7只) + 筛选标的(top10)
2. **预备池**：蓄势池/趋势池两表
3. **暗盘魔方**：大A行业板块双列网格 + 美股实盘/盘前页签
4. **竞价策略**：竞价窗口结论表
5. **盘中重估**：实时重筛表
6. **回测台账**：走势日志统计 + 导出
7. **数据质量**：DQ 检查表
8. **模拟炒股**：五卡 statline + 买入表单 + 持仓表 + 已平仓表

## API 契约（子代理审计产出，实现时以此为准）
- GET /api/overview、/api/watchpool、/api/rescreen、/api/auction、/api/reassess、/api/eypai、/api/gelh、/api/analysis、/api/dataquality、/api/kline/{code}、/api/sim、/api/export
- POST /api/sim/buy、/api/sim/sell、/api/evaluate/{code}、/api/run

## 设计约束（硬性）
- 苹果高级风：分层表面三级（bg/elevated/overlay）、语义色 token 成对（fg+bg）、字重≤600、圆角一套尺度、静态表面零阴影、动效≤250ms
- 亮/暗双主题，同一套角色 token 各一份值，组件零硬编码颜色
- 红涨绿跌（A股习惯），涨跌色全页唯一语义
- WCAG AA：正文≥4.5:1、UI组件≥3:1
- 信息密度：表格行高紧凑、等宽数字右对齐、无装饰性 emoji 滥用
- 可访问性：:focus-visible ring、键盘可操作

## 交付物
- `static/index2.html`（独立完整，含全部 JS/CSS）
- 验证：acorn parse OK、控制台零报错、8页签×2主题截图无视觉问题