/* QuantDesk apple re v6 — 范式：持仓KPI + 逐标的评估表 */
PAGES.re = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let d; try { d = await api('/api/reassess'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('re')">重试</button></div>`; return; }
  const rows = d.rows || [], nUp = rows.filter(r => r.verdict === '出手' || r.verdict === '满仓').length;
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">盘中重估</h1><p class="hint" style="margin:6px 0 0">${esc(d.as_of || '')} · ${rows.length}只持仓 · window_ok=${d.window_ok ? '✓' : '✗'}</p></div>`;
  html += `<div class="kpi-row">` + kpi('可出手', nUp, '', '买区内+强势+量能达标') + kpi('观望', rows.length - nUp, '', '') + `</div>`;
  html += sec('逐标的评估', '', tbl([
    { k: 'n', label: '名称' }, { k: 'code', label: '代码' }, ...META_COLDefs, { k: 'v', label: '结论' }, { k: 'px', label: '现价', num: 1 }, { k: 'gap', label: '距买区下沿%', num: 1 }, { k: 'why', label: '依据' }
  ], rows.map(r => ({ n: esc(nameOf2(r.code)), code: esc(String(r.code)), ...metaOf(r.m), v: lvChip(r.verdict || r.level), px: fmt(r.price), gap: fmt(r.gap_pct != null ? r.gap_pct : (r.dist_to_buy_lo != null ? r.dist_to_buy_lo * 100 : null), 1), why: esc((Array.isArray(r.why)?r.why:[]).slice(0, 2).join('；')) }))));
  app.innerHTML = html;
};