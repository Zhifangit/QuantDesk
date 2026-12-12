/* QuantDesk apple sim v6.1 — 真实契约：positions{status,price,buy_price,shares,pnl} */
PAGES.sim = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let d; try { d = await api('/api/sim'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('sim')">重试</button></div>`; return; }
  const pos = d.positions || [];
  const open = pos.filter(p => p.status !== 'sold'), closed = pos.filter(p => p.status === 'sold');
  const mv = open.reduce((a, p) => a + num(p.price) * num(p.shares), 0);
  const floatPnl = open.reduce((a, p) => a + (num(p.price) - num(p.buy_price)) * num(p.shares), 0);
  const realized = closed.reduce((a, p) => a + num(p.pnl), 0);
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">模拟炒股</h1><p class="hint" style="margin:6px 0 0">持仓 ${open.length}/3 · 已平仓 ${closed.length}</p></div>`;
  html += `<div class="kpi-row">` + kpi('现金', fmt(d.cash, 0), '', '可用') + kpi('市值', fmt(mv, 0), '', '按最新价') + kpi('浮动盈亏', fmt(floatPnl, 0), num(floatPnl) >= 0 ? '+' : '', '') + kpi('已实现', fmt(realized, 0), num(realized) >= 0 ? '+' : '', '') + kpi('总资产', fmt(d.cash + mv, 0), '', '') + `</div>`;
  html += sec('持仓', '', tbl([
    { k: 'c', label: '代码' }, { k: 'n', label: '名称' }, ...META_COLDefs, { k: 'sh', label: '股数', num: 1 }, { k: 'bp', label: '买价', num: 1 }, { k: 'lp', label: '现价', num: 1 }, { k: 'fp', label: '浮盈', num: 1 }, { k: 'op', label: '' }
  ], open.map(p => ({ c: esc(String(p.code)), n: esc(p.name || ''), ...metaOf(p.m), sh: num(p.shares), bp: fmt(p.buy_price), lp: fmt(p.price), fp: fmt((num(p.price) - num(p.buy_price)) * num(p.shares)), op: `<button class="link-btn" onclick="simSell('${esc(jsq(String(p.code)))}')">卖出</button>` }))));
  html += sec('买入下单', '<span class="hint">最多同时持3只 · 100股整数手</span>', `<div style="display:flex;gap:8px"><input id="sim-code" class="sm input" placeholder="代码（6位）" style="flex:1"><input id="sim-shares" class="sm input" type="number" step="100" placeholder="股数" style="width:110px"><button class="btn sm" onclick="simBuy()">买入</button></div>`);
  if (closed.length) html += sec('已平仓', '', tbl([{ k: 'c', label: '代码' }, { k: 'n', label: '名称' }, { k: 'bp', label: '买价', num: 1 }, { k: 'sp', label: '卖价', num: 1 }, { k: 'pnl', label: '盈亏', num: 1 }], closed.map(p => ({ c: esc(String(p.code)), n: esc(p.name || ''), bp: fmt(p.buy_price), sp: fmt(p.sell_price), pnl: fmt(p.pnl) }))));
  app.innerHTML = html;
};
async function simBuy() {
  const code = document.getElementById('sim-code').value.trim(), shares = parseInt(document.getElementById('sim-shares').value, 10);
  if (!/^\d{6}$/.test(code)) { alert('代码需为6位数字'); return; }
  if (!(shares > 0 && shares % 100 === 0)) { alert('股数需为100整数倍'); return; }
  try { const r = await api('/api/sim/buy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code, shares }) }); if (!r.ok) alert(r.msg || '买入失败'); } catch (e) { alert((e && e.message) || e); }
  go('sim');
}
async function simSell(code) { if (!confirm('确认卖出 ' + code + '？')) return; try { await api('/api/sim/sell', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code }) }); } catch (e) { alert((e && e.message) || e); } go('sim'); }