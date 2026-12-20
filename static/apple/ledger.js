/* QuantDesk apple ledger v6.1 — 真实契约：rows{sig_date,ret_pct,level,name} + stats.t1 */
PAGES.ledger = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let d; try { d = await api('/api/ledger', null, 8000); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('ledger')">重试</button></div>`; return; }
  const st = (d.stats && d.stats.t1) || {}, rows = d.rows || [];
  window.__ledger = { rows, st };
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">回测台账</h1><p class="hint" style="margin:6px 0 0">只记录我们出手：必须竞价页确认出手/谨慎出手（auction_hist），入场价用竞价价；未出手/未验真不入账，不再按次日开盘自动补记 · ${num(d.stats && d.stats.total_rows)}条 <button class="btn sm ghost" onclick="exportLedger('week')">导出周报</button> <button class="btn sm ghost" onclick="exportLedger('month')">导出月报</button></p></div>`;
  html += `<div class="kpi-row">` + kpi('T+1样本', num(st.n), '', '买入档·次日收盘') + kpi('胜率', fmt(num(st.win_rate), 1) + '%', '', '买入档') + kpi('均收益', fmt(num(st.avg_ret), 2) + '%', num(st.avg_ret) >= 0 ? '正' : '负', '买入档') + `</div>`;
  html += sec('原始记录（仅展示不修改）', mkSel('lg-lv', [['', '全部四色'], ['满仓猛干', '满仓猛干'], ['轻仓尝试', '轻仓尝试'], ['观望', '观望'], ['立即止损', '立即止损']], '') + ' ' + mkSel('lg-rng', [['0', '全部'], ['7', '近7天'], ['30', '近30天']], '0'), '<div id="lg-tbl"></div>');
  html += sec('净值走势（T+1 · 按日等权）' + itip('净值走势', '每个交易日把当天所有信号等权买入、按 T+1 收益算当日组合涨幅，再按日期复利，起点 100。净值 105 表示累计 +5%。仅衡量信号事后有效性，非实盘账户、不含仓位/费用/滑点。'), mkSel('nav-range', [['30', '近30日'], ['0', '全部']], '0'), '<div id="nav-chart" style="height:280px"></div>');
  app.innerHTML = html;
  renderLgTbl(); renderNav();
};
function renderLgTbl() {
  const d = window.__ledger || { rows: [] };
  const lv = (document.getElementById('lg-lv') || {}).dataset?.v || '';
  const rng = Number((document.getElementById('lg-rng') || {}).dataset?.v ?? 0);
  let rows = d.rows || [];
  if (lv) rows = rows.filter(r => r.level === lv);
  if (rng > 0) { const cut = new Date(Date.now() - rng * 864e5).toISOString().slice(0, 10); rows = rows.filter(r => (r.sig_date || '') >= cut); }
  const el = document.getElementById('lg-tbl'); if (!el) return;
  // 性能：默认只渲染最近30条，避免几百条明细一次性进 DOM；点"展开全部"才全量渲染
  const shown = window.__lgExpand ? rows : rows.slice(-30);
  const tip = `<div class="hint" style="padding:6px 0 10px">共 ${rows.length} 条${rows.length > 30 ? `，默认显示最近 30 条` : ''} · 完整数据请导出周报/月报${rows.length > 30 ? ` <button class="btn sm ghost" onclick="lgToggleAll()">${window.__lgExpand ? '收起' : '展开全部 ' + rows.length + ' 条'}</button>` : ''}</div>`;
  const cols = [{ k: 'd', label: '信号日' }, { k: 'c', label: '代码' }, { k: 'n', label: '名称' }, { k: 'lv', label: '四色' }, { k: 'r', label: 'T+1%', num: 1 }, { k: 'hit', label: '命中' }, ...META_COLDefs];
  el.innerHTML = tip + tbl(cols, shown.map(r => ({ d: esc(r.sig_date || ''), c: esc(String(r.code)), n: esc(r.name || ''), lv: lvChip(r.level), r: fmt(num(r.ret_pct), 2), hit: [r.buy_hit ? '买' : '', r.tp1_hit ? '盈' : '', r.sl_hit ? '损' : ''].filter(Boolean).join('/') || '—', ...metaOf(r.m) })));
}
function lgToggleAll() { window.__lgExpand = !window.__lgExpand; renderLgTbl(); }
window.addEventListener('dd-change', e => { if (e.detail.id === 'lg-lv' || e.detail.id === 'lg-rng') renderLgTbl(); });
function renderNav() {
  const el = document.getElementById('nav-chart'); if (!el) return;
  fetch('/api/ledger').then(r => r.json()).then(d => {
    const src = (d.rows || []).filter(r => r && r.ret_pct != null && r.chk_date);
    if (!src.length || !window.echarts) { el.innerHTML = '<p class="hint">样本不足</p>'; return; }
    // 按核对日聚合：每天等权平均 T+1 收益 → 按日期复利（与 analysis.equity_and_drawdown 同口径）
    const byDay = {};
    src.forEach(r => { (byDay[r.chk_date] = byDay[r.chk_date] || []).push(num(r.ret_pct)); });
    let days = Object.keys(byDay).sort();
    const N = Number((document.getElementById('nav-range') || {}).dataset?.v ?? 0);
    if (N > 0) days = days.slice(-N);
    const cum = []; let eq = 100;
    days.forEach(d => { const dayRet = byDay[d].reduce((a, b) => a + b, 0) / byDay[d].length; eq *= (1 + dayRet / 100); cum.push([d, +eq.toFixed(2)]); });
    const c = window.echarts.init(el);
    c.setOption({ animation: false, grid: { left: 48, right: 16, top: 20, bottom: 40 }, xAxis: { type: 'category', data: days, axisLabel: { rotate: 30 } }, yAxis: { type: 'value', name: '净值', min: v => Math.floor(v.min - 2) }, series: [{ type: 'line', data: cum.map(x => x[1]), symbol: 'none', lineStyle: { width: 1.6, color: '#0071e3' }, markLine: { data: [{ yAxis: 100, lineStyle: { color: '#999', type: 'dashed' }, label: { formatter: '起点' } }] } }] });
  }).catch(() => { el.innerHTML = '<p class="hint">台账读取失败</p>'; });
}
window.addEventListener('dd-change', e => { if (e.detail.id === 'nav-range') renderNav(); });
function exportLedger(kind) { location.href = '/api/ledger/export?kind=' + kind; }