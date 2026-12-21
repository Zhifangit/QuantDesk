/* QuantDesk apple board v6 — 范式：KPI + 筛选条 + 全量决策表（行级操作） */
PAGES.board = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let o;
  try { o = await api('/api/overview'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('board')">重试</button></div>`; return; }
  OVERVIEW = o;
  const concls = o.conclusions || [];
  // KPI 与买入信号卡统一口径：只统计最新交易日，避免历史僵尸信号（掉池后未再分析）冒充当前可操作数
  const kpiDate = String(o.latest_trade_date || '');
  const cnt = { '满仓猛干': 0, '轻仓尝试': 0, '观望': 0, '立即止损': 0 };
  // screen_candidate=筛选榜候选深析结果（个股评级），不是可操作信号；只用于给候选榜补综合分，不计入 KPI，避免虚增"轻仓尝试"。
  concls.forEach(c => { if (String(c.date || '') === kpiDate && cnt[c.level] != null && c.source !== 'screen_candidate') cnt[c.level]++; });
  const t = o.market_temp || {}, ml = o.mainline || null;
  const dq = Array.isArray(o.data_quality) ? o.data_quality.filter(x => x && x.level && x.level !== 'ok') : [];
  const wlRows = o.watchlist || [];
  const wlOrder = wlRows.map(w => w.code), wlSet = new Set(wlOrder);
  const conMap = {}; concls.forEach(c => conMap[c.code] = c);
  // 以自选表为准：有结论的用结论，没结论的留占位行（待分析），否则新加的自选看板完全不显示
  const mine = wlRows.map(w => {
    const c = conMap[w.code];
    return c ? Object.assign({}, c, { name: c.name || w.name })
             : { code: w.code, name: w.name || w.code, level: '待分析', _pending: true };
  }).sort((a, b) => wlOrder.indexOf(a.code) - wlOrder.indexOf(b.code));
  // 筛选标的：取筛选榜 top15（top_buyable，质量过滤前按分数排名的候选），即使主榜空仓也照常展示。
  // 关键：level 是「公式可买档」（只看分数），不能直接当最终档显示——必须看 quality_pass。
  //   quality_pass=0 = 没过质量过滤（大盘量能闸等）= 实际观望/不能买，档位应显示「观望」，否则会与空仓自相矛盾。
  // 分数用筛选榜 score；交易字段（买入区间/止盈止损/现价等）从当日结论补全，但不能用旧结论的虚高分/档串味。
  const picked = (o.top_buyable || []).map(p => {
    const c = conMap[p.code] || {};
    const pass = num(p.quality_pass, 0) === 1;
    return Object.assign({}, c, {
      code: p.code, name: p.name || c.name || p.code, rank: p.rank,
      score_raw: p.score != null ? p.score : c.score_raw,
      // 没过质量过滤 → 观望；过了才用筛选榜档位
      level: pass ? (p.level || c.level || '轻仓尝试') : '观望',
      _gateFail: !pass,
      date: p.date || c.date,
      px: p.price != null ? p.price : c.px,
      pct: p.pct != null ? p.pct : c.pct,
      vr: p.vol_ratio != null ? p.vol_ratio : c.vr,
      pos60: p.pos_in_60d != null ? p.pos_in_60d : c.pos60,
      action: pass ? (c.action || '') : '今天只看不买（大盘量能闸关）'
    });
  }).sort((a, b) => (num(a.rank, 999) - num(b.rank, 999)) || (num(b.score_raw) - num(a.score_raw)));
  // 待量能榜：除“全市场成交额近250日分位≥50%”外，其余质量条件（量比/位置/ret60）都通过的票
  const needVol = (o.need_volume || []).map(p => {
    const c = conMap[p.code] || {};
    return Object.assign({}, c, {
      code: p.code, name: p.name || c.name || p.code, rank: p.rank,
      score_raw: p.score != null ? p.score : c.score_raw, level: '观望', _needVol: true,
      date: p.date || c.date,
      px: p.price != null ? p.price : c.px, pct: p.pct != null ? p.pct : c.pct,
      vr: p.vol_ratio != null ? p.vol_ratio : c.vr,
      pos60: p.pos_in_60d != null ? p.pos_in_60d : c.pos60,
      action: `待量能：全市场成交额近250日分位 ${p.amt_pct != null ? fmt(p.amt_pct, 1) + '%' : '—'} < 50%`
    });
  }).sort((a, b) => (num(a.rank, 999) - num(b.rank, 999)) || (num(b.score_raw) - num(a.score_raw)));

  const todayN = concls.filter(c => String(c.date || '') === kpiDate).length;
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">结论看板</h1><p class="hint" style="margin:6px 0 0">${esc(kpiDate || '—')} · 今日 ${todayN} 条 / 累计 ${concls.length} 条${o.running ? ' · 跑批运行中' : ''} · <button class="btn sm" onclick="runNow('postmarket')">盘后跑一轮</button></p></div>`;
  html += `<div class="bestplay">
    <div class="bp-t"><span class="bp-tag">v3.2.4 盈亏比优选</span>主榜先排名后过滤 + 风控（研究回测，仅供参考）</div>
    <div>① <b>信号</b>：全市场可买档（满仓优先，原始分降序）先取 top15 → 质量过滤：量比 1.8–3.0、60日位置≤90%、全市场成交额近一年分位≥50%、60日涨幅≤26%、ATR20%≤5.5%；主板且流通市值≥100亿（不炒小炒差），不限换手</div>
    <div>② <b>何时买</b>：盘后筛出 → 次日 9:25 竞价确认（开盘在买区上半部且高开）→ 开盘价买</div>
    <div>③ <b>买多少</b>：每天只买排第 1 的那只（同日的第 2 只不买），买 50% 资金；最多 5 仓；满仓/轻仓档都是 50%；闲置现金按 2% 年化</div>
    <div>④ <b>何时卖</b>：买入后第 2 个交易日收盘卖（T+2；T+1 更稳，T+3 为旧默认）</div>
    <div>⑤ <b>研究回测</b>（2015-01~2026-12，费后 0.127%，单票 50%、最多5槽，真实收盘逐日盯市）：100 万 → 约 870.7 万；年化 20.64%、最大回撤 -13.65%、Sharpe 1.36、Calmar 1.51；385 笔、胜率 56.1%、单笔均值 +1.19%、PF 1.90（较旧版收益更高，但回撤/交易次数也更高）。<b>不构成收益承诺；fmv≥100亿用当前快照过滤历史属近似、联合参数为跨期筛选候选，先纸面/小仓验证。</b></div>
  </div>`;
  html += `<div class="kpi-row">` + Object.entries(cnt).map(([k, v]) => kpi(k, v, '', kpiDate ? '截至 ' + esc(kpiDate) : '')).join('') + `</div>`;

  let env = '';
  if (t.level != null) env += `🌡️ ${fmt(t.score, 0)} ${esc(t.level)} · ${esc(t.advice || '')}`;
  if (ml && ml.sectors && ml.sectors.length) env += ` · 🧭 ${ml.sectors.slice(0, 6).map(x => esc(x.name)).join('、')}`;
  if (o.risk_tags && o.risk_tags.length) env += ` · ⚠ ${o.risk_tags.map(x => esc(x.tag)).join('、')}`;
  if (dq.length || o.risk_notice) env += ` · 📋 ${dq.map(x => esc(x.level)).join('、')}${o.risk_notice ? ' ⚠' : ''}`;
  if (env) html += `<div class="hint" style="margin-bottom:16px">${env}</div>`;

  const rowOf = (c, addBtn) => ({
    n: nameOf(c), code: esc(String(c.code)), lv: lvChip(c.level),
    raw: fmt(c.score_raw, 1), adj: fmt(c.quant_score != null ? c.quant_score : c.score_adj, 1),
    zone: `${fmt(c.buy_lo)}~${fmt(c.buy_hi)}`, tp: `${fmt(c.tp1)}/${fmt(c.tp2)}`, sl: fmt(c.sl),
    px: fmt(c.px), pct: c.pct == null ? '—' : `<span class="${num(c.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(c.pct), 2)}%</span>`, vr: fmt(c.vr, 2), pos60: c.pos60 == null ? '—' : fmt(c.pos60, 1) + '%',
    rr: fmt(c.rr_now), conf: fmt(c.confidence, 0), rk: fmt(num(c.risk), 2), dt: esc(String(c.date || '')),
    act: c._pending ? '<span class="hint">待跑批分析</span>' : esc(plainAction(c.action || '')),
    op: `<button class="link-btn" onclick="openDetail('${esc(jsq(String(c.code)))}')">详情</button>` + (addBtn && !wlSet.has(c.code) ? ` <button class="link-btn" onclick="addPick('${esc(jsq(String(c.code)))}')">＋自选</button>` : '')
  });
  const COLS = [
    { k: 'n', label: '名称' }, { k: 'code', label: '代码' }, { k: 'lv', label: '四色', cls: 'glp' },
    { k: 'raw', label: '原始分', cls: 'gl' }, { k: 'adj', label: '综合分', num: 1, cls: 'nola glp' },
    { k: 'px', label: '现价', num: 1, cls: 'nola gl' }, { k: 'pct', label: '涨跌幅', num: 1, cls: 'nola' }, { k: 'vr', label: '量比', num: 1, cls: 'nola' }, { k: 'pos60', label: '60日位置', num: 1, cls: 'nola glp' },
    { k: 'zone', label: '买入区间', cls: 'gl' }, { k: 'tp', label: '止盈tp1/2', num: 1, cls: 'nola' }, { k: 'sl', label: '止损', num: 1, cls: 'nola glp' },
    { k: 'rr', label: '赔率', cls: 'gl' }, { k: 'conf', label: '信心', num: 1, cls: 'nola' }, { k: 'rk', label: '风险', num: 1, cls: 'nola glp' },
    { k: 'op', label: '', cls: 'gl' }
  ];
  const dtOf = arr => { const ds = [...new Set(arr.map(c => c.date).filter(Boolean))].sort(); return ds.length ? ds[ds.length - 1] : ''; };
  const pendingCnt = mine.filter(c => c._pending).length;
  // 买入信号卡（v3.2.2 口径，与竞价页 auction.js 一致）：只认【主榜 picks】——
  // screen_picks@最新交易日 是质量过滤通过的主策略信号；自选/观察池/盘中重筛(rescreen/rescreen_pm)
  // 的买入档不是主策略信号，不得混入（否则主榜 0 只空仓时，旧的 rescreen 买入档会冒充"当前买入信号"）。
  const buyDate = String(o.latest_trade_date || '');
  const BUY_RANK = { '满仓猛干': 0, '轻仓尝试': 1 };
  const pickCodes = new Set((o.picks || []).map(p => p.code));
  const buySignals = concls.filter(c => pickCodes.has(c.code) && BUY_RANK[c.level] != null && String(c.date || '') === buyDate)
    .sort((a, b) => (BUY_RANK[a.level] - BUY_RANK[b.level]) || (num(b.score_raw) - num(a.score_raw)));
  const fullN = buySignals.filter(c => c.level === '满仓猛干').length;
  const lightN = buySignals.filter(c => c.level === '轻仓尝试').length;
  const buyBody = buySignals.length
    ? tbl(COLS, buySignals.map(c => rowOf(c, true)))
    : `<div class="hint" style="padding:16px;text-align:center">✅ ${esc(buyDate || '最新交易日')} 无正常买入信号（主榜 0 只 / 全部观望）。买入档出现后会按「满仓猛干 → 轻仓尝试」汇总显示。</div>`;
  html += sec('我的自选', `<span class="hint">${mine.length}只 · 按池顺序${pendingCnt ? ` · ${pendingCnt}只待分析` : ''}${dtOf(mine) ? ' · 结论日 ' + esc(dtOf(mine.filter(c => !c._pending))) : ''} · <b style="color:#e6930a">自选仅作观察；非主榜票统一显示观望（不参与主策略）</b></span>`, tbl(COLS, mine.map(c => rowOf(c, false))));
  const gateFailN = picked.filter(c => c._gateFail).length;
  html += sec('筛选榜（公式可买档 top15）', `<span class="hint">${picked.length}只 · 按分数排序${gateFailN ? ` · <b style="color:#e6930a">${gateFailN}只未过质量过滤=观望</b>` : ''} · ${esc(picked[0] && picked[0].date || '')}</span>`, tbl(COLS, picked.map(c => rowOf(c, true))));
  html += sec('⏳ 待量能观察（只差250日成交额分位）', `<span class="hint">${needVol.length}只 · 量比/60日位置/ret60/ATR 等其他条件已通过；全市场成交额近250日分位＜50% → 仅观察，不买</span>`, needVol.length ? tbl(COLS, needVol.map(c => rowOf(c, true))) : `<div class="hint" style="padding:14px;text-align:center">当前没有“只差量能”的候选</div>`);
  html += sec('🎯 正常买入信号（主榜）', `<span class="hint">${buySignals.length}只 · 满仓${fullN} / 轻仓${lightN} · 仅主榜 ${esc(buyDate || '—')} · 按档位优先,同档按分数</span>`, buyBody);
  if ((o.log || []).length || o.running) {
    const _pg = o.progress || null;
    const _pgText = _pg ? `${_pg.stage} ${_pg.done}/${_pg.total}${_pg.pct != null ? '（' + _pg.pct + '%）' : ''}` : '';
    html += `<details class="disclose" ${o.running ? 'open' : ''}><summary>跑批日志${o.running ? ' · 实时刷新中' + (_pgText ? ' · ' + _pgText : '') : ''}</summary>` +
      `<div class="hint" id="run-progress" style="padding:4px 0${_pg ? '' : ';display:none'}">${_pg ? '⏳ ' + esc(_pgText) : ''}</div>` +
      `<div class="logbox" id="runlog-box">${esc((o.log || []).join('\n'))}</div></details>`;
  }
  app.innerHTML = html;
  if (o.running) startLogPoll(); else stopLogPoll();
};
async function addPick(code) { await api('/api/watchlist', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code, name: nameOf2(code) }) }); go('board'); }
async function runNow(session) {
  const b = document.querySelector('button[onclick^="runNow("]');
  if (b) { b.disabled = true; const t = b.textContent; b.textContent = '⏳ 跑批中...'; b._orig = t; }
  try {
    await api('/api/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session }) });
    await go('board');
  } catch (e) {
    showErr((e && e.message) || e || '跑批失败');
    if (b) { b.disabled = false; b.textContent = b._orig || '盘后跑一轮'; }
  }
}

/* ===== 跑批日志自动轮询：仅刷新日志框，不重绘整页，不打断用户操作 ===== */
var _logTimer = null, _logBusy = false, _logRunning = false;
function stopLogPoll() { if (_logTimer) { clearInterval(_logTimer); _logTimer = null; } }
function startLogPoll() {
  stopLogPoll();
  _logRunning = true; // 调用本函数的前提是进入时正在跑批；首轮 tick 若已结束也要触发整页刷新
  _logTimer = setInterval(async () => {
    // 离开看板页 / 日志框已被移除 → 停止，避免跨页堆积请求
    if (_route !== 'board' || !document.getElementById('runlog-box')) { stopLogPoll(); return; }
    if (_logBusy) return;
    _logBusy = true;
    try {
      const r = await fetch('/api/overview', { cache: 'no-store' });
      if (!r.ok) return;
      let j = await r.json();
      const o = (j && typeof j === 'object' && 'data' in j) ? j.data : j;
      const box = document.getElementById('runlog-box');
      if (!box) { stopLogPoll(); return; }
      box.textContent = (o.log || []).join('\n') || '暂无日志';
      box.scrollTop = box.scrollHeight; // 跟随最新一行
      const pg = o.progress || null;
      const pgEl = document.getElementById('run-progress');
      if (pgEl) {
        if (pg) { pgEl.style.display = ''; pgEl.textContent = `⏳ ${pg.stage} ${pg.done}/${pg.total}${pg.pct != null ? '（' + pg.pct + '%）' : ''}`; }
        else { pgEl.style.display = 'none'; }
      }
      const sm = box.closest('details') && box.closest('details').querySelector('summary');
      if (sm) sm.textContent = o.running ? ('跑批日志 · 实时刷新中' + (pg ? ` · ${pg.stage} ${pg.done}/${pg.total}` : '')) : '跑批日志';
      // 跑批刚结束：停轮询 + 整页刷新一次，让结论/KPI 更新
      if (_logRunning && !o.running) { stopLogPoll(); go('board'); return; }
      _logRunning = !!o.running;
    } catch (e) { /* 轮询失败静默，不弹错误条 */ }
    finally { _logBusy = false; }
  }, 4000);
}