/* QuantDesk apple ledger v6.1 — 真实契约：rows{sig_date,ret_pct,level,name} + stats.t1 */
PAGES.ledger = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let d; try { d = await api('/api/ledger', null, 8000); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('ledger')">重试</button></div>`; return; }
  const st = (d.stats && d.stats.t1) || {}, rows = d.rows || [];
  window.__ledger = { rows, st };
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">回测台账</h1><p class="hint" style="margin:6px 0 0">${num(d.stats && d.stats.total_rows)}条 <button class="btn sm ghost" onclick="exportLedger('week')">导出周报</button> <button class="btn sm ghost" onclick="exportLedger('month')">导出月报</button></p></div>`;
  html += `<div class="kpi-row">` + kpi('T+1样本', num(st.n), '', '结论日→次日收盘') + kpi('胜率', fmt(num(st.win_rate), 1) + '%', '', '') + kpi('均收益', fmt(num(st.avg_ret), 2) + '%', num(st.avg_ret) >= 0 ? '正' : '负', '') + `</div>`;
  html += sec('原始记录（仅展示不修改）', mkSel('lg-lv', [['', '全部四色'], ['满仓猛干', '满仓猛干'], ['轻仓尝试', '轻仓尝试'], ['观望', '观望'], ['立即止损', '立即止损']], '') + ' ' + mkSel('lg-rng', [['0', '全部'], ['7', '近7天'], ['30', '近30天']], '0'), '<div id="lg-tbl"></div>');
  html += sec('净值走势（T+1 累计）' + itip('净值走势', '按台账结论从信号日到 T+1 收盘的累计净值（起点 100%），衡量策略本身是否赚钱；不是基金净值，与模拟盘账户无关。'), mkSel('nav-range', [['30', '近30笔'], ['60', '近60笔'], ['0', '全部']], '0'), '<div id="nav-chart" style="height:280px"></div>');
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
  el.innerHTML = tbl([{ k: 'd', label: '信号日' }, { k: 'c', label: '代码' }, { k: 'n', label: '名称' }, { k: 'lv', label: '四色' }, { k: 'r', label: 'T+1%', num: 1 }, { k: 'hit', label: '命中' }, ...META_COLDefs], rows.map(r => ({ d: esc(r.sig_date || ''), c: esc(String(r.code)), n: esc(r.name || ''), lv: lvChip(r.level), r: fmt(num(r.ret_pct), 2), hit: [r.buy_hit ? '买' : '', r.tp1_hit ? '盈' : '', r.sl_hit ? '损' : ''].filter(Boolean).join('/') || '—', ...metaOf(r.m) })));
}
window.addEventListener('dd-change', e => { if (e.detail.id === 'lg-lv' || e.detail.id === 'lg-rng') renderLgTbl(); });
function renderNav() {
  const el = document.getElementById('nav-chart'); if (!el) return;
  fetch('/api/ledger').then(r => r.json()).then(d => {
    const rows = (d.rows || []).filter(r => r && r.ret_pct != null).map((r, i) => ({ n: i + 1, c: num(r.ret_pct) }));
    if (!rows.length || !window.echarts) { el.innerHTML = '<p class="hint">样本不足</p>'; return; }
    const N = Number((document.getElementById('nav-range') || {}).dataset?.v ?? 0);
    const data = N > 0 ? rows.slice(-N) : rows;
    const cum = []; let s = 0; data.forEach(p => { s += p.c; cum.push([p.n, +s.toFixed(2)]); });
    const c = window.echarts.init(el);
    c.setOption({ animation: false, grid: { left: 48, right: 16, top: 20, bottom: 28 }, xAxis: { type: 'value' }, yAxis: { type: 'value', axisLabel: { formatter: '{value}%' } }, series: [{ type: 'line', data: cum, symbol: 'none', lineStyle: { width: 1.6, color: '#0071e3' } }] });
  }).catch(() => { el.innerHTML = '<p class="hint">台账读取失败</p>'; });
}
window.addEventListener('dd-change', e => { if (e.detail.id === 'nav-range') renderNav(); });
function exportLedger(kind) { location.href = '/api/ledger/export?kind=' + kind; }