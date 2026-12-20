/* QuantDesk apple watchpool v6.1 — 真实契约：wp.rows */
PAGES.watchpool = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let w; try { w = await api('/api/watchpool'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('watchpool')">重试</button></div>`; return; }
  const rows = w.rows || [], trend = w.trend_rows || [];
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">预备池</h1><p class="hint" style="margin:6px 0 0">${esc(w.date || '')} · ${rows.length}条 · 收的是还没拉出≥5%大阳（主力未启动）的票，与决策主榜互斥，只做观察、不直接给买入建议。</p></div>`;
  const rowOf = x => ({ n: esc(x.name || x.code), code: esc(String(x.code)), sc: fmt(x.score, 1), lv: lvChip(x.level), px: fmt(x.px), pct: `<span class="${num(x.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(x.pct), 2)}%</span>`, vr: fmt(x.vol_ratio, 2), pos60: fmt(x.pos60 != null ? x.pos60 : null, 1) + '%', zone: `${fmt(x.buy_lo)}~${fmt(x.buy_hi)}`, sl: fmt(x.sl, 2), tp1: fmt(x.tp1, 2), act: esc(plainAction(x.action || '')), op: `<button class="link-btn" onclick="openDetail('${esc(jsq(String(x.code)))}')">详情</button>` });
  const COLS = [
    { k: 'n', label: '名称' }, { k: 'code', label: '代码' }, { k: 'lv', label: '四色', cls: 'glp' },
    { k: 'sc', label: '分数', num: 1, cls: 'nola gl' },
    { k: 'px', label: '现价', num: 1, cls: 'nola gl' }, { k: 'pct', label: '涨幅', num: 1, cls: 'nola' }, { k: 'vr', label: '量比', num: 1, cls: 'nola' }, { k: 'pos60', label: '60日位置' + itip('60日位置', '现价在过去 60 个交易日高低区间内的分位；越高越贴近近期高点，突破追涨成本越高。'), num: 1, cls: 'nola glp' },
    { k: 'zone', label: '买区' + itip('买区', '突破确认后才允许买入的价格区间：低于下沿=未触发，高于上沿=追高。'), num: 1, cls: 'nola gl' }, { k: 'sl', label: '止损', num: 1, cls: 'nola' }, { k: 'tp1', label: '止盈', num: 1, cls: 'nola glp' },
    { k: 'act', label: '操作', cls: 'gl opcell' }, { k: 'op', label: '' }
  ];
  html += sec('蓄势池', `<span class="hint">${esc(w.date || '')} · ${rows.length}条</span>`, `<p class="hint" style="margin:0 0 10px;line-height:1.7">中低位潜伏：还没拉出大阳、但已站上 MA20、量能温和、处于 60 日中低位，技术面蓄势待发。等放量突破确认后才可能升级为正式买点。</p><div class="tight">${tbl(COLS, rows.map(rowOf))}</div>`);
  if (trend.length) html += sec('趋势池', `<span class="hint">${trend.length}只</span>`, `<p class="hint" style="margin:0 0 10px;line-height:1.7">高位慢牛：同样还没拉出大阳，但均线已多头排列、处于 60 日高位，趋势已经走成。等放量异动确认后再考虑，位置高、追涨成本也高。</p><div class="tight">${tbl(COLS, trend.map(rowOf))}</div>`);
  app.innerHTML = html;
};