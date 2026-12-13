/* QuantDesk apple auction v6 — 范式：KPI + 逐标的判定表 */
PAGES.auction = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let a; try { a = await api('/api/auction'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('auction')">重试</button></div>`; return; }
  const rows = a.rows || [], nOut = rows.filter(r => r.verdict === '出手').length, nLight = rows.filter(r => r.verdict === '谨慎出手').length;
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">竞价策略</h1><p class="hint" style="margin:6px 0 0">${a.as_of ? esc(a.as_of) + ' · ' : ''}${rows.length}只跟踪</p></div>`;
  html += `<div class="kpi-row">` + kpi('出手', nOut, '', '高开+放量达标') + kpi('谨慎出手', nLight, '', '条件部分满足') + kpi('观望', rows.length - nOut - nLight, '', '') + `</div>`;
  html += sec('逐标的判定', '', tbl([
    { k: 'n', label: '名称' }, { k: 'code', label: '代码' }, ...META_COLDefs, { k: 'v', label: '判定' }, { k: 'gap', label: '高开%', num: 1 }, { k: 'vr', label: '量比', num: 1 }, { k: 'amt', label: '竞价成交额', num: 1 }, { k: 'rr', label: '赔率', num: 1 }, { k: 'why', label: '依据' }
  ], rows.map(r => ({ n: esc(nameOf2(r.code)), code: esc(String(r.code)), ...metaOf(r.m), v: aucChip(r.verdict), gap: fmt(r.gap_pct, 2), vr: fmt(r.vol_ratio, 2), amt: r.amount != null ? fmt(num(r.amount) / 1e8, 2) + '亿' : '—', rr: fmt(r.rr_now, 2), why: esc((Array.isArray(r.why)?r.why:[]).slice(0, 2).join('；')) }))));
  app.innerHTML = html;
};