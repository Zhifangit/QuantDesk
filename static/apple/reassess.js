/* QuantDesk apple reassess v4 — 盘中重估 + 重筛共用同一套决策卡（信息密度一致） */
/* 盘中重估：模块一=持仓应对（已有仓位怎么办），模块二=昨日筛选股评估 */
PAGES.re = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 读取今日缓存...</div>';
  let d;
  try { d = await api('/api/reassess'); }
  catch (e) { app.innerHTML = `<div class="alert-banner">⚠️ 评估失败（${esc((e && e.message) || e)}）<button class="btn sm ghost" onclick="go('re')">重试</button></div>`; return; }
  const win = d.window_ok === false;
  const holds = d.holding_rows || [];
  let html = focusHead('盘中重估', d.at ? `结论时点 ${esc(d.at)}${d.cached ? '（缓存）' : ''}` : '尚未评估', `<button class="btn sm" onclick="refreshRe()">🕐 重新评估</button>`);
  if (win) html += `<div class="alert-banner">⛔ ${esc(d.window_msg || '当前不在再评估可交易时段')}</div>`;

  // ===== 模块一：持仓应对（最优先） =====
  const TONE = { red:'var(--color-alert-red,#d9342b)', green:'#16a34a', blue:'var(--blue,#2563eb)', gray:'var(--muted,#888)' };
  html += `<div class="sec-title" style="margin-top:4px">持仓应对 <small>已持有的怎么办 · ${holds.length}只 · 成本/现价/盈亏实时</small></div>`;
  if (!holds.length) {
    html += `<div class="empty" style="padding:14px">当前无模拟持仓 · 到「模拟炒股」买入后，这里会显示每只的应对策略</div>`;
  } else {
    html += `<div class="hold-list">`;
    for (const h of holds) {
      const pnlCls = h.pnl >= 0 ? 'up' : 'dn';
      const color = TONE[h.tone] || TONE.gray;
      html += `<div class="hold-card" style="border-left:3px solid ${color}">
        <div class="hc-top">
          <span class="nm">${esc(h.name)}</span><span class="cd">${esc(h.code)}</span>
          <span class="hc-pnl ${pnlCls}">${h.pnl>=0?'+':''}${fmt(h.pnl,2)}%</span>
        </div>
        <div class="hc-mid">
          <span>成本 <b>${fmt(h.buy_price)}</b></span><span>现价 <b>${fmt(h.px)}</b>${h.px_ts?`<small style="opacity:.6"> @${esc(h.px_ts)}</small>`:''}</span>
          <span>浮动 <b class="${pnlCls}">${h.pnl_amt>=0?'+':''}${fmt(h.pnl_amt,0)}元</b></span>
        </div>
        <div class="hc-plan" style="color:${color}">${esc(h.action)} <small style="color:var(--muted)">· ${esc(h.why)}</small></div>
        <div class="hc-keys"><span>止损 ${fmt(h.sl)}</span><span>止盈 ${fmt(h.tp1)}</span><span>${fmt(h.shares)}股</span><span>${esc(h.buy_date)}买入</span></div>
      </div>`;
    }
    html += `</div>`;
  }

  // ===== 模块二：昨日筛选股评估（去掉持仓） =====
  const heldCodes = new Set(holds.map(h => h.code));
  const cands = (d.rows || []).filter(r => !heldCodes.has(String(r.code)));
  html += `<div class="sec-title" style="margin-top:18px">筛选股评估 <small>对昨日筛选/自选股的现价复核 · ${cands.length}只（已剔除持仓）</small></div>`;
  if (!cands.length) { html += `<div class="empty" style="padding:14px">暂无待评估的筛选股</div>`; }
  for (const r of cands) {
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
  const folded = _rsFolded(r.code);
  return `<div class="rs-card${r.dup ? ' dup' : ''}">
    <div class="rs-top">
      <span class="nm">${esc(r.name)}</span><span class="cd">${esc(r.code)}</span>
      <span class="rs-score">${score}<small>分</small></span>
      ${actChip(r.action)}
      <button class="rs-fold" onclick="openDetail('${esc(jsq(String(r.code)))}')" title="K线详情+结论">📈K线</button>
      <button class="rs-fold" onclick="rsFoldToggle(this,'${esc(r.code)}')" title="${folded ? '展开详情' : '收起详情'}">${folded ? '展开' : '收起'}</button>
    </div>
    <div class="rs-detail"${folded ? ' style="display:none"' : ''}>
      <div class="rs-mid">
        <span class="kv" data-px="${esc(r.code)}"${r.px_ts ? ` title="现价时间 ${esc(r.px_ts)}（实时报价）"` : ''}>现价 ${fmt(r.px)} ${chg}${r.px_ts ? `<small style="opacity:.65;font-weight:400"> @${esc(r.px_ts)}</small>` : ''}</span>
        ${sigChip(r)}
        <span data-pos="${esc(r.code)}">${posChip(r)}</span>${lvChip(r.level)}
        ${aux ? `<span class="chip neutral">${esc(aux)}</span>` : ''}
      </div>
      <div class="rs-nums">
        <span>买区 <b>${fmt(r.buy_lo)}~${fmt(r.buy_hi)}</b></span>
        <span>止损 <b>${fmt(r.sl)}</b></span>
        <span>止盈 <b>${fmt(r.tp1)}</b></span>
        <span>赔率 <b>${esc(rr)}</b></span>
        <span>置信 <b>${esc(conf)}</b></span>
      </div>
      <details class="disclose"><summary>${r.detail ? '依据 · ' + esc(briefDetail(r.detail, r.action || r.verdict)) : '依据 · 原结论 ' + esc(r.level || '—')}</summary><div class="hint" style="padding:0 12px 8px">${esc(plainText(r.rationale || ''))}</div></details>
    </div>
  </div>`;
}
/* 决策卡折叠状态（按 code 存 localStorage，翻页保持） */
function _rsFolded(code) {
  try { return JSON.parse(localStorage.getItem('qd_rs_fold') || '{}')[code] === 1; } catch (e) { return false; }
}
function rsFoldToggle(btn, code) {
  const card = btn.closest('.rs-card');
  const det = card && card.querySelector('.rs-detail');
  if (!det) return;
  const hide = det.style.display !== 'none';
  det.style.display = hide ? 'none' : '';
  btn.textContent = hide ? '展开' : '收起';
  btn.title = hide ? '展开详情' : '收起详情';
  try {
    const m = JSON.parse(localStorage.getItem('qd_rs_fold') || '{}');
    m[code] = hide ? 1 : 0;
    localStorage.setItem('qd_rs_fold', JSON.stringify(m));
  } catch (e) { }
}

/* 信号判定价标注：现价可买等动作是基于缓存时点价判定的；现价漂移≥1%时醒目提示过时 */
function sigChip(r) {
  const sig = r.sig_px != null ? num(r.sig_px) : null;
  const px = r.px != null ? num(r.px) : null;
  if (!sig || !px || !isFinite(sig) || !isFinite(px)) return '';
  const drift = (px - sig) / sig * 100;
  if (Math.abs(drift) < 1) return '';  // 判定价与现价接近，无需显示，避免与现价混淆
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
  const shown = plainAction(a);
  return `<span class="chip ${cls}" title="${esc(a)}">${esc(shown)}</span>`;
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
  if (!d.rows || !d.rows.length) { stopPxPoll(); sec.innerHTML = `<button class="btn sm" onclick="loadRescreen(true)">🔁 盘中重筛</button><span class="hint" style="margin-left:10px">今日尚未重筛 · 10:00后点按钮</span>`; return; }
  const _rsTip = d.just_recomputed ? '<span style="color:#16a34a">刚重算✓</span>'
    : (force ? '<span style="color:#d98a00">150秒内已算过·复用</span>' : '<span class="hint">现价实时刷新</span>');
  // v4.2：按「判定优先级」排序——能出手的 > 区内观察/等回踩 > 追高不追/观望，
  // 同档内按盘中实时分(score)降序。避免"高分但追高不追"排在"低分但可观察"前面造成困惑。
  const rankOf = r => {
    const a = String(r.action || r.verdict || '');
    if (/出手/.test(a) && !/放弃|取消|不追/.test(a)) return /谨慎/.test(a) ? 1 : 0; // 出手=0 谨慎=1
    if (/观察|等回踩|等回/.test(a) && !/不追|观望|放弃/.test(a)) return 2;          // 区内观察=2
    return 3; // 不追/观望/放弃/止损等 = 3
  };
  const sortedRows = [...d.rows].sort((a, b) =>
    (rankOf(a) - rankOf(b)) || (num(b.score) - num(a.score)));
  const mf = d.market_factor || {};
  const mfHint = (mf.mode === 'intraday')
    ? ` · 🌡️盘中环境${mf.adj >= 0 ? '+' : ''}${esc(mf.adj || 0)}(实时,非昨收)`
    : '';
  let html = `<div class="toolbar"><span class="hint">结论 ${esc(d.at || '—')} · ${_rsTip} · 现价@${esc((d.rows && d.rows[0] && d.rows[0].px_ts) || '实时')}${mfHint} · 按判定优先(出手→观察→不追),同档按实时分 · 基准 ${esc(d.dup_base || '—')}</span><button class="btn sm ghost" onclick="loadRescreen(true)">🔁 重新重筛</button></div>`;
  _rsRows = {}; for (const r of sortedRows) { html += decisionCard(r); _rsRows[String(r.code)] = { buy_lo: num(r.buy_lo), buy_hi: num(r.buy_hi), sl: num(r.sl) }; }
  sec.innerHTML = html;
  startPxPoll();
}


/* ===== 重筛现价轻量轮询：只更新价格文本/位置标签，不重绘整页（不打断折叠/滚动） ===== */
var _rsRows = {}, _pxTimer = null, _pxBusy = false;
function posChipOf(px, lo, hi, sl) {
  if (!isFinite(px) || !isFinite(lo) || !isFinite(hi)) return '—';
  if (isFinite(sl) && px <= sl) return '<span class="chip lv-stop">已破位</span>';
  if (px >= hi) return '<span class="chip warn">高于买区</span>';
  if (px >= lo) { const p = hi > lo ? Math.round((px - lo) / (hi - lo) * 100) : 100; return `<span class="chip good">区内${p}%</span>`; }
  return '<span class="chip warn">低于买区</span>';
}
function stopPxPoll() { if (_pxTimer) { clearInterval(_pxTimer); _pxTimer = null; } }
async function tickPx() {
  if (_pxBusy) return;
  if (typeof _route !== 'undefined' && _route !== 'rescreen') { stopPxPoll(); return; }
  if (!document.getElementById('rescreen-sec')) { stopPxPoll(); return; }
  _pxBusy = true;
  try {
    const r = await fetch('/api/rescreen/live', { cache: 'no-store' });
    const j = await r.json();
    const prices = (j && j.prices) || {};
    for (const code in prices) {
      const q = prices[code];
      // 现价文本
      const el = document.querySelector(`[data-px="${CSS.escape(code)}"]`);
      if (el) {
        const pct = num(q.pct), cls = pct >= 0 ? 'up' : 'dn', sign = pct >= 0 ? '+' : '';
        el.innerHTML = `现价 ${fmt(q.px)} <span class="${cls}">${sign}${fmt(pct,2)}%</span>` +
          (q.ts ? `<small style="opacity:.65;font-weight:400"> @${esc(q.ts)}</small>` : '');
      }
      // 位置标签
      const meta = _rsRows[code];
      const pel = document.querySelector(`[data-pos="${CSS.escape(code)}"]`);
      if (pel && meta) pel.innerHTML = posChipOf(q.px, meta.buy_lo, meta.buy_hi, meta.sl);
    }
  } catch (e) { /* 轮询失败静默 */ }
  finally { _pxBusy = false; }
}
function startPxPoll() {
  stopPxPoll();
  if (!document.getElementById('rescreen-sec')) return;
  _pxTimer = setInterval(tickPx, 5000);
}
