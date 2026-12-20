/* QuantDesk apple detail — K线详情弹窗（MACD/九转/四色推导） */
var _thrCache = null;
async function openDetail(code) {
  // 数据准备阶段：先隐藏弹窗并清掉上一只的残留，等所有内容 ready 后一次性显示，杜绝"半窗→全窗"跳变
  var _m = document.getElementById('modal');
  if (_m) _m.classList.remove('on');
  var _t = document.getElementById('mtitle'), _h2 = document.getElementById('mhead2'), _md = document.getElementById('mdetail');
  if (_h2) _h2.innerHTML = '';
  if (_md) _md.innerHTML = '';
  if (chart) { chart.dispose(); chart = null; }
  var _ch = document.getElementById('chart');
  if (_ch) {
    _ch.style.height = (window.innerWidth <= 820 ? '380px' : '560px');
    _ch.innerHTML = '';
  }
  // 并发发起慢请求：与 kline 同时开始，避免正文最后才等它们导致"半窗→全窗"
  const divergencePromise = api('/api/divergence?codes=' + encodeURIComponent(code)).catch(() => null);
  if (!_thrCache) {
    const settingsPromise = api('/api/settings').catch(() => ({}));
    _thrCache = await settingsPromise;   // 提前等，确保后续渲染块内无 await
  }
  const d = await api('/api/kline/' + code);
  let ov = ((OVERVIEW || {}).conclusions || []).find(x => x.code === code);
  const pick = ((OVERVIEW || {}).picks || []).find(p => p.code === code);
  if (!ov) {
    try {
      const ev = await api('/api/evaluate/' + encodeURIComponent(code), { method: 'POST' });
      if (ev && ev.code === code && ev.level) ov = ev;
    } catch (e) { }
  }
  if (!ov) {
    const f = (d && d.features) || {};
    let wpName = '';
    try { const wp = await api('/api/watchpool'); wpName = ([...((wp || {}).rows || []), ...((wp || {}).trend_rows || [])].find(x => x.code === code) || {}).name || ''; } catch (e) { }
    ov = { name: wpName || code, level: '', score_raw: f.score_raw, score_detail: f.score_detail, score_adj: f.score_raw, _fb: true, buy_lo: f.zones && f.zones.buy_lo, buy_hi: f.zones && f.zones.buy_hi, tp1: f.zones && f.zones.tp1, sl: f.zones && f.zones.sl, rr_now: f.zones && f.zones.rr_now, rr_zone: f.zones && f.zones.rr_zone, action: f.zones && f.zones.action };
    try {
      const T2 = await api('/api/settings') || {};
      const tLS = num(T2.thr_light_score ?? 65), tLR = num(T2.thr_light_rr ?? 0.9);
      ov.level = (num(f.score_raw) >= tLS && ((f.zones && num(f.zones.rr_now)) >= tLR || (f.zones && num(f.zones.rr_zone)) >= 2.0)) ? '轻仓尝试' : '观望';
    } catch (e) { ov.level = '观望'; }
  }
  const nm = (d.name && d.name.trim() && d.name !== code) ? d.name
    : (ov?.name && ov.name.trim() && ov.name !== code) ? ov.name
    : (pick?.name && pick.name.trim() && pick.name !== code) ? pick.name : code;
  document.getElementById('mtitle').innerHTML =
    `<span style="font-size:24px;font-weight:600;letter-spacing:-.015em">${esc(nm)} <span style="font-size:13px;color:var(--muted);font-weight:400">${esc(code)}</span></span> ${lvChip(ov?.level)}`;
  const kl = d.kline || [];
  const dates = kl.map(r => r.date);
  const ohlc = kl.map(r => [r.open, r.close, r.low, r.high]);
  const ma = (n) => kl.map((r, i) => { if (i < n - 1) return null; let s = 0; for (let j = i - n + 1; j <= i; j++) s += kl[j].close; return +(s / n).toFixed(2); });
  const UP = '#ff3b30', DN = '#34c759';
  const series = [{ name: 'K', type: 'candlestick', data: ohlc, itemStyle: { color: UP, color0: DN, borderColor: UP, borderColor0: DN } }];
  // 显式颜色：MA5 改回蓝色（SVG 会解析 var(--warn) 成亮黄，浅底很难看清；原 Canvas 回退为蓝）
  [[5, '#0071e3'], [10, '#0071e3'], [20, '#0071e3'], [60, 'var(--muted)']].forEach(([n, c]) =>
    series.push({ name: 'MA' + n, type: 'line', data: ma(n), smooth: true, lineStyle: { width: 1.2, color: c }, symbol: 'none' }));
  const ml = [];
  if (ov) {
    ml.push({ yAxis: ov.buy_hi, lineStyle: { color: DN, type: 'dashed' }, label: { formatter: '买区上沿 ' + fmt(ov.buy_hi), position: 'end', color: DN, fontSize: 11, backgroundColor: '#ffffffE0', borderRadius: 3, padding: [2, 4] } });
    ml.push({ yAxis: ov.buy_lo, lineStyle: { color: DN, type: 'dashed' }, label: { formatter: '买区下沿 ' + fmt(ov.buy_lo), position: 'end', color: DN, fontSize: 11, backgroundColor: '#ffffffE0', borderRadius: 3, padding: [2, 4] } });
    if (ov.tp1) ml.push({ yAxis: ov.tp1, lineStyle: { color: UP, type: 'dashed' }, label: { formatter: '止盈 ' + fmt(ov.tp1), position: 'end', color: UP, fontSize: 11, backgroundColor: '#ffffffE0', borderRadius: 3, padding: [2, 4] } });
    if (ov.sl) ml.push({ yAxis: ov.sl, lineStyle: { color: UP, type: 'dashed' }, label: { formatter: '止损 ' + fmt(ov.sl), position: 'end', color: UP, fontSize: 11, backgroundColor: '#ffffffE0', borderRadius: 3, padding: [2, 4] } });
  }
  series[0].markLine = { data: ml, symbol: 'none' };
  const ema = (arr, n) => { const k = 2 / (n + 1); let e = arr[0]; return arr.map((v, i) => { e = i ? v * k + e * (1 - k) : v; return e; }); };
  const cl = kl.map(r => r.close);
  const e12 = ema(cl, 12), e26 = ema(cl, 26);
  const dif = cl.map((_, i) => +(e12[i] - e26[i]).toFixed(3));
  const dea = ema(dif, 9).map(v => +v.toFixed(3));
  const macdBar = dif.map((v, i) => +((v - dea[i]) * 2).toFixed(3));
  series.push({ name: 'MACD', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: macdBar, itemStyle: { color: p => macdBar[p.dataIndex] >= 0 ? UP : DN } });
  series.push({ name: 'DIF', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: dif, symbol: 'none', lineStyle: { width: 1, color: '#1d1d1f' } });
  // DEA 显式深橙（不用亮黄 var(--warn)，浅底看不清；深浅主题都可见）
  series.push({ name: 'DEA', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: dea, symbol: 'none', lineStyle: { width: 1, color: '#d97706' } });
  let cb = 0, cs = 0;
  const loP = Math.min(...kl.map(r => r.low)), hiP = Math.max(...kl.map(r => r.high));
  const pad = (hiP - loP) * 0.05 || 1;
  const tdB = [], tdS = [];
  for (let i = 4; i < kl.length; i++) {
    cb = kl[i].close < kl[i - 4].close ? cb + 1 : 0;
    cs = kl[i].close > kl[i - 4].close ? cs + 1 : 0;
    if (cb === 9) tdB.push([dates[i], kl[i].low - pad * 1.8, 9]);
    if (cs === 9) tdS.push([dates[i], kl[i].high + pad * 1.8, 9]);
  }
  const tdLblB = { show: true, position: 'inside', fontSize: 10, color: '#fff', fontWeight: 700, formatter: () => 'B9' };
  const tdLblS = { show: true, position: 'inside', fontSize: 10, color: '#fff', fontWeight: 700, formatter: () => 'S9' };
  series.push({ name: '九转买', type: 'scatter', xAxisIndex: 0, yAxisIndex: 0, data: tdB, z: 5, symbol: 'rect', symbolSize: 20, itemStyle: { color: UP, borderRadius: 4 }, label: tdLblB });
  series.push({ name: '九转卖', type: 'scatter', xAxisIndex: 0, yAxisIndex: 0, data: tdS, z: 5, symbol: 'rect', symbolSize: 20, itemStyle: { color: DN, borderRadius: 4 }, label: tdLblS });
  // 弹窗在所有内容填充完毕后（函数末尾）才显示，避免图表先出、正文后出的半窗跳变
  if (chart) chart.dispose();
  // 图表高度响应式：手机别占满屏，决策信息才能尽快进入视野
  var isNarrow = window.innerWidth <= 820;
  document.getElementById('chart').style.height = isNarrow ? '380px' : '560px';
  // v3.2.3：有些 Windows/Edge 环境下 Canvas 悬停重绘会让 K 线/MACD 柱消失（无头/部分机器正常），
  // 详情图改用 SVG 渲染，避开 GPU Canvas 合成；tooltip/十字线/dataZoom 仍由 ECharts 统一处理。
  chart = echarts.init(document.getElementById('chart'), null, { renderer: 'svg' });
  const GRID = '#86868b', SPLIT = 'rgba(0,0,0,.06)';
  // 悬停不改任何 series 样式（避免某些环境 emphasis 把 candlestick/bar 画成透明）
  series.forEach(s => { s.emphasis = { disabled: true }; });
  chart.setOption({
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, backgroundColor: '#fff', borderColor: 'rgba(0,0,0,.1)', textStyle: { color: '#1d1d1f', fontSize: 12 }, extraCssText: 'box-shadow:0 12px 32px rgba(0,0,0,.14);border-radius:12px;padding:10px 12px;', formatter: function (ps) { const p = ps.find(x => x.seriesType === 'candlestick') || ps[0]; if (!p) return ''; const i = p.dataIndex, k = kl[i]; if (!k) return ''; const prev = i > 0 ? kl[i - 1].close : k.open; const pct = prev ? ((k.close / prev - 1) * 100).toFixed(2) : '0.00'; const cc = k.close >= prev ? UP : DN; return `<b>${esc(k.date)}</b><br>开: ${k.open.toFixed(2)} 收: <b style="color:${cc}">${k.close.toFixed(2)}</b><br>低: ${k.low.toFixed(2)} 高: ${k.high.toFixed(2)}<br>涨跌幅: <b style="color:${cc}">${pct >= 0 ? '+' : ''}${pct}%</b>`; } },
    // v3.2.3：部分机器 hover 的 emphasis 重绘会把 K/MACD 柱画没；关闭悬停高亮，保留十字线与 tooltip
    axisPointer: { link: [{ xAxisIndex: 'all' }], triggerEmphasis: false },
    // 图例只留主图5项：副图 MACD/DIF/DEA 放图例会在窄屏挤成两行重叠，改用右侧价位标注区同栏说明
    legend: { top: 0, data: ['K', 'MA5', 'MA10', 'MA20', 'MA60'], textStyle: { color: GRID, fontSize: 11 }, itemWidth: 12, itemHeight: 8, itemGap: isNarrow ? 8 : 12 },
    // right 保留 88px 给右侧价位标注（买区/止盈/止损 position:end），不能压太窄否则文字被裁
    grid: [{ left: 44, right: isNarrow ? 88 : 104, top: 26, height: isNarrow ? '52%' : '55%' }, { left: 44, right: isNarrow ? 88 : 104, top: isNarrow ? '66%' : '70%', bottom: isNarrow ? 34 : 62 }],
    xAxis: [
      { type: 'category', gridIndex: 0, data: dates, axisLabel: { show: false }, splitLine: { show: false } },
      { type: 'category', gridIndex: 1, data: dates, axisLabel: { color: GRID, margin: 12 }, splitLine: { show: false } }],
    yAxis: [
      { gridIndex: 0, min: Math.floor(loP - (hiP - loP) * 0.11), max: Math.ceil(hiP + (hiP - loP) * 0.11), axisLabel: { color: GRID }, splitLine: { lineStyle: { color: SPLIT } } },
      { gridIndex: 1, scale: true, name: 'MACD/DIF/DEA', nameTextStyle: { color: GRID, fontSize: 10, align: 'left' }, nameGap: 8, axisLabel: { color: GRID, fontSize: 10 }, splitLine: { lineStyle: { color: SPLIT } }, splitNumber: 3 }],
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1], start: 35, end: 100, moveOnMouseMove: false, zoomOnMouseWheel: true }],
    series });
  setTimeout(() => chart.resize(), 60);
  const zr = chart.getZr(), dom = chart.getDom();
  zr.on('mousedown', () => dom.classList.add('dragc'));
  const back = () => dom.classList.remove('dragc');
  if (window._dragBack) document.removeEventListener('mouseup', window._dragBack);
  window._dragBack = back;
  document.addEventListener('mouseup', back);
  zr.on('globalout', back);
  let dzT = null;
  chart.on('dataZoom', (ev) => {
    const b = (ev.batch && ev.batch[0]) || ev;
    let s0, e0;
    if (b.start !== undefined) { s0 = b.start; e0 = b.end; }
    else { const dz = (chart.getOption().dataZoom || [])[0] || {}; s0 = dz.start != null ? dz.start : 0; e0 = dz.end != null ? dz.end : 100; }
    clearTimeout(dzT);
    dzT = setTimeout(() => {
      if (!kl.length) return;
      const s = Math.floor(kl.length * s0 / 100);
      const e = Math.max(s + 5, Math.ceil(kl.length * e0 / 100));
      const vis = kl.slice(s, e);
      const lo = Math.min(...vis.map(r => r.low)), hi = Math.max(...vis.map(r => r.high));
      const p = (hi - lo) * 0.11 || 1;
      chart.setOption({ yAxis: [{ gridIndex: 0, min: Math.floor(lo - p), max: Math.ceil(hi + p) }, {}] });
    }, 150);
  });
  const f = d.features || {};
  const rat = ov?.rationale || '';
  const basaltTxt = rat.split('[')[0].trim() || '—';
  const mSeg = rat.match(/\[大盘因子([+-]?\d+):\s*([^\]]+)\]/) || rat.match(/大盘([+-]?\d+):\s*([^;\]]+?)\s*(?:;|\]|$)/);
  const iSeg = rat.match(/\[行业因子([+-]?\d+):\s*([^\]]+)\]/) || rat.match(/行业([+-]?\d+):\s*([^;\]]+?)\s*(?:;|\]|$)/);
  const rSeg = rat.match(/\[RS评级(\d+)(?:\(([^)]*)\))?\s*([+-]?\d+)\]/) || rat.match(/RS评级(\d+)\(([^)]*)\)\s*([+-]?\d+)/);
  const oSeg = rat.match(/\[过热降级:?([^\]]+)\]/) || rat.match(/\[过热降级:([^\]]+)\]/);
  const adjChip = v => v > 0 ? `<b class="up">+${v}</b>` : v < 0 ? `<b class="dn">${v}</b>` : `<b style="color:var(--muted)">0</b>`;
  const facRow = (nm, adj, why) => `<tr><th style="width:110px;color:var(--txt);font-weight:500">${esc(nm)}</th><td style="width:48px">${adjChip(adj)}</td><td style="color:var(--muted-2)">${esc(why || '无')}</td></tr>`;
  let facHtml = `<table class="dtable">
    ${facRow('大盘因子', mSeg ? +mSeg[1] : 0, mSeg ? mSeg[2] : '')}
    ${facRow('行业因子', iSeg ? +iSeg[1] : 0, iSeg ? iSeg[2] : '')}
    ${facRow('RS相对强度', rSeg ? +rSeg[3] : (f.rs_adj || 0), rSeg ? (`评级${rSeg[1]}，超额(20/50/120日) ${rSeg[2] || '—'}`) : (f.rs ? `评级${f.rs.rs_rating}（超额 ${f.rs.rs20}/${f.rs.rs50}/${f.rs.rs120}%）` : ''))}
    ${oSeg ? facRow('过热降级', 0, oSeg[1]) : ''}
  </table>
  <div class="info-banner" style="margin-top:12px">⚖️ 赔率/操作：现价赔率 <b>${fmt(ov?.rr_now)}</b> · 回踩赔率 <b>${fmt(ov?.rr_zone)}</b> · 建议 <b style="color:var(--blue)">${esc(plainAction(ov?.action || '—'))}</b></div>`;
  let resHtml = '';
  resHtml = (() => {
    const rs = ov?.resonance || (f && f.resonance) || null;
    if (!rs) return '';
    const miss = (rs.missing || []).map(esc).join('、');
    const over = (rs.over || []).map(esc).join('、');
    const band = ov?.conf_band || (f && f.conf_band) || null;
    const off = ov?.conf_offband === 1;
    return `<div style="margin-top:10px;font-size:13px;color:var(--txt)">
      🎯 量价共振 <b>${num(rs.n_hit)}/${num(rs.total)}</b>${miss ? ` · 缺 <b class="up">${miss}</b>` : ' · 三条全中'}
      ${over ? ` · ⚠ 过热/矛盾：${over}` : ''}
      ${band ? ` · 规则信心档 <b>${num(band[0])}~${num(band[1])}</b>${(ov?.conf_bands || []).length > 1 ? `（或 ${ov.conf_bands.slice(1).map(b => num(b[0]) + '~' + num(b[1])).join('、')}，信号矛盾）` : ''}` : ''}
      ${(() => {
      const pd = ov?.pos_detail || (f && f.pos_detail) || null;
      if (!pd) return '';
      return `<div style="margin-top:4px;font-size:12.5px;color:var(--muted-2)">
          📐 位置维 <b>${fmt(pd.total, 1)}</b>/25 = 距20日高 <b>${fmt(pd.p_hi, 1)}</b>/15（${pd.dist_hi_pct == null ? '—' : fmt(pd.dist_hi_pct, 2) + '%'}）
          + MA20乖离 <b>${fmt(pd.p_dev, 1)}</b>/5（${pd.ma20_dev == null ? '—' : fmt(pd.ma20_dev, 2) + '%'}）
          + 52周位置 <b>${fmt(pd.p_250, 1)}</b>/5（${pd.pos250 == null ? '—' : fmt(pd.pos250 * 100, 0) + '%'}）${(pd.pos60 != null && pd.pos60 >= 0.95 && pd.p_250 === 0) ? ' <span style="color:var(--warn)">（60日位置≥95%，高位不追）</span>' : ''}
          ${pd.p_hi === 0 ? ' · <span style="color:var(--warn)">距20日高已超5%，该项为0</span>' : ''}
          ${pd.p_250 === 0 && pd.pos250 != null && pd.pos250 < 0.30 ? ' · <span style="color:var(--warn)">52周位置<30%（深跌起步）不得分</span>' : ''}
        </div>`;
    })()}
      ${off ? `<b style="color:var(--warn)"> ⚠ 实际信心偏离档位</b>` : ''}
    </div>`;
  })();
  let derHtml = '';
  try {
    const T = _thrCache || {};
    const tFS = num(T.thr_full_score ?? 85), tFC = num(T.thr_full_conf ?? 70), tLS = num(T.thr_light_score ?? 65), tFR = num(T.thr_full_rr ?? 1.4), tLR = num(T.thr_light_rr ?? 0.9);
    const raw = num(ov?.score_raw), conf = num(ov?.confidence), rk = num(ov?.risk), rrn = num(ov?.rr_now), rrz = num(ov?.rr_zone), vw = ov?.basalt_view || '—', mkt = num(ov?.factors?.mkt ?? 0);
    const g = (ok, txt) => `<div class="derow"><span class="mk" style="color:${ok ? 'var(--dn)' : 'var(--up)'}">${ok ? '✓' : '✗'}</span><span>${txt}</span></div>`;
    const _bandHi = (ov?.conf_band && ov.conf_band[1] != null) ? num(ov.conf_band[1]) : null;
    const full = raw >= tFS && vw === '乐观' && conf >= tFC && rk <= 0.55 && rrn >= tFR && mkt > -6 && !(_bandHi != null && _bandHi < 70);
    const light = raw >= tLS && (rrn >= tLR || rrz >= 2.0) && !(_bandHi != null && _bandHi < 40);
    derHtml = `<div class="dsec-h">🎨 四色推导</div>` +
      g(raw >= tLS, `分数闸：原始分 <b>${fmt(raw, 1)}</b> · 轻仓线${tLS} ${raw >= tLS ? '过' : '不过'} / 满仓线${tFS} ${raw >= tFS ? '过' : '不过'}`) +
      g(vw === '乐观', `观点闸：basalt=<b>${esc(vw)}</b>（仅满仓需乐观；轻仓吃分数+赔率）`) +
      g(conf >= tFC, `信心闸：<b>${Math.round(conf)}%</b> ≥${tFC}（仅满仓看）`) +
      g(rk <= 0.55, `风险闸：风险分 <b>${fmt(rk)}</b> ≤0.55（仅满仓看）`) +
      g(rrn >= tFR || rrz >= 2.0, `赔率闸：现价赔率 <b>${fmt(rrn)}</b> ≥${tFR}满仓 / ≥${tLR}轻仓（回踩${fmt(rrz)}≥2.0 也算）`) +
      g(mkt > -6, `大盘闸：大盘因子 <b>${fmt(mkt, 1)}</b> > -6（≤-6 时不给满仓）`) +
      (vw === '悲观' ? `<div style="margin-top:2px;font-size:12.5px;font-weight:700;color:var(--up)">⛔ 悲观覆盖：basalt悲观 → 降为观望（持仓只提示减仓，止损以价格为准）</div>` : '') +
      (ov?.conf_band && num(ov.conf_band[1]) < 70 ? `<div style="margin-top:2px;font-size:12.5px;font-weight:700;color:var(--warn)">🚦 机器档位闸：档位上限 ${num(ov.conf_band[1])} &lt;70 → 不给满仓</div>` : '') +
      (ov?.conf_band && num(ov.conf_band[1]) < 40 ? `<div style="margin-top:2px;font-size:12.5px;font-weight:700;color:var(--up)">🚦 过热/矛盾≥2条 → 最多观望</div>` : '') +
      (oSeg ? `<div style="margin-top:2px;font-size:12.5px;font-weight:700;color:var(--warn)">🔥 过热降级触发：满仓降轻仓</div>` : '') +
      `<div style="margin-top:8px;font-size:15px;font-weight:600">→ 终评：${esc(ov?.level || '—')}${vw === '悲观' ? '（悲观否决覆盖）' : (full && ov?.level === '观望') ? '（满仓闸门已过，但过热/风控降档→观望）' : (full && ov?.level === '轻仓尝试') ? '（满仓路径→过热降为轻仓）' : full ? '（满仓路径）' : light ? '（轻仓路径）' : '（观望路径）'}${ov?.level === '满仓猛干' ? ' · 单票全仓（只买这一支）' : ov?.level === '轻仓尝试' ? ` · 单票半仓（${T.pos_light_pct ?? 50}%）` : (full && ov?.overheat ? ' · 0% 仓位：满足满仓闸门但短期过热，等回踩买区再看' : ' · 建议仓位 0%')}</div>`;
  } catch (e) { derHtml = ''; }
  /* 价量背离 7 因子只读诊断（不进评分/不改档位）。
     性能：divergence 是慢请求，不再阻塞弹窗显示——先渲染占位，弹窗出现后异步填充。 */
  const _buildDivHtml = (dv) => {
    try {
      const dr = dv && ((dv.rows || []).find(x => x.code === code));
      if (!dr) return '';
      const sc = dr.score != null ? num(dr.score) : null;
      let msg, color;
      if (sc == null) { msg = '暂无背离数据'; color = 'var(--muted)'; }
      else if (sc < 40) { msg = '量价配合良好，这波涨得扎实'; color = '#16a34a'; }
      else if (sc < 70) { msg = '量价略有背离，留意但不必紧张'; color = '#ca8a04'; }
      else { msg = '量价背离明显，警惕追高'; color = '#ff3b30'; }
      const pct = sc != null ? Math.max(0, Math.min(100, sc)) : 0;
      return `<div class="dsec-h">🔀 价量背离 <span style="margin-left:6px;font-size:13px;font-weight:600;color:${color}">${msg}</span></div>
        <div style="display:flex;align-items:center;gap:10px;padding:2px 0 6px">
          <div style="flex:1;height:6px;background:var(--line-soft);border-radius:3px;overflow:hidden">
            <div style="width:${pct}%;height:100%;background:${color};border-radius:3px"></div>
          </div>
          <span style="font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums">${sc != null ? fmt(sc, 1) : '—'}</span>
        </div>
        <div class="hint" style="font-size:11px">分越低越健康</div>`;
    } catch (e) { return ''; }
  };
  /* 决策信息前置到图表上方：打开弹窗第一屏就看到档位+关键价位，不必先滚过整张图 */
  document.getElementById('mhead2').innerHTML = `
    <div style="padding:4px 0 10px;border-bottom:1px solid rgba(0,0,0,.08);display:flex;align-items:baseline;gap:14px;flex-wrap:wrap">
      <span style="font-size:22px;font-weight:600">${esc(ov?.level || '—')}</span>
      ${(() => { const s = ov?.session, d = ov?.date, t = ov?.updated_at;
        const tag = s === 'intraday' ? '盘中重筛' : s === 'postmarket' ? '盘后定稿' : '';
        if (!tag) return '';
        const tm = t ? String(t).slice(11, 16) : '';
        return `<span class="chip ${s === 'intraday' ? 'warn' : 'neutral'}" style="font-size:11px" title="${s === 'intraday' ? '此结论为盘中实时因子算出，非收盘定稿' : '此结论为收盘后定稿'}">${tag}${tm ? '·' + tm : ''}</span>`;
      })()}
      <span style="font-size:13px;color:var(--muted-2)">${(ov?.industry && ov.industry.ind && ov.industry.ind !== '未分类') ? '行业 ' + esc(ov.industry.ind) + ' · ' : ''}${(ov?.concepts && ov.concepts.length) ? '概念 ' + esc(ov.concepts.join('/')) + ' · ' : ''}原始分 <b style="font-size:16px">${fmt(ov?.score_raw, 1)}</b> · 综合 <b>${fmt(ov?.score_adj, 1)}</b>${itip('综合分', '综合分 = 原始分 + 大盘/行业/RS/反转因子，只用于排序与展示；满仓/轻仓/观望的定档只看原始分，不吃综合分。')}${ov?.eps_bonus ? ' <span class="hint">（含EPS软加分+1）</span>' : ''}${ov?.revised === 1 ? `<span style="color:var(--warn);font-weight:700"> ⚠已修订(前${fmt(ov.score_prev, 1)})</span>` : ''}${ov?.fallback === 1 ? `<span class="up" style="font-weight:700"> ⚠量化兜底</span>` : ''} · basalt <b>${esc(ov?.basalt_view || '—')}</b> 信心${Math.round(num(ov?.confidence))}% · 风险 ${fmt(ov?.risk)}</span>
    </div>
    <div style="margin-top:8px;font-size:13px;color:var(--txt)">买区 <b>${fmt(ov?.buy_lo)} ~ ${fmt(ov?.buy_hi)}</b> · 止盈 <b class="up">${fmt(ov?.tp1)}</b> / ${fmt(ov?.tp2)} · 止损 <b class="dn">${fmt(ov?.sl)}</b>${ov?.pullback_floor && ov.pullback_floor.entry ? ` · <span title="现价与均线收敛算出的追高上限：超过这个价就别追了；若价格跌破失效价，整个买入计划取消">最高追买 <b style="color:var(--warn)">${fmt(ov.pullback_floor.entry)}</b>${ov.pullback_floor.cancel ? `（跌破 ${fmt(ov.pullback_floor.cancel)} 则计划失效）` : ''}</span>` : ''} · 现价 ${fmt(f.close)}</div>`;
  // 每个文字模块用 <details open> 包裹，可单独下拉收起；K线图在 modal 里常驻不受影响。
  document.getElementById('mdetail').innerHTML = `
    <details class="msec" open><summary>🧠 观点来源 <span style="font-size:12px;font-weight:500;color:var(--muted-2)">${ov?.fallback === 1
      ? `<span style="color:var(--warn)">⚠ 公式兜底</span>（LLM 未产出观点）`
      : `<span style="color:#22c55e">● ${esc(ov?.model || 'LLM')}</span>`}</span></summary>
      <div style="font-size:13px;color:var(--txt);line-height:1.8;padding-top:6px">${basaltTxt.split(/(?<=[。；;])/).map(s => s.trim()).filter(Boolean).map(s => `<div style="margin:2px 0">· ${esc(s)}</div>`).join('')}</div>
      <div id="div-slot"></div>
    </details>
    <details class="msec" open><summary>📊 因子明细</summary><div style="padding-top:6px">${facHtml}</div></details>
    ${(resHtml || derHtml) ? `<details class="msec" open><summary>🎯 量价共振 / 四色推导</summary><div style="padding-top:6px">${resHtml}${derHtml}</div></details>` : ''}
    <details class="msec" open><summary>📐 技术指标</summary>
      <table class="dtable dtable-1col" style="margin-top:6px">
        <tr><th>MA 5/10/20/60</th><td>${fmt(f.ma5)} / ${fmt(f.ma10)} / ${fmt(f.ma20)} / ${fmt(f.ma60)}</td></tr>
        <tr><th>MACD柱</th><td>${fmt(f.macd_hist, 3)}</td></tr>
        <tr><th>RSI12 / RSI6</th><td>${fmt(f.rsi12, 1)} / ${fmt(f.rsi6, 1)}</td></tr>
        <tr><th>量比</th><td>${fmt(f.vol_ratio)}</td></tr>
        <tr><th>20日高低</th><td>${fmt(f.lo20)} ~ ${fmt(f.hi20)}</td></tr>
        <tr><th>60日位置</th><td>${f.pos_in_60d != null ? Math.round(f.pos_in_60d * 100) + '%' : '—'}</td></tr>
        <tr><th>ATR20(N)</th><td>${fmt(f.atr20, 2)}</td></tr>
        <tr><th>52周位置</th><td>${f.pos_in_250d != null ? Math.round(f.pos_in_250d * 100) + '%' : '—'}</td></tr>
        <tr><th>RS评级</th><td>${esc(f.rs ? f.rs.rs_rating : '—')}</td></tr>
        <tr><th>ATR%</th><td>${f.atr_pct != null ? fmt(f.atr_pct, 2) + '%' : '—'}</td></tr>
        <tr><th>量比(不含当日)</th><td>${fmt(f.vol_ratio_prev)}</td></tr>
        <tr><th>MA20乖离</th><td>${f.ma20_dev != null ? (Number(f.ma20_dev) >= 0 ? '+' : '') + fmt(f.ma20_dev, 2) + '%' : '—'}</td></tr>
      </table>
    </details>`;
  // 所有内容（图表+决策信息+正文）已就位，此刻才显示弹窗——一次成型，零半窗跳变
  if (_m) _m.classList.add('on');
  // 弹窗显示后再 resize 一次，确保 echarts 在可见容器里按最终尺寸重绘
  try { if (chart) chart.resize(); } catch (e) { }
  // 价量背离异步补填：不阻塞弹窗/K线秒开。用 code 快照防止快速切票时旧结果串台。
  divergencePromise.then(dv => {
    const slot = document.getElementById('div-slot');
    if (slot) slot.innerHTML = _buildDivHtml(dv);
  }).catch(() => {});
}
function closeModal() { document.getElementById('modal').classList.remove('on'); if (chart) { chart.dispose(); chart = null; } }