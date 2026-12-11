# QuantDesk 前端 UI 重构规范（苹果风，四路设计评审合并）

## Design Tokens（亮/暗双套，全站唯一来源）
| token | light | dark |
|---|---|---|
| --bg | #F5F5F7 | #1C1C1E |
| --panel | #FFFFFF | #2C2C2E |
| --card / --card2 | #FFFFFF / #F2F2F7 | #2C2C2E / #3A3A3C |
| --line / --line2 | #D1D1D6 / #E5E5EA | #48484A / #5A5A5E |
| --txt / --sub / --dim | #1D1D1F / #6E6E73 / #8E8E93 | #F5F5F7 / #98989D / #6C6C70 |
| --acc | #0071E3 | #0A84FF |
| --up / --dn | #DC2626 / #16A34A | **#F87171 / #4ADE80**（暗底过WCAG AA） |
| --danger/--warn/--info | 半透明主题底+提亮前景：rgba(248,113,113,.12)+#f87171 / rgba(251,191,36,.12)+#fbbf24 / rgba(96,165,250,.12)+#60a5fa，双主题同值 | 同左 |

## 字体层级（上限600，禁700+/letter-spacing/渐变文字）
Display 28/600 · Title 20/600 · Headline 17/600 · Body 14/400 · Caption 12/400 · Mono 12；数字 tnum+tabular-nums，价格右对齐。

## 组件参数
卡片 radius 12 / padding 16 / 边框1px / 阴影仅浮层 0 8px 32px rgba(0,0,0,.12)；按钮高44主/36次，radius 10，纯色底，hover opacity .9；输入框高40 radius 10 focus ring accent 20%；表格行高44、padding 12×16、sticky th、斑马纹 rgba(0,0,0,.02)；弹窗 sheet radius 16 / backdrop blur 20 / max-w 960。

## 动效（仅功能性）
展开收起 200ms ease-out · hover ≤150ms opacity · 弹窗 scale .96→1 + fade 250ms。**全删**：orbDrift/噪点网格/gradFlow/beam/barPulse/lvGlow/scramble/countUp。

## 硬约束（不能动）
API 字段名与列映射、echarts 数据结构、esc()/jsq() 转义、localStorage 键、red-up/green-dn 语义、K线原色（图形元素≥3:1即可）。

## 实施两阶段
P1：CSS token 化+暗色完整覆盖+删装饰动效（纯CSS，零JS风险）；P2：JS 内联硬编码色收编为 var()/getComputedStyle（约46个渲染函数），echarts tooltip/markLine/legend/轴标主题感知。每阶段独立提交可回滚。