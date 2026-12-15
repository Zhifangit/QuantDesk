/* QuantDesk apple auction v7 — 范式：KPI + 逐标的判定表 */
PAGES.auction = async function (app, refresh) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  const url = '/api/auction' + (refresh ? '?refresh=1' : '');
  let a;
  try { a = await api(url, null, 90000); }
  catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('auction')">重试</button></div>`; return; }
  const rows = a.rows || [], nOut = rows.filter(r => r.verdict === '出手').length, nLight = rows.filter(r => r.verdict === '谨慎出手').length;

  let html = `<div style="margin-bottom:20px;display:flex;align-items:center;gap:12px;flex-wrap:wrap">
    <h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">竞价策略</h1>
    <button class="btn sm ghost" onclick="refreshAuction()">⟳ 刷新竞价</button>
  </div>`;
  html += `<p class="hint" style="margin:-8px 0 20px">${esc(a.window_msg || '')}${a.now ? ' · 拉取于 ' + esc(a.now) : ''}${rows.length ? ' · ' + rows.length + '只跟踪' : ''}</p>`;

  if (!rows.length) {
    html += `<div class="alert-banner">暂无竞价数据。点上方「刷新竞价」主动拉取一次；竞价时段（9:25–9:30）内的数据会自动缓存，非该时段仅展示实时价格参考。
      <button class="btn sm" style="margin-left:8px" onclick="refreshAuction()">立即拉取</button></div>`;
    app.innerHTML = html;
    return;
  }

  html += `<div class="kpi-row">` + kpi('出手', nOut, '', '高开+放量达标') + kpi('谨慎出手', nLight, '', '条件部分满足') + kpi('观望', rows.length - nOut - nLight, '', '') + `</div>`;
  html += sec('逐标的判定', '', tbl([
    { k: 'n', label: '名称' }, { k: 'code', label: '代码' }, ...META_COLDefs, { k: 'v', label: '判定' }, { k: 'gap', label: '高开%', num: 1 }, { k: 'vr', label: '量比', num: 1 }, { k: 'amt', label: '竞价成交额', num: 1 }, { k: 'rr', label: '赔率', num: 1 }, { k: 'why', label: '依据' }
  ], rows.map(r => ({ n: esc(nameOf2(r.code)), code: esc(String(r.code)), ...metaOf(r.m), v: aucChip(r.verdict), gap: fmt(r.gap_pct, 2), vr: fmt(r.vol_ratio, 2), amt: r.amount != null ? fmt(num(r.amount) / 1e8, 2) + '亿' : '—', rr: fmt(r.rr_now, 2), why: esc((Array.isArray(r.why)?r.why:[]).slice(0, 2).join('；')) }))));
  app.innerHTML = html;
};

/* 主动刷新竞价：带 refresh=1 触发后端现场拉取，不依赖竞价窗口缓存 */
async function refreshAuction() {
  const btn = document.querySelector('button[onclick="refreshAuction()"]');
  if (btn) { btn.disabled = true; btn.textContent = '⟳ 拉取中...'; }
  try { await PAGES.auction(document.getElementById('app'), true); }
  catch (e) { showErr((e && e.message) || e || '拉取失败'); }
}
