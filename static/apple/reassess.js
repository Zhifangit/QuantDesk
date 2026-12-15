/* QuantDesk apple reassess v4 — 盘中重估 + 重筛共用同一套决策卡（信息密度一致） */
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
  // 统一决策卡：把重估字段映射到决策卡通用口径
  for (const r of (d.rows || [])) {
    html += decisionCard({
      code: r.code, name: r.name, score: r.score, px: r.cur_px, pct: r.pct_chg,
      action: r.action || r.verdict, verdict: r.verdict, level: r.level,
      view: r.view, conf: r.conf, risk: r.risk,
      buy_lo: r.buy_lo, buy_hi: r.buy_hi, sl: r.sl, tp1: r.tp1, rr_now: r.rr_now,
      rationale: r.rationale || r.note, detail: r.detail, dup: 0
    });
  }
  app.innerHTML = html;
};
PAGES.rescreen = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  app.innerHTML = `<h1 style="font-size:var(--text-heading);font-weight:600;margin:0 0 16px">盘中重筛</h1><div id="rescreen-sec"></div>`;
  loadRescreen(false);
};
async function refreshRe() {
  const btn = document.querySelector('button[onclick="refreshRe()"]');
  const old = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = '⏳ 评估中...'; }
  try { await api('/api/reassess?refresh=1', null, 180000); }
  catch (e) { showErr((e && e.message) || e || '评估失败'); }
  finally { if (btn) { btn.disabled = false; btn.textContent = old; } }
  _route = null; go('re');
}

/* ===== 统一决策卡：重估与重筛共用，信息维度完全一致 ===== */
function decisionCard(r) {
  const pct = num(r.pct), chg = `<span class="${pct >= 0 ? 'up' : 'dn'}">${pct >= 0 ? '+' : ''}${fmt(pct, 2)}%</span>`;
  const conf = r.conf != null ? fmt(num(r.conf), 0) + '%' : '—';
  const rr = r.rr_now != null ? fmt(num(r.rr_now), 2) : '—';
  const score = r.score != null ? fmt(r.score, 0) : '—';
  // 第四枚标签：重筛用观点 view，重估用盘中判定 verdict（二者都是辅助决策信息）
  const aux = r.view || r.verdict || '';
  return `<div class="rs-card${r.dup ? ' dup' : ''}">
    <div class="rs-top">
      <span class="nm">${esc(r.name)}</span><span class="cd">${esc(r.code)}</span>
      <span class="rs-score">${score}<small>分</small></span>
      ${actChip(r.action)}
    </div>
    <div class="rs-mid">
      <span class="kv">现价 ${fmt(r.px)} ${chg}</span>
      ${sigChip(r)}
      ${posChip(r)}${lvChip(r.level)}
      ${aux ? `<span class="chip neutral">${esc(aux)}</span>` : ''}
    </div>
    <div class="rs-nums">
      <span>买区 <b>${fmt(r.buy_lo)}~${fmt(r.buy_hi)}</b></span>
      <span>止损 <b>${fmt(r.sl)}</b></span>
      <span>止盈 <b>${fmt(r.tp1)}</b></span>
      <span>赔率 <b>${esc(rr)}</b></span>
      <span>置信 <b>${esc(conf)}</b></span>
    </div>
    <details class="disclose"><summary>${r.detail ? '依据 · ' + esc(r.detail) : '依据 · 盘后档位 ' + esc(r.level || '—')}</summary><div class="hint" style="padding:0 12px 8px">${esc(r.rationale || '')}</div></details>
  </div>`;
}

/* 信号判定价标注：现价可买等动作是基于缓存时点价判定的；现价漂移≥1%时醒目提示过时 */
function sigChip(r) {
  const sig = r.sig_px != null ? num(r.sig_px) : null;
  const px = r.px != null ? num(r.px) : null;
  if (!sig || !px || !isFinite(sig) || !isFinite(px)) return '';
  const drift = (px - sig) / sig * 100;
  if (Math.abs(drift) < 1) return `<span class="chip neutral" title="决策信号基于该价判定">判定价 ${fmt(sig, 2)}</span>`;
  const dir = drift > 0 ? '+' : '';
  return `<span class="chip warn" title="信号基于判定价，现价已明显偏离——勿直接用旧信号下单">⚠ 判定价 ${fmt(sig, 2)}（现价${dir}${fmt(drift, 1)}% 已偏离）</span>`;
}

/* 决策动作着色：出手/谨慎→绿蓝，放弃/不追/取消→红，观察→中性 */
function actChip(a) {
  a = String(a || '—');
  let cls = 'neutral';
  if (/出手/.test(a) && !/放弃|取消|不追/.test(a)) cls = /谨慎/.test(a) ? 'lv-light' : 'lv-full';
  else if (/放弃|止损|不追|取消|破位/.test(a)) cls = 'bad';
  else if (/观察|等/.test(a)) cls = 'neutral';
  return `<span class="chip ${cls}" title="${esc(a)}">${esc(a)}</span>`;
}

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
  for (const r of d.rows) html += decisionCard(r);
  sec.innerHTML = html;
}
