/* QuantDesk apple reassess v2 — 盘中重估 + 盘中重筛 */
PAGES.re = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 读取今日缓存...</div>';
  let d;
  try { d = await api('/api/reassess'); }
  catch (e) { app.innerHTML = `<div class="alert-banner">⚠️ 评估失败（${esc((e && e.message) || e)}）<button class="btn sm ghost" onclick="go('re')">重试</button></div>`; return; }
  const win = d.window_ok === false;
  let html = focusHead('盘中重估', d.at ? `数据时点 ${esc(d.at)}${d.cached ? '（今日缓存）' : ''}` : '数据时点 —（今日尚未评估）', `<button class="btn sm" onclick="refreshRe()">🕐 重新评估</button>`);
  if (win) html += `<div class="alert-banner">⛔ ${esc(d.window_msg || '当前不在再评估可交易时段')}</div>`;
  html += `<div class="metric-row">
    <div class="metric-big"><span class="v">${(d.rows || []).length}</span><span class="k">重估对象</span></div>
    <div class="metric-big"><span class="v" style="color:var(--blue)">${(d.rows || []).filter(r => r.verdict === '满仓确认' || r.verdict === '出手').length}</span><span class="k">可升级</span></div>
  </div>`;
  if (!d.rows || !d.rows.length) { html += '<div class="empty">今日尚未评估 · 点「重新评估」拉取现价（约20秒）· 对象：自选+筛选的全部标的</div>'; app.innerHTML = html; return; }
  html += `<div class="sec-title">重估结果 <small>对象：自选+筛选的全部标的</small></div>`;
  for (const r of (d.rows || [])) {
    const cpx = Number(r.cur_px), ppx = Number(r.prev_close);
    let cchg = '';
    if (r.pct_chg != null && isFinite(Number(r.pct_chg))) { const p = Number(r.pct_chg); cchg = `<span class="${p >= 0 ? 'up' : 'dn'}">${p >= 0 ? '+' : ''}${p.toFixed(2)}%</span>`; }
    else if (isFinite(cpx) && cpx && isFinite(ppx) && ppx) { const p = (cpx / ppx - 1) * 100; cchg = `<span class="${p >= 0 ? 'up' : 'dn'}">${p >= 0 ? '+' : ''}${p.toFixed(2)}%</span>`; }
    html += `<div class="sum-card" style="cursor:default">
      <span class="nm">${esc(r.name)}</span><span class="cd">${esc(r.code)}</span>
      <span class="grow"></span>
      <span class="kv">现价 ${fmt(r.cur_px)} ${cchg}</span>
      ${posChip({ px: r.cur_px, buy_lo: r.buy_lo, buy_hi: r.buy_hi, sl: r.sl })}${isFinite(Number(r.sl)) && Number(r.cur_px) ? `<span class="chip ${Number(r.cur_px) <= Number(r.sl) ? 'lv-stop' : 'neutral'}">距止损 ${fmt((Number(r.cur_px) - Number(r.sl)) / Number(r.cur_px) * 100, 2)}%</span>` : ''}
      ${lvChip(r.level)}${aucChip(r.verdict)}
    </div>
    <details class="disclose" style="margin:-8px 0 8px"><summary>依据</summary><div class="hint" style="padding:0 20px 8px">信号日 ${esc(r.sig_date || '')} · 买区${fmt(r.buy_lo)}~${fmt(r.buy_hi)} 止损${fmt(r.sl)}<br>${esc(r.note || '')}</div></details>`;
  }
  app.innerHTML = html;
};
PAGES.rescreen = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  app.innerHTML = `<h1 style="font-size:var(--text-heading);font-weight:600;margin:0 0 16px">盘中重筛</h1><div id="rescreen-sec"></div>`;
  loadRescreen(false);
};
async function refreshRe() { try { await api('/api/reassess?refresh=1', null, 60000); } catch (e) { } _route = null; go('re'); }

function posChip(r) {
  const px = Number(r.px), lo = Number(r.buy_lo), hi = Number(r.buy_hi), sl = Number(r.sl);
  if (!isFinite(px) || !isFinite(lo) || !isFinite(hi)) return '—';
  if (isFinite(sl) && px <= sl) return `<span class="chip lv-stop">已破位</span>`;
  if (px >= hi) return `<span class="chip warn">高于买区</span>`;
  if (px >= lo) { const p = hi > lo ? Math.round((px - lo) / (hi - lo) * 100) : 100; return `<span class="chip good">区内${p}%</span>`; }
  return `<span class="chip warn">低于买区</span>`;
}

var _rsLoading = false;
async function loadRescreen(force) {
  const sec = document.getElementById('rescreen-sec');
  if (!sec) return;
  if (_rsLoading) return; _rsLoading = true;
  sec.innerHTML = `<button class="btn sm" disabled>⏳ 重筛中，请等待…</button>`;
  let d;
  try { d = await api('/api/rescreen' + (force ? '?refresh=1' : ''), null, 300000); }
  catch (e) { sec.innerHTML = `⚠️ 重筛失败（${esc((e && e.message) || e)}）<button class="btn sm ghost" onclick="loadRescreen(true)">重试</button>`; return; }
  finally { _rsLoading = false; }
  if (!d.rows || !d.rows.length) { sec.innerHTML = `<button class="btn sm" onclick="loadRescreen(true)">🔁 盘中重筛</button><span class="hint" style="margin-left:10px">今日尚未重筛 · 10:00后点按钮</span>`; return; }
  let html = `<div class="toolbar"><span class="hint">🕐 ${esc(d.at || '')}${d.cached ? '（缓存）' : ''} · 重复基准: ${esc(d.dup_base || '—')}</span><button class="btn sm ghost" onclick="loadRescreen(true)">🔁 重新重筛</button></div>`;
  for (const r of d.rows) {
    html += `<div class="sum-card" style="cursor:default${r.dup ? ';outline:1px solid rgba(178,80,0,.35)' : ''}">
      <span class="nm">${esc(r.name)}</span><span class="cd">${esc(r.code)}</span>
      <span class="grow"></span>
      <span class="kv">${fmt(r.score, 0)} 分 · ${fmt(r.px)} <span class="${num(r.pct) >= 0 ? 'up' : 'dn'}">${num(r.pct) >= 0 ? '+' : ''}${num(r.pct)}%</span></span>
      ${lvChip(r.level)}${posChip(r)}
    </div>`;
  }
  sec.innerHTML = html;
}