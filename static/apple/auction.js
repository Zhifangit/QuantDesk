/* QuantDesk apple auction v7 — 范式：KPI + 逐标的判定表 */
PAGES.auction = async function (app, refresh) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  const url = '/api/auction' + (refresh ? '?refresh=1' : '');
  let a, ov = {};
  if (refresh) {
    // 主动刷新：先让后端现场拉取全市场新快照并重算竞价，再强制重读 overview，
    // 避免并行请求读到旧 spot / 15秒 overview 旧缓存导致现价没变。
    a = await api(url, null, 90000);
    try { ov = await api('/api/overview?refresh=1') || {}; } catch (e) { ov = {}; }
  } else {
    // 首次进入：竞价判定与结论页三张表并行拉取，一张失败不影响另一张展示。
    await Promise.all([
      api(url, null, 90000).then(r => { a = r; }).catch(e => { throw e; }),
      api('/api/overview').then(r => { ov = r || {}; }).catch(() => {})
    ]);
  }
  const rows = a.rows || [];
  const pickSet = new Set((ov.picks || []).map(p => p.code));
  const nOut = rows.filter(r => r.verdict === '出手').length;
  const nLight = rows.filter(r => r.verdict === '谨慎出手').length;
  const nProbe = rows.filter(r => r.verdict === '可试探').length;

  let html = `<div style="margin-bottom:20px;display:flex;align-items:center;gap:12px;flex-wrap:wrap">
    <h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">竞价策略</h1>
    <button class="btn sm ghost" onclick="refreshAuction()">⟳ 刷新竞价</button>
  </div>`;
  html += `<p class="hint" style="margin:-8px 0 20px">${esc(a.window_msg || '')}${a.now ? ' · 拉取于 ' + esc(a.now) : ''}${rows.length ? ' · ' + rows.length + '只跟踪' : ''} · 判定含主榜+自选，主策略只看来源=主榜</p>`;

  const kpiHtml = `<div class="kpi-row">` + kpi('出手', nOut, '', '高开+放量达标')
    + kpi('谨慎出手', nLight, '', '条件部分满足')
    + kpi('可试探', nProbe, '', '观望档竞价异动·人工看')
    + kpi('观望', rows.length - nOut - nLight - nProbe, '', '') + `</div>`;

  if (!rows.length) {
    html += kpiHtml;
    html += `<div class="alert-banner">暂无竞价数据。点上方「刷新竞价」主动拉取一次；竞价时段（9:25–9:30）内的数据会自动缓存，非该时段仅展示实时价格参考。
      <button class="btn sm" style="margin-left:8px" onclick="refreshAuction()">立即拉取</button></div>`;
    html += auctionBoardTables(ov);
    app.innerHTML = html;
    return;
  }

  html += kpiHtml;
  html += sec('逐标的判定', '', tbl([
    { k: 'n', label: '名称' }, { k: 'code', label: '代码' }, { k: 'src', label: '来源' }, ...META_COLDefs, { k: 'v', label: '判定' }, { k: 'gap', label: '高开%', num: 1 }, { k: 'vr', label: '量比', num: 1 }, { k: 'amt', label: '竞价成交额', num: 1 }, { k: 'rr', label: '赔率', num: 1 }, { k: 'why', label: '依据' }
  ], rows.map(r => ({ n: esc(nameOf2(r.code)), code: esc(String(r.code)), src: pickSet.has(r.code) ? '主榜' : '自选', ...metaOf(r.m), v: aucChip(r.verdict), gap: fmt(r.gap_pct, 2), vr: fmt(r.vol_ratio, 2), amt: r.amount != null ? fmt(num(r.amount) / 1e8, 2) + '亿' : '—', rr: fmt(r.rr_now, 2), why: esc((Array.isArray(r.why)?r.why:[]).slice(0, 2).join('；')) }))));
  html += auctionBoardTables(ov);
  app.innerHTML = html;
};

/* 结论页三张表搬到竞价页：共用精简列，数据与结论看板同源（/api/overview）。 */
function auctionBoardTables(ov) {
  const concls = ov.conclusions || [], wl = ov.watchlist || [];
  if (!concls.length && !wl.length) return '';
  const conMap = {}; concls.forEach(c => conMap[c.code] = c);
  const wlOrder = wl.map(w => w.code);
  const COLS = [
    { k: 'n', label: '名称' }, { k: 'code', label: '代码' }, { k: 'lv', label: '四色', cls: 'glp' },
    { k: 'raw', label: '原始分', cls: 'gl' }, { k: 'adj', label: '综合分', cls: 'glp' },
    { k: 'px', label: '现价', cls: 'gl' }, { k: 'pct', label: '涨跌' }, { k: 'zone', label: '买区', cls: 'gl' },
    { k: 'op', label: '', cls: 'gl' }
  ];
  const rowOf = c => ({
    n: esc(nameOf(c)), code: esc(String(c.code)), lv: lvChip(c.level),
    raw: fmt(c.score_raw, 1), adj: fmt(c.quant_score != null ? c.quant_score : c.score_adj, 1),
    px: fmt(c.px), pct: c.pct == null ? '—' : `<span class="${num(c.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(c.pct), 2)}%</span>`,
    zone: `${fmt(c.buy_lo)}~${fmt(c.buy_hi)}`,
    op: `<button class="link-btn" onclick="openDetail('${esc(jsq(String(c.code)))}')">详情</button>`
  });
  // ① 我的自选（按池顺序）
  const mine = wl.map(w => conMap[w.code]
    ? Object.assign({}, conMap[w.code], { name: conMap[w.code].name || w.name })
    : { code: w.code, name: w.name || w.code, level: '待分析' })
    .sort((a, b) => wlOrder.indexOf(a.code) - wlOrder.indexOf(b.code));
  let out = sec('📋 我的自选（结论看板）', `<span class="hint">${mine.length}只 · 按池顺序 · <b style="color:#e6930a">自选仅作观察；非主榜票统一显示观望（不参与主策略）</b></span>`, tbl(COLS, mine.map(rowOf)));
  // ② 筛选榜：公式可买档 top15（过滤前）；没有结论的显示公式档位，不叫“待深析”
  const topRaw = ov.top_buyable || [];
  const picked = topRaw.length ? topRaw.map(t => {
      const c = conMap[t.code] || {};
      return Object.assign({}, c, { code: t.code, name: t.name || c.name || t.code,
        score_raw: c.score_raw != null ? c.score_raw : t.score,
        px: c.px != null ? c.px : t.price, pct: c.pct != null ? c.pct : t.pct,
        level: c.level || t.level || '—',
        pass: t.quality_pass ? 1 : 0 });
    }) : (ov.picks || []).map(p => {
      const c = conMap[p.code] || {};
      return Object.assign({}, c, { code: p.code, name: p.name || c.name || p.code,
        score_raw: c.score_raw != null ? c.score_raw : (p.score_raw != null ? p.score_raw : p.score),
        level: c.level || '—' });
    });
  const passN = picked.filter(x => x.pass === 1).length;
  out += sec('🔍 筛选榜（公式可买档 top15）', `<span class="hint">${picked.length}只 · 质量通过 ${passN} 只（展示用；主榜只认每日第1）· 按原始分</span>`, tbl(COLS, picked.map(rowOf)));
  // ②b 待量能榜：其他质量条件全过，只差“全市场成交额近250日分位≥50%”（仅观察，不买）
  const needVol = (ov.need_volume || []).map(t => {
    const c = conMap[t.code] || {};
    return Object.assign({}, c, { code: t.code, name: t.name || c.name || t.code,
      score_raw: t.score != null ? t.score : c.score_raw,
      px: c.px != null ? c.px : t.price, pct: c.pct != null ? c.pct : t.pct,
      level: '观望',
      action: `待量能：全市场成交额近250日分位 ${t.amt_pct != null ? fmt(t.amt_pct, 1) + '%' : '—'} < 56%` });
  });
  out += sec('⏳ 待量能观察（只差250日成交额分位）', `<span class="hint">${needVol.length}只 · 其他质量条件已通过；仅观察，不买</span>`, needVol.length ? tbl(COLS, needVol.map(rowOf)) : `<div class="hint" style="padding:14px;text-align:center">当前没有“只差量能”的候选</div>`);
  // ③ 正常买入信号（仅最新交易日主榜，档位优先）
  const buyDate = String(ov.latest_trade_date || '');
  const RANK = { '满仓猛干': 0, '轻仓尝试': 1 };
  const pickCodes = new Set((ov.picks || []).map(p => p.code));
  // 只认主榜（screen_picks@latest_trade_date）；自选/观察池/重筛的买入档不是主策略信号
  const buy = concls.filter(c => pickCodes.has(c.code) && RANK[c.level] != null && String(c.date || '') === buyDate)
    .sort((a, b) => (RANK[a.level] - RANK[b.level]) || (num(b.score_raw) - num(a.score_raw)));
  const buyBody = buy.length ? tbl(COLS, buy.map(rowOf))
    : `<div class="hint" style="padding:14px;text-align:center">✅ ${esc(buyDate || '最新交易日')} 无正常买入信号（主榜 0 只 / 全部观望）</div>`;
  out += sec('🎯 正常买入信号（主榜）', `<span class="hint">${buy.length}只 · 仅主榜 ${esc(buyDate || '—')}</span>`, buyBody);
  return out;
}

/* 主动刷新竞价：带 refresh=1 触发后端现场拉取，不依赖竞价窗口缓存 */
async function refreshAuction() {
  const btn = document.querySelector('button[onclick="refreshAuction()"]');
  if (btn) { btn.disabled = true; btn.textContent = '⟳ 拉取中...'; }
  try { await PAGES.auction(document.getElementById('app'), true); }
  catch (e) { showErr((e && e.message) || e || '拉取失败'); }
}
