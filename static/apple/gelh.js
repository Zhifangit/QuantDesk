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
// A股细分行业 → 对标美股板块（GICS 11大类 + 半导体/软件/银行/生物科技/航空/油服 细分）。
// 未列出的细分（综合/次新股/开发区等）归入对应大类或跳过；一个细分只归一类，避免重复计数。
const IND2SECT = {
  // 半导体/电子
  '半导体':'半导体','元件':'半导体','光学光电子':'半导体','电子器件':'半导体','电子化学品':'半导体','集成电路':'半导体','电子信息':'半导体',
  // 软件/计算机/IT
  '软件开发':'软件','软件服务':'软件','IT服务':'软件','计算机设备':'软件','互联网服务':'软件','游戏':'软件',
  // 科技硬件
  '消费电子':'科技','通信设备':'科技','通信服务':'通信服务','其他电子':'科技',
  // 银行/金融
  '银行':'银行','证券':'金融','保险':'金融','多元金融':'金融','金融行业':'金融',
  // 能源/油服
  '石油行业':'能源','石油加工贸易':'能源','煤炭行业':'能源','煤炭开采加工':'能源','油气开采及服务':'油服','油服工程':'油服',
  // 医疗保健/生物科技
  '化学制药':'医疗保健','中药':'医疗保健','医疗器械':'医疗保健','医疗服务':'医疗保健','医药商业':'医疗保健','生物制品':'生物科技','生物制药':'生物科技','基因测序':'生物科技',
  // 工业/机械/军工/航空
  '通用设备':'工业','专用设备':'工业','自动化设备':'工业','仪器仪表':'工业','电机':'工业','机械行业':'工业','工程机械':'工业','轨交设备':'工业','电网设备':'工业','发电设备':'工业','风电设备':'工业','光伏设备':'工业','电池':'工业','环保设备':'工业','环境治理':'工业','船舶制造':'工业','物流':'工业','港口航运':'工业','公路铁路运输':'工业','公路桥梁':'工业','交通运输':'工业','其他电源设备':'工业','军工电子':'工业','军工装备':'工业','航天航空':'航空','飞机制造':'航空','机场航运':'航空','航空机场':'航空',
  // 可选消费
  '汽车整车':'可选消费','汽车制造':'可选消费','汽车零部件':'可选消费','汽车服务及其他':'可选消费','摩托车':'可选消费','白色家电':'可选消费','黑色家电':'可选消费','小家电':'可选消费','厨卫电器':'可选消费','家电行业':'可选消费','电器行业':'可选消费','家居用品':'可选消费','家具行业':'可选消费','服装家纺':'可选消费','服装鞋类':'可选消费','纺织制造':'可选消费','纺织行业':'可选消费','零售':'可选消费','商业百货':'可选消费','贸易':'可选消费','物资外贸':'可选消费','互联网电商':'可选消费','旅游及酒店':'可选消费','酒店旅游':'可选消费','美容护理':'可选消费','教育':'可选消费','文化传媒':'可选消费','传媒娱乐':'可选消费','影视院线':'可选消费','其他社会服务':'可选消费',
  // 必选消费
  '白酒':'必选消费','饮料制造':'必选消费','酿酒行业':'必选消费','食品加工制造':'必选消费','食品行业':'必选消费','养殖业':'必选消费','农产品加工':'必选消费','种植业与林业':'必选消费','农林牧渔':'必选消费','农化制品':'必选消费','农药化肥':'必选消费',
  // 公用事业
  '电力':'公用事业','电力行业':'公用事业','燃气':'公用事业','供水供气':'公用事业','水务':'公用事业',
  // 材料
  '贵金属':'材料','有色金属':'材料','工业金属':'材料','小金属':'材料','能源金属':'材料','金属新材料':'材料','钢铁':'材料','钢铁行业':'材料','化学制品':'材料','化学原料':'材料','化学纤维':'材料','化纤行业':'材料','塑料制品':'材料','橡胶制品':'材料','造纸':'材料','造纸行业':'材料','包装印刷':'材料','印刷包装':'材料','非金属材料':'材料','建筑材料':'材料','建筑建材':'材料','玻璃行业':'材料','水泥行业':'材料','陶瓷行业':'材料','化工行业':'材料',
  // 房地产/建筑
  '房地产':'房地产','建筑装饰':'房地产','建筑行业':'房地产',
  // 通信服务
  '通信服务':'通信服务','电信运营':'通信服务',
};
// 把细分行业聚合到对标板块：涨幅按成分股数加权，净流入/涨跌家数求和，领涨取涨幅最高细分。
function aggIndustries(ind) {
  const m = {};
  for (const x of (ind || [])) {
    const s = IND2SECT[x.name]; if (!s) continue;
    if (!m[s]) m[s] = { s, pw:0, ps:0, net:0, up:0, dn:0, lead:'', lp:-1e9 };
    const w = Math.max(1, num(x.up_cnt) + num(x.dn_cnt));
    m[s].pw += w; m[s].ps += num(x.pct) * w;
    // net_in 只累加规范值：后端多数细分为「亿元」（|x|<1e6，可信）；
    // 少数来自另一数据源是「元」甚至累计值（|x|>=1e6，脏），直接跳过不猜量纲，避免污染整板。
    let ni = num(x.net_in); if (Math.abs(ni) < 1e6) m[s].net += ni;
    m[s].up += num(x.up_cnt); m[s].dn += num(x.dn_cnt);
    if (num(x.pct) > m[s].lp) { m[s].lp = num(x.pct); m[s].lead = x.leader || ''; }
  }
  return Object.values(m).map(v => ({ name:v.s, pct:v.pw ? v.ps/v.pw : 0,
    net_in:v.net, up_cnt:v.up, dn_cnt:v.dn, leader:v.lead })).sort((a,b)=>b.pct-a.pct);
}

/* QuantDesk apple gelh v6.1 — 真实契约：gelh.ind / gelh.us */
PAGES.gelh = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let g; try { g = await api('/api/gelh'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('gelh')">重试</button></div>`; return; }
  const idx = g.cn_idx || {};
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">暗盘魔方</h1><p class="hint" style="margin:6px 0 0">行业 ${(g.ind || []).length} · 美股视图 ${Object.keys(g.us_views || {}).length}</p></div>`;
  const kpiRow = (arr, stale) => `<div class="kpi-row gelh-kpi-row">` + arr.map(x => kpi(x.name || '', fmt(x.val != null ? x.val : (x.value != null ? x.value : null), 1), x.pct != null ? (x.pct > 0 ? '+' : '') + fmt(x.pct, 2) + '%' : '', stale ? '延时快照' : '实时')).join('') + `</div>`;
  if (Object.keys(idx).length) html += kpiRow(Object.values(idx), g.cn_idx_stale);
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
      const rows = aggIndustries(g.ind).map(x => ({ s: esc(x.name), pct: `<span class="${num(x.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(x.pct), 2)}%</span>`, up: num(x.up_cnt), dn: num(x.dn_cnt), lead: esc(x.leader || ''), net: fmt(num(x.net_in), 1) }));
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