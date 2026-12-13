function sectIcon(n) {
  const K = [['半导体','🖥️'],['银行','🏦'],['证券','📈'],['保险','🛡️'],['多元金融','🏦'],['金融','🏦'],
    ['煤','⛏️'],['石油','🛢️'],['油气','🛢️'],['燃气','🔥'],['能源','⚡'],['电力','⚡'],['光伏','☀️'],['风电','🌬️'],['电池','🔋'],['电网','⚡'],
    ['药','💊'],['医','⚕️'],['生物','🧬'],['医疗','⚕️'],
    ['钢','⛏️'],['铁','⛏️'],['有色','⛏️'],['金属','⛏️'],['化工','🧪'],['化学','🧪'],['塑料','🧪'],['橡胶','🧪'],['水泥','🧱'],['玻璃','🧱'],['陶瓷','🧱'],
    ['地产','🏠'],['建筑','🏗️'],['装饰','🎨'],['建材','🧱'],
    ['汽车','🚗'],['车','🚗'],
    ['食品','🍜'],['饮料','🥤'],['酒','🍶'],['养殖','🐄'],['种植','🌾'],['农产品','🌾'],['农业','🌾'],
    ['零售','🛍️'],['电商','🛒'],['消费电子','📱'],['家电','📺'],['服装','👕'],['纺织','🧵'],['家居','🪑'],['日用','🧴'],['美容','💄'],
    ['传媒','📰'],['影视','🎬'],['游戏','🎮'],['教育','📚'],['旅游','🧳'],['酒店','🏨'],['机场','✈️'],['航运','🚢'],['港口','⚓'],['物流','🚚'],['公路','🛣️'],['铁路','🚄'],['轨交','🚇'],
    ['机械','⚙️'],['设备','🏭'],['军工','🎖️'],['航空','✈️'],
    ['光电','💡'],['元件','🔩'],['电子','💻'],
    ['软件','💾'],['计算机','🖥️'],['IT','🖱️'],['互联网','🌐'],['通信','📡'],['5G','📶'],
    ['综合','📦'],['其他','📊']];
  for (const [k, v] of K) if (n.includes(k)) return v;
  return '📊';
}
const SECT_ICON = { '科技': '💻', '金融': '🏦', '能源': '⚡', '医疗保健': '⚕️', '工业': '🏭', '可选消费': '🛍️', '必选消费': '🛒', '公用事业': '🔌', '材料': '⛏️', '通信服务': '📡', '房地产': '🏠', '半导体': '🖥️', '软件': '💾', '生物科技': '🧬', '银行': '🏦', '中概': '🐉', '航空': '✈️', '油服': '🛢️' };
const SECT2CN = { '科技': '科技/半导体', '金融': '金融', '能源': '能源/石油', '医疗保健': '医药', '工业': '机械/工业', '可选消费': '消费', '必选消费': '食品/日用', '公用事业': '电力/公用', '材料': '有色/化工', '通信服务': '传媒/通信', '房地产': '地产', '半导体': '半导体', '软件': '软件', '生物科技': '生物医药', '银行': '银行', '中概': '中概互联网', '航空': '航空机场', '油服': '油服' };

/* QuantDesk apple gelh v6.1 — 真实契约：gelh.ind / gelh.us */
PAGES.gelh = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let g; try { g = await api('/api/gelh'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('gelh')">重试</button></div>`; return; }
  const idx = g.cn_idx || {};
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">暗盘魔方</h1><p class="hint" style="margin:6px 0 0">行业 ${(g.ind || []).length} · 美股视图 ${Object.keys(g.us_views || {}).length}</p></div>`;
  const kpiRow = arr => `<div class="kpi-row">` + arr.map(x => kpi(x.name || '', fmt(x.val != null ? x.val : (x.value != null ? x.value : null), 1), x.pct != null ? (x.pct > 0 ? '+' : '') + fmt(x.pct, 2) + '%' : '', '实时')).join('') + `</div>`;
  if (Object.keys(idx).length) html += kpiRow(Object.values(idx));
  if ((g.us_idx || []).length) html += kpiRow(g.us_idx);
  html += `<div style="display:flex;align-items:center;justify-content:space-between"><div class="ptabs"><button class="ptab on" onclick="gelhTab('cn',this)">大A行业</button><button class="ptab" onclick="gelhTab('us',this)">美股板块</button></div><button class="btn sm ghost" onclick="gelhRefresh()">刷新</button></div><div id="gelh-body"></div>`;
  const nw = g.news || [];
  if (nw.length) html += sec('新闻快报（近3日）', '', `<div class="prow-list">` + nw.slice(0, 40).map(x => `<div class="prow"><span class="muted" style="white-space:nowrap">${esc(x.t)}</span><a href="${esc(x.url)}" target="_blank" style="flex:1;color:var(--txt);text-decoration:none">${esc(x.title)}</a><span class="muted" style="white-space:nowrap">${esc(x.media)}</span></div>`).join('') + `</div>`);
  const ml = g.news_llm || {};
  if (ml.text) html += sec('大师日报（LLM 总结）', '', `<div style="white-space:pre-wrap;line-height:1.7">${esc(ml.text)}</div>`);
  app.innerHTML = html; gelhTab('cn');
};
async function gelhRefresh() {
  try { await api('/api/gelh?refresh=1'); } catch (e) { /* 失败也重渲染 */ }
  const on = [...document.querySelectorAll('.ptab')].find(b => b.classList.contains('on'));
  gelhTab(on && on.textContent.includes('美股') ? 'us' : 'cn', null);
}
function gelhTab(k, btn) {
  if (btn && btn.parentNode) { btn.parentNode.querySelectorAll('.ptab').forEach(b => b.classList.remove('on')); btn.classList.add('on'); }
  const el = document.getElementById('gelh-body'); if (!el) return;
  api('/api/gelh').then(g => {
    if (k === 'cn') {
      const rows = (g.ind || []).map(x => ({ s: esc(x.name), pct: `<span class="${num(x.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(x.pct), 2)}%</span>`, up: num(x.up_cnt), dn: num(x.dn_cnt), lead: esc(x.leader || ''), net: fmt(num(x.net_in), 1) }));
      el.innerHTML = sec('大A行业板块（按涨幅排序）', '', `<div class="pgrid">` + rows.map(r => `<div class="ptile"><span class="pn">${sectIcon(r.s)} ${r.s}</span><span class="pv ${r.pct.includes('-')?'dn':'up'}">${r.pct}</span><span class="ph">上涨 ${r.up} · 下跌 ${r.dn} · 净流入 ${r.net} · 领涨：${r.lead || '—'}</span></div>`).join('') + `</div>`);
    } else {

      const us = Array.isArray(g.us) ? g.us : Object.values(g.us || {});
      const leadsBy = {};
      for (const l of us) if (l && l.kind === 'lead' && l.sect) (leadsBy[l.sect] = leadsBy[l.sect] || []).push(l.name || l.sym);
      const sects = us.filter(x => x && x.kind === 'sect');
      el.innerHTML = sec('美股板块', '', `<div class="pgrid">` + sects.map(x => { const cn = SECT2CN[x.name] || '—', ld = (leadsBy[x.name] || []).slice(0, 3).join('、') || '—'; return `<div class="ptile"><span class="pn">${SECT_ICON[x.name] || sectIcon(x.name)} ${esc(x.name)}</span><span class="pv ${num(x.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(x.pct), 2)}%</span><span class="ph">对应A股：${cn} · 领涨：${esc(ld)}</span></div>`; }).join('') + `</div>`);

    }
  }).catch(() => { el.innerHTML = '<div class="empty">读取失败</div>'; });
}