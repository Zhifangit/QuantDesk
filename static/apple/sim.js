/* QuantDesk apple sim v6.1 — 真实契约：positions{status,price,buy_price,shares,pnl} */
PAGES.sim = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let d; try { d = await api('/api/sim'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('sim')">重试</button></div>`; return; }
  const pos = d.positions || [];
  const open = pos.filter(p => p.status !== 'sold'), closed = pos.filter(p => p.status === 'sold');
  const mv = open.reduce((a, p) => a + num(p.price) * num(p.shares), 0);
  const floatPnl = open.reduce((a, p) => a + (num(p.price) - num(p.buy_price)) * num(p.shares), 0);
  const realized = closed.reduce((a, p) => a + num(p.pnl), 0);
  let html = `<div style="margin-bottom:24px;display:flex;align-items:flex-start;justify-content:space-between;gap:10px"><div><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">模拟炒股</h1><p class="hint" style="margin:6px 0 0">持仓 ${open.length} · 已平仓 ${closed.length}</p></div><button class="btn sm" id="sim-reassess-btn" onclick="simReassess()">⟳ 重估持仓</button></div>`;
  html += `<div class="kpi-row">` + kpi('现金', fmt(d.cash, 0), '', '可用') + kpi('市值', fmt(mv, 0), '', '按最新价') + kpi('浮动盈亏', fmt(floatPnl, 0), num(floatPnl) >= 0 ? '+' : '', '') + kpi('已实现', fmt(realized, 0), num(realized) >= 0 ? '+' : '', '') + kpi('总资产', fmt(d.cash + mv, 0), '', '') + `</div>`;
  const tsOn = !!d.trailing_on, tsMode = d.trailing_mode === 'atr' ? 'ATR 跟踪' : '保本';
  const tsHint = tsOn
    ? `<span class="hint">移动止损已启用（${tsMode}）· ↑ = 止损已被抬高，红字 = 现价已跌破该止损</span>`
    : `<span class="hint">移动止损未启用 <button class="link-btn" onclick="go('settings')">去设置</button></span>`;
  const PB_TONE = { red: '#ff3b30', green: '#16a34a', blue: '#0071e3', gray: 'var(--muted)' };
  html += sec('持仓', tsHint, tbl([
    { k: 'n', label: '名称' }, { k: 'pb', label: '应对', cls: 'pbcell' }, { k: 'lp', label: '现价', num: 1 }, { k: 'tp', label: '止盈', num: 1 }, { k: 'sl', label: '止损', num: 1 }, { k: 'op', label: '' }
  ], open.map(p => {
    let sl = '—';
    if (p.trail_sl != null) {
      const broke = num(p.price) > 0 && num(p.price) <= num(p.trail_sl);
      const st = broke ? 'color:#ff3b30;font-weight:600' : '';
      sl = `<span style="${st}" title="${esc(p.trail_info || '')}">${fmt(p.trail_sl, 2)}${p.trail_raised ? ' ↑' : ''}${broke ? ' 破' : ''}</span>`;
    }
    const pb = p.playbook || {};
    const pbColor = PB_TONE[pb.tone] || 'var(--muted)';
    const pbCell = pb.action
      ? `<span style="color:${pbColor};font-weight:600" title="${esc(pb.why || '')}">${esc(plainAction(pb.action))}</span>`
      : '—';
    const lp = fmt(p.price) + (p.px_src === '实时' ? '<sup style="color:var(--muted);font-size:9px">实</sup>' : '');
    // 止盈：显示目标价 + 距止盈还差多少%；已到止盈则红色标注"已达"
    let tp = '—';
    const tp1 = num(p.tp1), cp = num(p.price);
    if (tp1 > 0) {
      const gap = cp > 0 ? (tp1 / cp - 1) * 100 : 0;
      const reached = cp >= tp1;
      const tst = reached ? 'color:#ff3b30;font-weight:600' : '';
      tp = `<span style="${tst}" title="系统止盈目标 ${fmt(tp1, 2)}">${fmt(tp1, 2)}<small style="color:var(--muted);font-size:10px"> ${reached ? '已达' : '+' + gap.toFixed(1) + '%'}</small></span>`;
    }
    const fpAmt = num((num(p.price) - num(p.buy_price)) * num(p.shares));
    const pnlPct = num(p.buy_price) > 0 ? ((num(p.price) / num(p.buy_price) - 1) * 100) : 0;
    // 名称带代码+股数+买价（悬停看全），现价带浮盈%：省出列宽给止盈/止损
    const nmCell = `<span title="${esc(String(p.code))} · ${num(p.shares)}股 · 成本${fmt(p.buy_price, 2)}">${esc(p.name || '')}<small style="display:block;color:var(--muted);font-size:10px">${esc(String(p.code))} · ${num(p.shares)}股</small></span>`;
    const lpCell = lp + `<small style="display:block;font-size:10px;color:${fpAmt >= 0 ? '#ff3b30' : '#16a34a'}">${pnlPct >= 0 ? '+' : ''}${pnlPct.toFixed(1)}% ${fpAmt >= 0 ? '+' : ''}${fmt(fpAmt, 0)}</small>`;
    return { n: nmCell, pb: pbCell, lp: lpCell, tp, sl, op: `<button class="link-btn" onclick="simSell('${esc(jsq(String(p.code)))}', ${num(p.shares)}, '${esc(jsq(p.name || ''))}')">卖出</button>` };
  })));
  html += sec('买入下单', '<span class="hint">100股整数手 · 价格留空按现价（偏离现价超25%会被拒）</span>', `<div style="display:flex;gap:8px;align-items:center"><input id="sim-code" class="sm input" placeholder="代码（6位）" style="flex:1" oninput="simPriceHint()"><input id="sim-price" class="sm input" type="number" step="0.01" min="0" placeholder="买入价（留空=现价）" style="width:160px"><input id="sim-shares" class="sm input" type="number" step="100" placeholder="股数" style="width:110px"><button class="btn sm" onclick="simBuy()">买入</button></div>`);
  if (closed.length) html += sec('已平仓', '', tbl([{ k: 'c', label: '代码' }, { k: 'n', label: '名称' }, { k: 'bp', label: '买价', num: 1 }, { k: 'sp', label: '卖价', num: 1 }, { k: 'pnl', label: '盈亏', num: 1 }], closed.map(p => ({ c: esc(String(p.code)), n: esc(p.name || ''), bp: fmt(p.buy_price), sp: fmt(p.sell_price), pnl: fmt(p.pnl) }))));
  app.innerHTML = html;
};
async function simBuy() {
  const codeEl = document.getElementById('sim-code'), priceEl = document.getElementById('sim-price'), sharesEl = document.getElementById('sim-shares');
  const code = codeEl.value.trim(), shares = parseInt(sharesEl.value, 10), priceRaw = priceEl.value.trim();
  if (!/^\d{6}$/.test(code)) { alert('代码需为6位数字'); return; }
  if (!(shares > 0 && shares % 100 === 0)) { alert('股数需为100整数倍'); return; }
  const body = { code, shares };
  if (priceRaw !== '') {
    const px = Number(priceRaw);
    if (!(px > 0)) { alert('买入价需为正数；留空则按现价成交'); return; }
    body.price = px;
  }
  try {
    const r = await api('/api/sim/buy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) { alert(r.msg || '买入失败'); return; }
    alert('已买入 ' + r.shares + ' 股 @ ' + fmt(r.price, 2) + ' 元' + (priceRaw === '' ? '（现价）' : '（委托价）'));
  } catch (e) { alert((e && e.message) || e); return; }
  go('sim');
}
var _simPxHint = { t: 0 };
async function simPriceHint() {
  const el = document.getElementById('sim-code'), pe = document.getElementById('sim-price');
  if (!el || !pe) return;
  const code = el.value.trim();
  if (!/^\d{6}$/.test(code)) { pe.placeholder = '买入价（留空=现价）'; return; }
  const now = Date.now();
  if (now - (_simPxHint.t || 0) < 600) return;
  _simPxHint.t = now;
  try {
    const r = await api('/api/kline/' + code, {}, 15000);
    const cEl = document.getElementById('sim-code');
    if (!cEl || cEl.value.trim() !== code) return;
    const kl = r && r.kline, px = kl && kl.length ? Number(kl[kl.length - 1].close) : 0;
    if (px > 0) pe.placeholder = '现价 ' + fmt(px, 2) + '（留空按此价）';
  } catch (e) { /* 查价失败不影响下单，后端仍按现价成交 */ }
}
async function simSell(code, shares, name) {
  const total = Number(shares) || 0;
  const nm = name || code;
  const inp = prompt(`卖出 ${nm}（${code}）\n当前持仓 ${total} 股\n\n输入卖出股数（100的倍数，留空或=${total} 为全部卖出）：`, String(total));
  if (inp === null) return;                       // 取消
  let want = String(inp).trim() === '' ? total : parseInt(inp, 10);
  if (!isFinite(want) || want <= 0 || want % 100 !== 0) { alert('卖出股数须为 100 的正整数倍'); return; }
  if (want > total) { alert(`不能超过持仓 ${total} 股`); return; }
  const tip = want >= total ? `确认全部卖出 ${nm} ${total} 股？` : `确认卖出 ${nm} ${want} 股（余 ${total - want} 股）？`;
  if (!confirm(tip)) return;
  try { await api('/api/sim/sell', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code, shares: want }) }); }
  catch (e) { alert((e && e.message) || e); }
  go('sim');
}
/* 重估持仓：现场刷新各持仓的盘中判定（/api/reassess?refresh=1），
   重估会更新结论表 level/action，进而让 /api/sim 的应对策略用最新判定。
   重估结果不改变模拟盘持仓本身，只是刷新分析口径。 */
async function simReassess() {
  const btn = document.getElementById('sim-reassess-btn');
  if (btn) { btn.disabled = true; btn.textContent = '⏳ 重估中...'; }
  try {
    const r = await api('/api/reassess?refresh=1', {}, 180000);
    const n = (r && r.rows || []).length;
    go('sim');
    setTimeout(() => { const b = document.getElementById('sim-reassess-btn'); if (b) b.textContent = '✓ 已重估'; }, 300);
    if (n === 0 && r && r.err) alert('重估未出结果：' + r.err);
  } catch (e) {
    if (btn) { btn.disabled = false; btn.textContent = '⟳ 重估持仓'; }
    alert('重估失败：' + ((e && e.message) || e));
  }
}
