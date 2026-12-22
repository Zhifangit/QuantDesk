/* QuantDesk apple reassess v6 — 盘中重估：只重估“筛选榜(top15公式可买档)”和“买入信号(主榜)”两个榜；盘中重筛新增“轻仓候选榜（去量能限制）” */
PAGES.re = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 读取今日缓存...</div>';
  let d;
  try { d = await api('/api/reassess'); }
  catch (e) { app.innerHTML = `<div class="alert-banner">⚠️ 评估失败（${esc((e && e.message) || e)}）<button class="btn sm ghost" onclick="go('re')">重试</button></div>`; return; }
  const win = d.window_ok === false;
  const top = d.top_rows || [];
  const picks = d.pick_rows || [];
  let html = focusHead('盘中重估', d.at ? `结论时点 ${esc(d.at)}${d.cached ? '（缓存）' : ''} · 只重估两个榜` : '尚未评估 · 只重估两个榜', `<button class="btn sm" onclick="refreshRe()">🕐 重新评估</button>`);
  if (win) html += `<div class="alert-banner">⛔ ${esc(d.window_msg || '当前不在再评估可交易时段')}</div>`;
  const cardOf = r => decisionCard({
    code: r.code, name: r.name, score: r.score, px: r.cur_px, pct: r.pct_chg,
    action: r.action || r.verdict, verdict: r.verdict, level: r.level,
    view: r.verdict, conf: r.conf, risk: r.risk,
    buy_lo: r.buy_lo, buy_hi: r.buy_hi, sl: r.sl, tp1: r.tp1, rr_now: r.rr_now,
    rationale: r.verdict ? (r.note || r.rationale) : r.rationale,
    detail: r.detail, dup: 0, changed: r.changed
  });
  // 榜一：筛选榜（公式可买档 top15，质量过滤前）
  html += `<div class="sec-title" style="margin-top:4px">筛选榜 <small>公式可买档 top15（过滤前）· ${top.length}只 · 原公式档 → 现价重估</small></div>`;
  if (!top.length) html += `<div class="empty" style="padding:14px">当前无筛选榜（请先跑一轮盘后批生成 top15）</div>`;
  for (const r of top) html += cardOf(r);
  // 榜二：买入信号（主榜 picks；质量过滤通过且结论为买入档）
  html += `<div class="sec-title" style="margin-top:18px">买入信号（主榜） <small>screen_picks@最新交易日 · ${picks.length}只 · 原结论档 → 现价重估</small></div>`;
  if (!picks.length) html += `<div class="empty" style="padding:14px">当前无主榜买入信号（主榜 0 只 / 全部观望）</div>`;
  for (const r of picks) html += cardOf(r);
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
function decisionCard(r, scope) {
  const pxKey = scope ? (scope + ':' + r.code) : String(r.code);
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
        <span class="kv" data-px="${esc(pxKey)}"${r.px_ts ? ` title="现价时间 ${esc(r.px_ts)}（实时报价）"` : ''}>现价 ${fmt(r.px)} ${chg}${r.px_ts ? `<small style="opacity:.65;font-weight:400"> @${esc(r.px_ts)}</small>` : ''}</span>
        ${sigChip(r)}
        <span data-pos="${esc(pxKey)}">${posChip(r)}</span>${lvChip(r.level)}
        ${aux ? `<span class="chip neutral">${esc(aux)}</span>` : ''}
        ${(r.changed !== undefined && r.changed !== null) ? `<span class="chip ${r.changed ? 'warn' : 'good'}">${r.changed ? '信号变了' : '信号未变'}</span>` : ''}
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
  const fbBanner = d.fallback ? `<div class="alert-banner">💡 ${esc(d.fallback_reason || '当前候选池无“现价当下买入信号”，展示观望中分数最高的一只（仅观察，不买）')}</div>` : '';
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
  let html = fbBanner + `<div class="toolbar"><span class="hint">结论 ${esc(d.at || '—')} · ${_rsTip} · 现价@${esc((d.rows && d.rows[0] && d.rows[0].px_ts) || '实时')}${mfHint} · 只列“现价当下有买入信号”的票；无则观望中分数最高一只 · 基准 ${esc(d.dup_base || '—')}</span><button class="btn sm ghost" onclick="loadRescreen(true)">🔁 重新重筛</button></div>`;
  _rsRows = {}; _rsAltRows = {};
  for (const r of sortedRows) { html += decisionCard(r, 'main'); _rsRows[String(r.code)] = { buy_lo: num(r.buy_lo), buy_hi: num(r.buy_hi), sl: num(r.sl) }; }
  // v4：盘中重筛新增“轻仓候选榜（去量能限制）”：分母仍是公式可买档，去掉个股量比/全市场成交额分位，
  // 保留 pos60/ret60/ATR/jinji 过滤，按实时分降序取前 top_n；只给轻仓/观望判断，不进主榜。
  const lights = d.light_rows || [];
  const lightBuys = lights.filter(r => r.level === '轻仓尝试').length;
  html += `<div class="sec-title" style="margin-top:24px">轻仓候选榜（去量能限制） <small>去掉个股量比 2–6 与全市场成交额分位≥56% · 保留 pos60/ret60/ATR/jinji · 实时分数 top15（${lights.length}只，仅第1名可触发轻仓，当前 ${lightBuys}只可轻仓）· 其余仅备选观望，不进主榜/竞价/台账</small></div>`;
  if (!lights.length) html += `<div class="empty" style="padding:14px">当前无通过其余因子的轻仓候选（被 pos60 / ret60 / ATR / jinji 拦下）</div>`;
  for (const r of lights) { html += decisionCard(r, 'alt'); _rsAltRows[String(r.code)] = { buy_lo: num(r.buy_lo), buy_hi: num(r.buy_hi), sl: num(r.sl) }; }
  sec.innerHTML = html;
  startPxPoll();
}


/* ===== 重筛现价轻量轮询：只更新价格文本/位置标签，不重绘整页（不打断折叠/滚动） ===== */
var _rsRows = {}, _rsAltRows = {}, _pxTimer = null, _pxBusy = false;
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
      // 主结果卡 + 轻仓候选榜卡：两榜可能含同一只票，各自按 scope 找对应元素/买区
      for (const [scope, map] of [['main', _rsRows], ['alt', _rsAltRows]]) {
        const meta = map[code];
        if (!meta) continue;
        const key = scope + ':' + code;
        const el = document.querySelector(`[data-px="${CSS.escape(key)}"]`);
        if (el) {
          const pct = num(q.pct), cls = pct >= 0 ? 'up' : 'dn', sign = pct >= 0 ? '+' : '';
          el.innerHTML = `现价 ${fmt(q.px)} <span class="${cls}">${sign}${fmt(pct,2)}%</span>` +
            (q.ts ? `<small style="opacity:.65;font-weight:400"> @${esc(q.ts)}</small>` : '');
        }
        const pel = document.querySelector(`[data-pos="${CSS.escape(key)}"]`);
        if (pel) pel.innerHTML = posChipOf(q.px, meta.buy_lo, meta.buy_hi, meta.sl);
      }
    }
  } catch (e) { /* 轮询失败静默 */ }
  finally { _pxBusy = false; }
}
function startPxPoll() {
  stopPxPoll();
  if (!document.getElementById('rescreen-sec')) return;
  _pxTimer = setInterval(tickPx, 5000);
}
