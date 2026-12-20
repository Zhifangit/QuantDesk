/* QuantDesk apple core v3 — 侧边栏路由 + 工具函数 + 仪表组件 */
var OVERVIEW = null, chart = null, ERR_T = null, ERR_LAST = '';

var NAV = [
  ['dash', '仪表盘'], ['board', '结论看板'], ['watchpool', '预备池'], ['gelh', '暗盘魔方'],
  ['auction', '竞价策略'], ['re', '盘中重估'], ['rescreen', '盘中重筛'], ['ledger', '回测台账'],
  ['dq', '数据质量'], ['sim', '模拟炒股'], ['settings', '设置'],
];

function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function jsq(s) { return String(s == null ? '' : s).replace(/\\/g, '\\\\').replace(/'/g, "\\'"); }
function fmt(x, n = 2) { return x == null || x === '' ? '—' : Number(x).toFixed(n); }
function num(x, d = 0) { const v = Number(x); return isFinite(v) ? v : d; }
function nameOf(c) { return (c.name && c.name.trim()) ? c.name : c.code; }
function nameOf2(code) {
  const ov = OVERVIEW || {};
  const con = (ov.conclusions || []).find(c => c.code === code);
  const pick = (ov.picks || []).find(p => p.code === code);
  const w = (ov.watchlist || []).find(x => x.code === code);
  const nm = (con && con.name && String(con.name).trim()) ? con.name
    : (pick && pick.name && String(pick.name).trim()) ? pick.name
    : (w && w.name && String(w.name).trim()) ? w.name : '';
  return nm || code;
}
function lvChip(lv) { const m = { '满仓猛干': 'lv-full', '轻仓尝试': 'lv-light', '观望': 'lv-watch', '立即止损': 'lv-stop' }; const cls = m[lv] || 'neutral'; const inline = lv === '满仓猛干' ? ' style="background:rgba(52,199,89,.14);color:#16a34a"' : ''; return `<span class="chip ${cls}"${inline}>${esc(lv || '—')}</span>`; }
function aucChip(v) { const m = { '出手': 'lv-full', '谨慎出手': 'lv-light', '可试探': 'lv-light', '观望': 'lv-watch', '无数据': 'neutral', '异常': 'lv-stop' }; return `<span class="chip ${m[v] || 'neutral'}">${esc(v || '')}</span>`; }

/* 把系统黑话 action 翻译成人话（仅展示层，后端 action 字符串保持不变，逻辑不受影响） */

/* 依据栏黑话→人话（展示层替换，不动后端） */
function plainText(s) {
  let t = String(s == null ? '' : s);
  const R = [
    [/盘中不给轻仓/g, '盘中不临时加仓'],
    [/原档位[^，,；;]*非买入档/g, '原本就是观望（不该买）'],
    [/档位观望非买入档/g, '原本就是观望'],
    [/档位观望/g, '原结论是观望'],
    [/盘中闸门未过/g, '盘中条件没达标'],
    [/盘后闸门未过/g, '基础条件没达标'],
    [/过热封顶/g, '太热了不让追'],
    [/过热/g, '太热'],
    [/越买区上沿/g, '超过买入价上限'],
    [/追高降档/g, '涨太多所以降级'],
    [/买区上半部/g, '买入带偏贵的那半'],
    [/买区下半部/g, '买入带偏便宜的那半'],
    [/区内弱势/g, '买带里但偏弱'],
    [/区内强势/g, '买带里且偏强'],
    [/封顶轻仓/g, '最多只能轻仓'],
    [/非满仓猛干/g, '不是重仓信号'],
    [/量能未知/g, '成交量数据不全'],
    [/缩量/g, '成交量萎缩'],
    [/爆量/g, '成交量暴增'],
    [/放量/g, '成交量放大'],
  ];
  for (const [re, to] of R) t = t.replace(re, to);
  return t;
}

/* 盘中重筛依据摘要：保留「机器档位」之前的量化前缀，之后压成一句人话结论。
   detail 后半段常有重复（过热说两遍、闸门/档位/盘中不追叠加），只在这里展示层压缩，
   后端 detail 原文与展开的 rationale 不动。action 用来判断该说哪句人话。 */
function briefDetail(detail, action) {
  let d = String(detail == null ? '' : detail);
  const a = String(action == null ? '' : action);
  // 分界点：取「机器档位」与「现价XX」中较早出现者——两者都标记着后半段降档/原因堆叠的开始。
  // 有些 detail 没有机器档位那段（直接 · 现价…），若只认机器档位就会整段保留导致"观望"重复。
  let cut = d.indexOf('机器档位');
  const cutPx = d.search(/现价[\d.]/);
  if (cutPx >= 0 && (cut < 0 || cutPx < cut)) cut = cutPx;
  let head = cut >= 0 ? d.slice(0, cut) : d;
  head = head.replace(/\s*·\s*$/, '').trim();
  // 一句话结论：只说「稳定的降档主因」，不提"涨过买入价/越买区"这类随现价变化会失效的话。
  // 原因：判定/action 是重算那一刻的快照，而现价在实时轮询；若照抄 action 的"越买区"，
  // 现价回到买区内后就会自相矛盾（卡片显示区内91%，文字却说已涨过买入价）。
  // 买区位置由卡片上的"区内xx%"chip 实时展示，文字不重复它。
  let conclusion;
  if (/放量下跌|下跌未企稳/.test(d)) conclusion = '放量还在跌、没企稳，先不接';
  else if (/出手|现价可买/.test(a)) conclusion = '条件达标，可以考虑买';
  else if (/轻仓/.test(a)) conclusion = '条件只够轻仓，谨慎点';
  else if (/过热|太热/.test(d)) conclusion = '涨得太急、太热，先不追';
  else if (/机器档位|闸门未过|分数/.test(d)) conclusion = '分数或条件没到开仓线，先观望';
  else if (/观望|不追/.test(a)) conclusion = '条件不够，先观望';
  else conclusion = '按兵不动，再看看';
  return head ? (head + ' · ' + conclusion) : conclusion;
}

function plainAction(a) {
  a = String(a == null ? '' : a);
  if (!a) return '—';
  const M = {
    '取消计划（跌破买区，等站回）': '还没到买点·再等等',
    '不追（已越买区上沿）': '涨太高·不追',
    '观望（原档位不支持买入）': '今天只看不买',
    '观望（过热不追）': '太热了·不追',
    '现价可买': '现在可买',
    '现价可买（轻仓）': '可轻仓试试',
    '止盈/不追（持仓按计划止盈）': '到止盈·落袋',
    '放弃（已超过最高容忍买价）': '超价太多·放弃',
    '观察（放量下跌不接）': '放量下跌·先不接',
    '观察（暂不参与）': '再观察',
    '现价可买（追强）': '强势·可轻仓追',
  };
  if (M[a]) return M[a];
  // 括号前缀的兜底：把“XXX（原因）”保留主词、原因换人话
  let m = a.match(/^([^（]+)（(.+)）$/);
  if (m) {
    const head = M[m[1]] || m[1];
    return head;   // 只显示主词，去掉括号里的技术原因（详情里仍有）
  }
  return a;
}

/* ===== shadcn dashboard 范式组件（全站统一）===== */
/* KPI卡：label + value + delta(带箭头) + 一句话描述 */
function kpi(label, value, delta, desc) {
  const d = delta == null || delta === '' ? '' : `<div class="kd ${delta[0] === '-' ? 'dn' : delta[0] === '+' ? 'up' : ''}">${esc(delta)}</div>`;
  return `<div class="kpi"><div class="kk">${label}</div><div class="kv">${esc(value)}</div>${d}${desc ? `<div class="kdesc">${esc(desc)}</div>` : ''}</div>`;
}
/* 区块卡：标题 + 可选右侧动作 + 折叠按钮 + 内容 */
function sec(title, actions, body) {
  return `<div class="sec-card"><div class="sec-head"><span class="sec-t">${title}</span><span style="display:flex;gap:8px;align-items:center">${actions || ''}<button class="btn sm ghost sec-x" onclick="secToggle(this)">收起</button></span></div><div class="sec-body">${body}</div></div>`;
}
function secToggle(btn) {
  const body = btn.closest('.sec-card').querySelector('.sec-body');
  const hide = body.style.display !== 'none';
  body.style.display = hide ? 'none' : '';
  btn.textContent = hide ? '展开' : '收起';
}
/* 表格：cols=[{k,label,num?}], rows=[] */
function tbl(cols, rows) {
  const cls = c => [c.num ? 'num' : '', c.cls || ''].filter(Boolean).join(' '); 
  const head = cols.map(c => `<th${cls(c) ? ` class="${cls(c)}"` : ''}>${c.label}</th>`).join('');
  const body = (rows || []).map(r => '<tr>' + cols.map(c => `<td${cls(c) ? ` class="${cls(c)}"` : ''}>${r[c.k] == null ? '—' : r[c.k]}</td>`).join('') + '</tr>').join('');
  const dense = cols.length > 12 ? ' dense' : '';
  return `<div class="tblwrap"><table class="tbl${dense}"><thead><tr>${head}</tr></thead><tbody>${body || `<tr><td colspan="${cols.length}" class="hint">暂无数据</td></tr>`}</tbody></table></div>`;
}
/* tabs：[{id,label}] + 容器 id，配合 switchTab */
function tabsBar(items, active) {
  return `<div class="ptabs">` + items.map(t => `<button class="ptab${t.id === active ? ' on' : ''}" onclick="switchTab('${esc(jsq(t.id))}',this)">${esc(t.label)}</button>`).join('') + `</div>`;
}
/* ⓘ 悬停解释：术语不解释等于没展示 */
function itip(term, tip) {
  return `<span class="itip" tabindex="0" aria-label="${esc(term)}">ⓘ<span class="itip-pop">${esc(tip)}</span></span>`;
}

/* 自绘下拉：主题可控，替代原生 select（弹出列表跟令牌走） */
function mkSel(id, items, cur) {
  const lab = (items.find(i => i[0] === cur) || items[0])[1];
  return `<div class="dd" id="${esc(id)}"><button type="button" class="btn sm ghost" onclick="ddToggle('${esc(id)}')">${esc(lab)} ▾</button><ul>${items.map(i => `<li data-v="${esc(i[0])}" onclick="ddPick('${esc(id)}','${esc(i[0])}')">${esc(i[1])}</li>`).join('')}</ul></div>`;
}
function ddToggle(id) {
  const el = document.getElementById(id); if (!el) return;
  const open = el.classList.toggle('open');
  if (open) setTimeout(() => document.addEventListener('click', function h(e) { if (!e.target.closest('#' + id)) { el.classList.remove('open'); document.removeEventListener('click', h); } }), 0);
}
function ddPick(id, v) {
  const el = document.getElementById(id); if (!el) return;
  el.classList.remove('open');
  el.dataset.v = v;
  el.querySelector('button').textContent = el.querySelector(`li[data-v="${v}"]`).textContent + ' ▾';
  window.dispatchEvent(new CustomEvent('dd-change', { detail: { id, v } }));
}
function switchTab(id, btn) {
  btn.parentNode.querySelectorAll('.ptab').forEach(b => b.classList.remove('on'));
  btn.classList.add('on');
  if (typeof TAB_HANDLERS !== 'undefined' && TAB_HANDLERS[id]) TAB_HANDLERS[id]();
}
var TAB_HANDLERS = {};
function showErr(msg) {
  msg = String(msg == null ? '' : msg) || '未知错误';
  const now = Date.now();
  if (msg === ERR_LAST && now - (showErr._t || 0) < 2000) return;
  ERR_LAST = msg; showErr._t = now;
  document.getElementById('errbar').classList.add('on');
  document.getElementById('errbar-msg').textContent = '⚠ ' + msg;
  clearTimeout(ERR_T); ERR_T = setTimeout(hideErr, 12000);
}
function hideErr() { document.getElementById('errbar').classList.remove('on'); ERR_LAST = ''; }
window.onerror = function (m) { showErr(m); };
window.addEventListener('unhandledrejection', function (e) {
  const r = e && e.reason; showErr((r && r.message) || r || '请求失败');
});

async function api(u, opt, timeoutMs = 120000) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(u, Object.assign({ signal: ctl.signal }, opt || {}));
    if (!r.ok) {
      let msg = 'HTTP ' + r.status;
      try { const j = await r.json(); if (j && j.msg) msg = j.msg; } catch (e) { }
      throw new Error(msg);
    }
    const j = await r.json();
    return (j && typeof j === 'object' && ('data' in j)) ? j.data : j;
  } catch (e) {
    showErr(e && e.name === 'AbortError' ? '请求超时 ' + u : ((e && e.message) || e || '请求失败'));
    throw e;
  } finally { clearTimeout(t); }
}

/* ===== 路由 ===== */
let _route = null;
const PAGES = {};
async function go(name) {
  _route = name;
  document.querySelectorAll('#sidenav button').forEach(b => b.classList.toggle('on', b.dataset.t === name));
  const app = document.getElementById('app');
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  try { await PAGES[name](app); } catch (e) { app.innerHTML = `<div class="alert-banner">页面渲染失败：${esc((e && e.message) || e)}</div>`; }
}
function focusHead(title, sub, actions) {
  return `<div style="margin-bottom:40px"><h2 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;line-height:1.15;margin:0">${esc(title)}</h2>${sub ? `<p class="hint" style="margin:8px 0 0">${esc(sub)}</p>` : ''}${actions ? `<div style="margin-top:16px;display:flex;gap:8px">${actions}</div>` : ''}</div>`;
}

/* ===== SVG 半圆仪表 ===== */
function gauge(val, max, label, tone) {
  const frac = Math.max(0, Math.min(1, num(val) / max));
  const R = 70, CX = 90, CY = 92;
  const arc = `M ${CX - R} ${CY} A ${R} ${R} 0 0 1 ${CX + R} ${CY}`;
  const circ = Math.PI * R;
  const col = tone === 'good' ? '#34c759' : tone === 'bad' ? '#ff3b30' : tone === 'warn' ? '#b25000' : '#0071e3';
  return `<div class="gauge-card">
    <svg width="180" height="110" viewBox="0 0 180 110">
      <path d="${arc}" fill="none" stroke="rgba(0,0,0,.07)" stroke-width="12" stroke-linecap="round"/>
      <path d="${arc}" fill="none" stroke="${col}" stroke-width="12" stroke-linecap="round" stroke-dasharray="${circ} ${circ}" stroke-dashoffset="${circ * (1 - frac)}" style="transition:stroke-dashoffset .8s ease"/>
    </svg>
    <div class="gv" style="color:${col}">${val == null ? '—' : fmt(val, val >= 10 ? 0 : 1)}</div>
    <span class="gk">${esc(label)}</span>
  </div>`;
}
/* 行情元数据列（全站股票表同步用）：行上挂 m=<meta>，取值缺项显示— */
function metaOf(m) {
  return {
    msc: fmt(m && m.score, 1),
    mpx: fmt(m && m.px),
    mpct: `<span class="${num(m && m.pct) >= 0 ? 'up' : 'dn'}">${fmt(num(m && m.pct), 2)}%</span>`,
    mvr: fmt(m && m.vr, 2),
    mpos60: fmt(m && m.pos60, 1) + '%',
    mzone: `${fmt(m && m.zone_lo)}~${fmt(m && m.zone_hi)}`,
    msl: fmt(m && m.sl, 2),
    mtp: fmt(m && m.tp1, 2)
  };
}
const META_COLDefs = [
  { k: 'msc', label: '分数', num: 1, cls: 'nola gl' },
  { k: 'mpx', label: '现价', num: 1, cls: 'nola' },
  { k: 'mpct', label: '涨跌幅', num: 1, cls: 'nola' },
  { k: 'mvr', label: '量比', num: 1, cls: 'nola' },
  { k: 'mpos60', label: '60日位置', num: 1, cls: 'nola glp' },
  { k: 'mzone', label: '买区', num: 1, cls: 'nola gl' },
  { k: 'msl', label: '止损', num: 1, cls: 'nola' },
  { k: 'mtp', label: '止盈', num: 1, cls: 'nola' }
];
