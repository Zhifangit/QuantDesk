/* QuantDesk apple dash v6.1 — 真实契约：鳄鱼=/api/eypai.gelh，sim=positions自算，dq={items,score} */
function crocHub(ep) {
  const croc = (ep && ep.row) || {};
  const arr = x => Array.isArray(x) ? x : (x == null || x === '' ? [] : String(x).split(/[,，;；、]/));
  const leadersFmt = (() => {
    try {
      const v = typeof croc.leaders === 'string' ? JSON.parse(croc.leaders) : (Array.isArray(croc.leaders) ? croc.leaders : []);
      return (v || []).slice(0, 5).map(l => `${l.name || ''}${l.lianban ? `(${l.lianban}板)` : ''}${l.ind ? `·${l.ind}` : ''}`).join('、') || '—';
    } catch (e) { return '—'; }
  })();
  const pairs = [
    ['数据日', croc.date || '—'], ['综合得分率', croc.rate != null ? fmt(num(croc.rate), 1) + '%' : '—'], ['总样本/满仓可用', `${num(croc.total)} / ${num(croc.full_avail)}`], ['状态', croc.state || '—'], ['风格', (() => { const s = croc.style || '', n = croc.style_note || ''; return (n && s && n.startsWith(s)) ? n : ((s + (n ? ' ' + n : '')) || '—'); })()], ['一票否决', croc.veto ? (croc.veto_reason || String(croc.veto)) : '无'], ['警告', arr(croc.warns).join('；') || '无'], ['主线行业', arr(croc.leader_inds).join('、') || '—'], ['领涨股', leadersFmt], ['大盘环境因子', ep && ep.mf_adj != null ? `${ep.mf_adj > 0 ? '+' : ''}${ep.mf_adj}（${(ep.mf_why || []).join('；')}）` : '—'], ['IM基差', (() => { const e = (ep && ep.emo) || {}, s = (((ep || {}).basis_rt || {}).syms || {}).IM || {}; return `${fmt(e.im_basis, 2)}（日度）· ${s.v_now != null ? `实时${fmt(s.v_now, 2)}` : '无实时'}${s.delta_day != null ? ` · 日内${s.delta_day > 0 ? '+' : ''}${fmt(s.delta_day, 2)}` : ''}${s.asof ? ` · ${s.asof}` : ''}`; })()], ['IF基差', (() => { const e = (ep && ep.emo) || {}, s = (((ep || {}).basis_rt || {}).syms || {}).IF || {}; return `${fmt(e.if_basis, 2)}（日度）· ${s.v_now != null ? `实时${fmt(s.v_now, 2)}` : '无实时'}${s.delta_day != null ? ` · 日内${s.delta_day > 0 ? '+' : ''}${fmt(s.delta_day, 2)}` : ''}${s.asof ? ` · ${s.asof}` : ''}`; })()]
  ];
  return '<div class="hub">' + pairs.map(([k, v]) => `<div class="hub-card"><div class="hub-k">${esc(k)}</div><div class="hub-v">${esc(v)}</div></div>`).join('') + '</div>';
}
async function refreshCroc() {
  // 必须带 refresh=1：后端只有收到该参数才会真去 eypai.net 拉最新数据；
  // 不带参数时只是把库里同一份数据再读一遍，看起来"点了没反应"。
  const btn = document.querySelector('button[onclick="refreshCroc()"]');
  const label = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = '⏳ 同步中（约20秒）'; }
  try {
    const ep = await api('/api/eypai?refresh=1', null, 90000);
    const el = document.querySelector('.hub');
    if (el) el.outerHTML = crocHub(ep);
    // KPI 里的鳄鱼得分率也要同步更新，否则上方卡片还是旧值
    const row = (ep && ep.row) || {};
    const kpiCards = document.querySelectorAll('.kpi');
    for (const k of kpiCards) {
      const kk = k.querySelector('.kk');
      if (kk && kk.textContent.indexOf('鳄鱼得分率') === 0) {
        const kv = k.querySelector('.kv'), kd = k.querySelector('.kdesc');
        const nv = row.rate != null ? fmt(num(row.rate), 1) + '%' : '—';
        if (kv) kv.textContent = nv;
        if (kd) kd.textContent = (row.style || '') + (row.veto ? ` · ⛔${row.veto_reason || row.veto}` : '');
        break;
      }
    }
    if (btn) {
      const d = row.date ? ` 已更新至 ${row.date}` : ' 已刷新';
      btn.textContent = '✓' + d;
      setTimeout(() => { btn.textContent = label || '刷新'; btn.disabled = false; }, 2600);
    }
  } catch (e) {
    if (btn) { btn.textContent = '✕ 刷新失败'; setTimeout(() => { btn.textContent = label || '刷新'; btn.disabled = false; }, 2600); }
    showErr((e && e.message) || e || '鳄鱼罗盘刷新失败');
  }
}
PAGES.dash = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 汇总今日数据...</div>';
  let ov, yp;
  try { ov = await api('/api/overview'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('dash')">重试</button></div>`; return; }
  OVERVIEW = ov;
  yp = await Promise.allSettled([api('/api/eypai'), api('/api/dataquality')]).then(r => r.map(x => x.status === 'fulfilled' ? x.value : null));
  const [ep, dq] = yp;
  let led = null, sim = null;
  [led, sim] = await Promise.allSettled([api('/api/ledger', null, 8000), api('/api/sim')]).then(r => r.map(x => x.status === 'fulfilled' ? x.value : null));

  const croc = (ep && ep.row) || {};
  const emo = (ep && ep.emo) || {};
  const arr = x => Array.isArray(x) ? x : (x == null || x === '' ? [] : String(x).split(/[,，;；、]/));
  const t = ov.market_temp || {};
  const st = (led && led.stats && led.stats.t1) || {};
  const score = dq ? Number(dq.score) : null;
  const issues = dq && Array.isArray(dq.items) ? dq.items.filter(x => x && x.level && x.level !== 'ok') : [];
  const concls = ov.conclusions || [];
  const cnt = { '满仓猛干': 0, '轻仓尝试': 0, '观望': 0, '立即止损': 0 };
  concls.forEach(c => { if (cnt[c.level] != null) cnt[c.level]++; });
  const pos = (sim && sim.positions) || [];
  const open = pos.filter(p => p.status !== 'sold');
  const mv = open.reduce((a, p) => a + num(p.price) * num(p.shares), 0);
  const floatPnl = open.reduce((a, p) => a + (num(p.price) - num(p.buy_price)) * num(p.shares), 0);
  const realized = pos.filter(p => p.status === 'sold').reduce((a, p) => a + num(p.pnl), 0);

  const leadersFmt = (() => {
    try {
      const v = typeof croc.leaders === 'string' ? JSON.parse(croc.leaders) : (Array.isArray(croc.leaders) ? croc.leaders : []);
      return (v || []).slice(0, 5).map(l => `${l.name || ''}${l.lianban ? `(${l.lianban}板)` : ''}${l.ind ? `·${l.ind}` : ''}`).join('、') || '—';
    } catch (e) { return '—'; }
  })();
  const riskChip = lv => {
    const cls = /高|严|否决|high|error/.test(lv) ? 'bad' : (/中|警|warn|med/.test(lv) ? 'warn' : 'neutral');
    return `<span class="chip ${cls}">${esc(lv || '提示')}</span>`;
  };
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">仪表盘</h1><p class="hint" style="margin:6px 0 0">今日概览 · ${esc(ov.latest_trade_date || '')} <button class="btn sm" onclick="go('dash')">刷新</button></p></div>`;
  html += `<div class="kpi-row">` +
    kpi('市场温度' + itip('市场温度', '市场环境综合分（涨跌家数/连板/基差等）：越高越适合开仓，越低越应收缩仓位。'), fmt(t.score, 0), t.level || '', (t.advice ? esc(t.advice) : '') + (t.data_date ? ` · ${esc(t.data_date)}收盘` : '')) +
    kpi('鳄鱼得分率' + itip('鳄鱼得分率', '鳄鱼罗盘的全量历史综合评分，用于判断当日是否适合开仓；明细见下方全量表。'), croc.rate != null ? fmt(num(croc.rate), 1) + '%' : '—', croc.state || '', (croc.style || '') + (croc.veto ? ` · ⛔${esc(croc.veto_reason || croc.veto)}` : '')) +
    kpi('模拟盘总资产', fmt(sim ? sim.cash + mv : null, 0), `${open.length}/3只`, `浮盈 ${fmt(floatPnl, 0)} · 已实现 ${fmt(realized, 0)}`) +
    kpi('数据健康度', score != null ? `${Math.round(score)}/100` : '—', issues.length ? `${issues.length}项异常` : '全部正常', `台账T+1 ${num(st.n)}笔 · 胜率 ${fmt(num(st.win_rate), 1)}%`) +
    kpi('涨停 / 跌停', `${num(emo.zt)} / ${num(emo.dt)}`, '', `炸板率 ${fmt(num(emo.zbr), 1)}%`) +
    kpi('连板 / 晋级率', `${num(emo.maxboard)} / ${fmt(num(emo.jinji), 1)}%`, '', 'IF基差日内 ' + (ep && ep.if_basis_chg != null ? (ep.if_basis_chg > 0 ? '+' : '') + fmt(ep.if_basis_chg, 1) : '—')) +
    `</div>`;


  html += `<div class="sec-card"><div class="sec-head" style="justify-content:flex-start"><span class="sec-t">🐊 鳄鱼罗盘 · 全量</span><button class="btn sm ghost" onclick="refreshCroc()">刷新</button></div><div class="sec-body">` + crocHub(ep) + '</div></div>';
  if (issues.length || ov.risk_notice) html += `<div class="alert-banner">📋 ${issues.map(x => `${esc(x.level)}:${esc(x.title)} — ${esc(x.body)}`).join('；')}${ov.risk_notice ? ' ⚠' + esc(ov.risk_notice) : ''}</div>`;
  if (ov.risk_tags && ov.risk_tags.length) html += sec('风险标签', '', tbl([{ k: 't', label: '标签' }, { k: 'l', label: '级别' }, { k: 'w', label: '说明' }], ov.risk_tags.map(x => ({ t: esc(x.tag), l: riskChip(x.level), w: esc(x.text || '') }))));
  if (open.length) html += sec('持仓逐只明细', '', tbl([{ k: 'n', label: '名称' }, { k: 'c', label: '代码' }, { k: 'px', label: '现价', num: 1 }, { k: 'bp', label: '成本', num: 1 }, { k: 'fp', label: '浮盈', num: 1 }, { k: 'sl', label: '距止损', num: 1 }], open.map(p => {
    const c = concls.find(x => x.code === p.code) || {};
    const px = num(p.price), sl = num(c.sl);
    return { n: esc(p.name || ''), c: esc(String(p.code)), px: fmt(px, 2), bp: fmt(num(p.buy_price), 2), fp: fmt((px - num(p.buy_price)) / (num(p.buy_price) || 1) * 100, 2) + '%', sl: sl ? fmt((px - sl) / (px || 1) * 100, 2) + '%' : '—' };
  })));
  app.innerHTML = html;
};