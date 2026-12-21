/* QuantDesk apple settings v5 — 全量平铺：阈值+自选+LLM通道明细+概念+维护 */
PAGES.settings = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 读取设置...</div>';
  let s;
  try { s = await api('/api/settings'); }
  catch (e) { app.innerHTML = `<div class="alert-banner">⚠️ 设置读取失败（${esc((e && e.message) || e)}）<button class="btn sm ghost" onclick="go('settings')">重试</button></div>`; return; }
  try { OVERVIEW = await api('/api/overview'); } catch (e) { }
  const [llm, hz, lcfg] = await Promise.allSettled([api('/api/llm', null, 10000), fetch('/healthz').then(r => r.json()).catch(() => null), api('/api/llm/config', null, 10000)]);
  const L = llm.status === 'fulfilled' ? llm.value : null;
  const H0 = hz.status === 'fulfilled' ? hz.value : null;
  // 线上网关会拦 /healthz 返回空壳（Pod alive），此时用 overview 的字段补齐
  const H = (H0 && H0.version) ? H0 : Object.assign({}, H0 || {}, {
    version: (H0 && H0.version) || (OVERVIEW && OVERVIEW.engine_version) || '',
    latest_bar: (H0 && H0.latest_bar) || (OVERVIEW && OVERVIEW.latest_trade_date) || '',
    running: !!(OVERVIEW && OVERVIEW.running),
    last_task: (H0 && H0.last_task) || (OVERVIEW && OVERVIEW.last_run) || null
  });
  const C = (lcfg.status === 'fulfilled' && lcfg.value) ? lcfg.value : {};

  const fields = [['thr_full_score', '满仓·量化分线'], ['thr_full_conf', '满仓·信心线'], ['thr_full_rr', '满仓·赔率线'],
    ['thr_light_score', '轻仓·量化分线'], ['thr_light_rr', '轻仓·赔率线'],
    ['screen_amount_min', '筛选·成交额下限(亿)'], ['screen_top_n', '主榜·topN(先取前N再质量过滤)'],
    ['screen_ytd_max', '筛选·年内涨幅上限(0=不限,2=翻倍剔除)'], ['screen_big_day_min', '筛选·20日内大阳门槛%(0=关闭)'], ['tp_score_min', '预备池·趋势池分数门槛'], ['tp_pos60_min', '预备池·趋势池60日位置下限'],
    ['pos_full_pct', '仓位·满仓猛干档 单票%(信号强档)'], ['pos_light_pct', '仓位·轻仓尝试档 单票%(信号普通档)'],
    ['screen_vr_min', '主榜·量比下限(倍,0=关)'], ['screen_vr_max', '主榜·量比上限(倍,0=关)'], ['screen_pos60_max', '主榜·60日位置上限(≤0.9,1=关)'], ['screen_amt_pct_min', '主榜·全市场成交额分位下限%(≥50,0=关)'], ['screen_ret60_max', '主榜·60日涨幅上限%(0=关)'], ['screen_atr_pct_max', '主榜·ATR20%上限%(0=关)'], ['screen_jinji_ma5_max', '主榜·情绪jinji_5日均值上限(0=关)'],
    ['price_min', '筛选·股价下限(元)'], ['price_max', '筛选·股价上限(元)'],
    ['fmv_min', '流通市值下限(亿)'], ['fmv_max', '流通市值上限(亿)'],
    ['turnover_min', '换手率下限%'], ['turnover_max', '换手率上限%'],
    ['auction_open_lo', '竞价·高开达标线%'], ['auction_open_hi', '竞价·追高上限%'], ['auction_vol_ratio', '竞价·量能达标倍率'],
    ['reassess_vr_thr', '重估·量能达标倍率(默认1.0,范围0.3~3.0)'], ['ledger_pos_amount', '台账·单仓金额(元)'],
    ['comm_rate', '费用·佣金率(万一=0.0001)'], ['comm_min', '费用·单笔最低佣金(元·不免5)'], ['holdings', '持仓代码(逗号分隔)']];

  let html = focusHead('设置', '', '');
  html += `<div class="card" style="padding:24px 28px;margin-bottom:20px"><div style="font-size:14px;font-weight:600;margin-bottom:12px">评级与筛选阈值（${fields.length} 项）</div>
    <div class="form-grid">${fields.map(([k, label]) => `<div class="fld"><label>${esc(label)}</label><input class="sm input" type="text" id="set_${k}" value="${esc(s[k] ?? '')}"></div>`).join('')}</div>
    <div style="margin-top:16px"><button class="btn sm" onclick="saveSettings()">保存</button> <span id="set-msg" class="hint" style="margin-left:12px"></span></div></div>`;

  html += `<div class="card" style="padding:24px 28px;margin-bottom:20px">
    <div style="font-size:14px;font-weight:600;margin-bottom:6px">移动止损 <span class="chip ${num(s.trailing_stop) >= 0.5 ? 'good' : ''}">${num(s.trailing_stop) >= 0.5 ? '已启用' : '已关闭'}</span></div>
    <div class="hint" style="margin-bottom:14px">持仓涨上去以后，自动把止损线往上抬，锁住已经赚到的利润，<b>只上移、不下移</b>。<br>
      只作用于「模拟炒股」持仓，用来算一个参考止损价；不会自动下单，也不会改动结论里的原始止损位。</div>
    <div class="ts-top">
      <label class="ts-switch"><input type="checkbox" id="set_trailing_stop" ${num(s.trailing_stop) >= 0.5 ? 'checked' : ''} onchange="tsSync()"><span></span></label>
      <select id="set_trailing_mode" class="sm input" style="max-width:340px" onchange="tsSync()">
        <option value="breakeven" ${(s.trailing_mode || 'breakeven') === 'breakeven' ? 'selected' : ''}>保本模式：涨幅到线 → 止损抬到成本价</option>
        <option value="atr" ${(s.trailing_mode || '') === 'atr' ? 'selected' : ''}>ATR 跟踪：最高价 − N×ATR</option>
      </select>
    </div>
    <div class="form-grid" style="margin-top:12px">
      <div class="fld" id="ts-fld-trig"><label>触发涨幅（%）</label><input class="sm input" type="number" step="0.5" min="0.5" max="50" id="set_trailing_trigger_pct" value="${esc(s.trailing_trigger_pct ?? 3)}"></div>
      <div class="fld" id="ts-fld-mult"><label>ATR 倍数</label><input class="sm input" type="number" step="0.1" min="0.5" max="5" id="set_trailing_atr_mult" value="${esc(s.trailing_atr_mult ?? 2)}"></div>
    </div>
    <div class="hint" id="ts-explain" style="margin-top:10px"></div>
    <div style="margin-top:14px"><button class="btn sm" onclick="saveSettings()">保存</button> <span class="hint" style="margin-left:12px">保存后到「模拟炒股」页查看每只持仓的有效止损</span></div>
  </div>`;

  const wl = (OVERVIEW?.watchlist) || [];
  html += `<div class="card" style="padding:24px 28px;margin-bottom:20px"><div style="font-size:14px;font-weight:600;margin-bottom:12px">自选池（${wl.length} 只）</div>
    <table class="tbl"><tr><th>代码</th><th>名称</th><th>类型</th><th></th></tr>${wl.map(c => `<tr><td>${esc(c.code)}</td><td>${esc(c.name || '')}</td><td>${esc(c.category || '')}</td><td><button class="btn sm ghost" onclick="delCode('${esc(jsq(c.code))}')">移除</button></td></tr>`).join('') || '<tr><td colspan="4" class="hint">空</td></tr>'}</table>
    <div style="margin-top:12px;display:flex;gap:8px"><input id="newcode" class="sm input" placeholder="代码或名称（如 603893 / 片仔癀）" style="flex:1"><button class="btn sm" onclick="addCode()">添加</button></div></div>`;

  html += `<div class="card" style="padding:24px 28px;margin-bottom:20px"><div style="font-size:14px;font-weight:600;margin-bottom:12px">LLM 设置</div>
    <div class="hint" style="margin-bottom:12px">填写 OpenAI 兼容接口（如 DeepSeek / 通义 / 本地 Ollama）。三项留空 = 不调用任何大模型，全部结论改用本地公式算法快速产出。</div>
    <div class="form-grid">
      <div class="fld"><label>API 地址</label><input class="sm input" type="text" id="llm_url" placeholder="https://api.deepseek.com/chat/completions" value="${esc(C.url || '')}"></div>
      <div class="fld"><label>API 密钥</label><input class="sm input" type="password" id="llm_key" placeholder="${C.has_key ? '已保存（留空则不修改）' : '留空表示无需密钥'}" value=""></div>
      <div class="fld"><label>模型名称</label><input class="sm input" type="text" id="llm_model" placeholder="deepseek-chat" value="${esc(C.model || '')}"></div>
    </div>
    <div style="margin-top:16px;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <button class="btn sm" onclick="saveLlm()">保存并生效</button>
      <button class="btn sm ghost" onclick="llmTest()">🧪 连通测试</button>
      <button class="btn sm ghost" onclick="clearLlm()">清空（改用本地算法）</button>
      <span id="llm-test-msg" class="hint"></span>
    </div>
    <div class="hint" style="margin-top:10px">当前模式：${C.mode === 'llm' ? '<span style="color:#22c55e">大模型</span>' : '<span style="color:var(--muted)">本地公式算法</span>'}${C.url ? ' · ' + esc(C.url) : ''}${C.model ? ' · ' + esc(C.model) : ''}</div>
  </div>`;

  html += `<div class="card" style="padding:24px 28px;margin-bottom:20px"><div style="font-size:14px;font-weight:600;margin-bottom:12px">通道明细</div>
    ${L ? `<table class="tbl"><tr><th>通道</th><th>地址</th><th>模型</th><th>可用</th></tr>${(L.providers || []).map(p => `<tr><td>${esc(p.name)}</td><td class="hint">${esc(p.url)}</td><td>${esc((p.models || []).join(','))}</td><td>${p.usable ? '<span class="chip good">✓</span>' : '<span class="chip warn">✗</span>'}</td></tr>`).join('') || '<tr><td colspan="4" class="hint">未配置（本地公式算法）</td></tr>'}</table>
    <div class="hint" style="margin-top:8px">启用 ${L.enabled ? '✓' : '✗'} · 已配置 ${L.configured ? '✓' : '✗'} · Key ${L.has_key ? '有' : '无'}</div>` : '<div class="empty">读取失败</div>'}</div>`;

  html += `<div class="card" style="padding:24px 28px;margin-bottom:20px"><div style="font-size:14px;font-weight:600;margin-bottom:12px">概念标签</div><div id="concept-stats" class="hint">⏳ 读取中...</div>
    <div style="margin-top:12px;display:flex;gap:8px"><button class="btn sm ghost" onclick="conceptSync(1)">同步热概念(1~4分钟)</button><button class="btn sm ghost" onclick="conceptSync(2)">全量铺底(20~40分钟)</button><span id="concept-msg" class="hint"></span></div></div>`;

  html += `<div class="card" style="padding:24px 28px"><div style="font-size:14px;font-weight:600;margin-bottom:12px">服务与维护</div>
    ${H ? `<table class="dtable"><tr><th>版本</th><td>${esc(H.version || '—')}</td><th>跑批状态</th><td>${H.running ? '运行中' : '空闲'}</td></tr><tr><th>最新bar</th><td>${esc(H.latest_bar || '—')}</td><th>上次任务</th><td>${esc((H.last_task || {}).status || '—')}</td></tr></table>` : '<div class="hint">healthz 不可达</div>'}
    <div style="margin-top:12px"><button class="btn sm danger" onclick="runReset()">复位跑批状态</button> <button class="btn sm ghost" onclick="exportBackup()">⬇ 备份导出</button><span id="reset-msg" class="hint"></span></div></div>`;

  app.innerHTML = html;
  tsSync();
  conceptStats();
};
/* 移动止损：模式联动 + 用人话举一个当前参数下的例子 */
function tsSync() {
  const on = document.getElementById('set_trailing_stop');
  const modeEl = document.getElementById('set_trailing_mode');
  const trigEl = document.getElementById('set_trailing_trigger_pct');
  const multEl = document.getElementById('set_trailing_atr_mult');
  const boxT = document.getElementById('ts-fld-trig');
  const boxM = document.getElementById('ts-fld-mult');
  const ex = document.getElementById('ts-explain');
  if (!modeEl || !ex) return;
  const enabled = !!(on && on.checked);
  const mode = modeEl.value;
  if (boxT) boxT.style.display = mode === 'breakeven' ? '' : 'none';
  if (boxM) boxM.style.display = mode === 'atr' ? '' : 'none';
  const trig = Number(trigEl && trigEl.value) || 3;
  const mult = Number(multEl && multEl.value) || 2;
  let txt;
  if (mode === 'atr') {
    const atr = 0.35, hi = 11.20;
    txt = `例：假设 ATR=0.35、倍数 ${mult}，买入后最高涨到 ${hi.toFixed(2)} 元 → 止损 = ${hi.toFixed(2)} − ${(mult * atr).toFixed(2)} = <b>${(hi - mult * atr).toFixed(2)}</b> 元；之后每创一个新高，止损跟着上移，回落时停在最高点算出的位置。`;
  } else {
    const cost = 10.00, line = cost * (1 + trig / 100);
    txt = `例：${cost.toFixed(2)} 元买入，涨到 +${trig}%（${line.toFixed(2)} 元）即触发 → 止损从原止损位抬到 <b>成本 ${cost.toFixed(2)}</b>，之后最差平出。`;
  }
  ex.innerHTML = (enabled ? '' : '<span class="up">当前关闭，以下仅为参数说明：</span> ') + txt;
  if (on && on.parentElement) on.parentElement.classList.toggle('off', !enabled);
}
async function saveSettings() {
  const keys = ['tp_score_min', 'tp_pos60_min', 'thr_full_score', 'thr_full_conf', 'thr_full_rr', 'thr_light_score', 'thr_light_rr', 'screen_amount_min', 'screen_top_n', 'screen_ytd_max', 'screen_big_day_min', 'screen_vr_min', 'screen_vr_max', 'screen_pos60_max', 'screen_amt_pct_min', 'screen_ret60_max', 'screen_atr_pct_max', 'screen_jinji_ma5_max', 'pos_full_pct', 'pos_light_pct', 'reassess_vr_thr', 'ledger_pos_amount', 'auction_open_lo', 'auction_open_hi', 'auction_vol_ratio', 'comm_rate', 'comm_min', 'holdings', 'price_min', 'price_max', 'fmv_min', 'fmv_max', 'turnover_min', 'turnover_max', 'trailing_stop', 'trailing_mode', 'trailing_trigger_pct', 'trailing_atr_mult'];
  const body = {}; keys.forEach(k => {
    const el = document.getElementById('set_' + k);
    if (!el) return;                     // 页面上没有该项就不传，避免把库里已有值清空
    body[k] = (el.type === 'checkbox') ? (el.checked ? '1' : '0') : el.value;
  });
  const msg = document.getElementById('set-msg'); if (msg) msg.textContent = '';
  try { await api('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (msg) { msg.className = 'hint dn'; msg.textContent = '✅ 已保存'; } }
  catch (e) { showErr((e && e.message) || e || '保存失败'); if (msg) { msg.className = 'hint up'; msg.textContent = '⚠ 保存失败'; } }
}
async function addCode() {
  const q = document.getElementById('newcode').value.trim(); if (!q) return;
  try { await api('/api/watchlist', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: q }) }); document.getElementById('newcode').value = ''; } catch (e) { alert('加入失败：' + ((e && e.message) || e)); return; }
  go('settings');
}
async function delCode(code) { try { await api('/api/watchlist/' + encodeURIComponent(code), { method: 'DELETE' }); } catch (e) { } go('settings'); }
async function saveLlm() {
  const url = document.getElementById('llm_url'), model = document.getElementById('llm_model'), key = document.getElementById('llm_key');
  const msg = document.getElementById('llm-test-msg');
  const u = (url.value || '').trim(), m = (model.value || '').trim(), k = (key.value || '').trim();
  // 密钥留空且之前没存过、也没填地址，就是「全部留空 → 本地算法」，属于合法保存
  if (msg) { msg.textContent = '⏳ 保存中...'; msg.className = 'hint'; }
  try {
    const r = await api('/api/llm/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: u, model: m, api_key: k }) }, 20000);
    if (!r.ok) { if (msg) { msg.className = 'hint up'; msg.textContent = '⚠ ' + esc(r.msg || '保存失败'); } return; }
    await go('settings');
  } catch (e) {
    if (msg) { msg.className = 'hint up'; msg.textContent = '⚠ ' + ((e && e.message) || e); }
  }
}
async function clearLlm() {
  if (!confirm('清空 LLM 配置，改为本地公式算法出结论？')) return;
  try { await api('/api/llm/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: '', model: '', api_key: '' }) }, 20000); await go('settings'); }
  catch (e) { showErr((e && e.message) || e || '清空失败'); }
}
async function llmTest() {
  const msg = document.getElementById('llm-test-msg'); if (!msg) return; msg.textContent = '⏳ 测试中...';
  try { const r = await api('/api/llm/test', { method: 'POST' }, 60000); msg.innerHTML = r.ok ? `<span class="dn">✅ 可用（${esc(r.model || '?')}，${r.seconds}s）</span>` : `<span class="up">⚠ ${esc(r.error || '失败')}</span>`; } catch (e) { msg.textContent = '⚠ ' + ((e && e.message) || e); }
}
async function conceptStats() {
  const el = document.getElementById('concept-stats'); if (!el) return;
  try { const d = await api('/api/concepts'); el.textContent = d.ok ? `概念 ${num(d.concepts)} 条 / 关联 ${num(d.rows)} 行` : ('⚠ ' + esc(d.err || '读取失败')); } catch (e) { el.textContent = '读取失败：' + ((e && e.message) || e); }
}
async function conceptSync(refresh) {
  const msg = document.getElementById('concept-msg'); if (!msg) return;
  msg.textContent = refresh === 2 ? '⏳ 全量同步中（约20~40分钟）...' : '⏳ 热概念同步中（约1~4分钟）...';
  try { const r = await api('/api/concepts?refresh=' + refresh, null, refresh === 2 ? 2700000 : 300000); msg.innerHTML = r.ok ? `<span class="dn">✅ 完成：概念 ${num(r.concepts)} / 关联 ${num(r.rows)}</span>` : `<span class="up">⚠ ${esc(r.err || '失败')}</span>`; conceptStats(); } catch (e) { msg.textContent = '⚠ ' + ((e && e.message) || e); }
}
async function exportBackup() {
  try {
    const [s, w] = await Promise.all([api('/api/settings'), api('/api/watchpool')]);
    const blob = new Blob([JSON.stringify({ settings: s, watchlist: (w.rows || []).map(r => ({ code: r.code, name: r.name })) }, null, 2)], { type: 'application/json' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'quantdesk_backup_' + new Date().toISOString().slice(0, 10) + '.json'; a.click();
  } catch (e) { alert((e && e.message) || e); }
}
async function runReset() {
  const msg = document.getElementById('reset-msg'); if (!msg) return;
  try { await api('/api/run/reset', { method: 'POST' }); msg.innerHTML = '<span class="dn">✅ 已复位</span>'; } catch (e) { msg.textContent = '⚠ ' + ((e && e.message) || e); }
}