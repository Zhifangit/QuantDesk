# HANDOFF：UI 打磨轮（12-12）

## 本轮已完成
1. **日夜主题切换**：侧栏底部「☀️/🌙」按钮，`html[data-theme]` + localStorage `qd_theme`；日间=Apple 原令牌白底黑字，夜间=shadcn Neutral dark。实测主题跨 SPA 路由保留。
2. **侧栏可读性**：链接 14px、语义色 var(--muted)、hover/active 统一 pill；日间 --muted 加深至 #55555a（WCAG AA）。
3. **自绘下拉替代原生 select**（净值范围选择器）：`mkSel()/ddToggle()/ddPick()`，弹出卡片跟令牌走；ddPick 派发 `dd-change` CustomEvent，页面按 id 监听。
4. **ⓘ 悬停解释组件** `itip(term, tip)`：已覆盖 净值走势/市场温度/鳄鱼得分率/买区/60日位置。kpi/sec/tbl 的 title/label 改为不 esc（接受 HTML），值仍 esc。
5. **设计令牌修复**：--blue 从 #e5e5e5 恢复真强调蓝（暗 rgba(10,132,255)/亮 #0071e3）；--good/--bad 挂 --up/--dn；表格 hover/表头改 var(--line-soft)；日间 chip good/warn/lv-light 深色前景；全站 :focus-visible 焦点环。
6. **信息密度砍 6**：净值图→台账页、仪表盘删四色KPI+IC统计、重筛折叠、空态一行、趋势池折叠。
7. **信息密度加 10**：持仓逐只明细（dash）、看板信心/风险/结论日列、预备池止损/止盈列、美股板块→A股行业映射+领涨股（前端静态 US2CN 表）、竞价成交额列（后端 auction.py 加 amount 字段）、重估主卡距止损%+买区位置 chip、台账四色/时间窗切片、DQ 重跑按钮、模拟盘买入表单、设置备份导出。

## 诚实缺口
- 重估主卡"分数列"：/api/reassess 行无 score 字段，未编造；分数在折叠的重筛节里。

## 复验口径
- 双主题 × 10 页冒烟 20/20 通过；语法 bun build 全 OK；py_compile auction.py OK；服务已重启（healthz 200）。

## 新会话接续要点
- 服务：http://127.0.0.1:4917，启动 `C:\QuantDesk\start_quantdesk.bat`，重启 taskkill PID + bat，等 healthz 200。
- python：`C:\TradingAgentsCN\vendors\python\python.exe`（系统 python/python3 均不可用）。
- 子代理审查/冒烟模式、契约清单见 FACT.md；密度清单已全做完，无遗留拍板项。