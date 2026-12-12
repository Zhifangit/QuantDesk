/* QuantDesk apple gelh v6.1 — 真实契约：gelh.ind / gelh.us */
PAGES.gelh = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let g; try { g = await api('/api/gelh'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('gelh')">重试</button></div>`; return; }
  const idx = g.cn_idx || {};
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">暗盘魔方</h1><p class="hint" style="margin:6px 0 0">行业 ${(g.ind || []).length} · 美股视图 ${Object.keys(g.us_views || {}).length}</p></div>`;
  if (Object.keys(idx).length) html += `<div class="kpi-row">` + Object.values(idx).map(x => kpi(x.name || '', fmt(x.value != null ? x.value : null, 1), x.pct != null ? (x.pct > 0 ? '+' : '') + fmt(x.pct, 2) + '%' : '', '实时')).join('') + `</div>`;
  html += `<div class="ptabs"><button class="ptab on" onclick="gelhTab('cn',this)">大A行业</button><button class="ptab" onclick="gelhTab('us',this)">美股板块</button></div><div id="gelh-body"></div>`;
  app.innerHTML = html; gelhTab('cn');
};
function gelhTab(k, btn) {
  if (btn && btn.parentNode) { btn.parentNode.querySelectorAll('.ptab').forEach(b => b.classList.remove('on')); btn.classList.add('on'); }
  const el = document.getElementById('gelh-body'); if (!el) return;
  api('/api/gelh').then(g => {
    if (k === 'cn') {
      const rows = (g.ind || []).map(x => ({ s: esc(x.name), pct: `<span class="${num(x.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(x.pct), 2)}%</span>`, up: num(x.up_cnt), dn: num(x.dn_cnt), lead: esc(x.leader || ''), net: fmt(num(x.net_in), 1) }));
      el.innerHTML = sec('大A行业板块（按涨幅排序）', '', tbl([{ k: 's', label: '板块' }, { k: 'pct', label: '涨跌幅', num: 1 }, { k: 'up', label: '上涨家数', num: 1 }, { k: 'dn', label: '下跌家数', num: 1 }, { k: 'net', label: '净流入', num: 1 }, { k: 'lead', label: '领涨股' }], rows));
    } else {
      const us = Array.isArray(g.us) ? g.us : Object.values(g.us || {});
      const rows = (g.us_views || []).map ? (g.us_views || []) : [];
      const US2CN = { XLK: '科技/半导体', XLF: '金融', XLE: '能源/石油', XLV: '医药', XLI: '机械/工业', XLY: '消费', XLP: '食品/日用', XLU: '电力/公用', XLB: '有色/化工', XLC: '传媒/通信', XLRE: '地产', SMH: '半导体', IGV: '软件', XBI: '生物医药', KRE: '银行', KWEB: '中概互联网', JETS: '航空机场', OIH: '油服' };
      const leads = (Array.isArray(g.us) ? g.us : Object.values(g.us || {})).filter(x => x && x.kind === 'lead');
      const leadsBy = {};
      for (const l of leads) (leadsBy[l.sect] = leadsBy[l.sect] || []).push(l.name || l.sym);
      el.innerHTML = sec('美股板块', '', tbl([{ k: 's', label: '板块' }, { k: 'pct', label: '涨跌幅', num: 1 }, { k: 'cn', label: '对应A股行业' }, { k: 'ld', label: '领涨股' }], (Array.isArray(g.us_views) ? g.us_views : Object.values(g.us_views || {})).map(x => ({ s: esc(x.name || x), pct: fmt(num(x.pct != null ? x.pct : null), 2), cn: esc(US2CN[x.sym] || '—'), ld: esc((leadsBy[x.sym] || []).slice(0, 3).join('、') || '—') }))));
    }
  }).catch(() => { el.innerHTML = '<div class="empty">读取失败</div>'; });
}