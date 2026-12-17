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
      const tLS = num(T2.thr_light_score ?? 15), tLR = num(T2.thr_light_rr ?? 0.25);
      ov.level = (num(f.score_raw) >= tLS && ((f.zones && num(f.zones.rr_now)) >= tLR || (f.zones && num(f.zones.rr_zone)) >= 0.35)) ? '轻仓尝试' : '观望';
    } catch (e) { ov.level = '观望'; }
  }
  const nm = (ov?.name && ov.name.trim()) ? ov.name : ((pick?.name && pick.name.trim()) ? pick.name : code);
  document.getElementById('mtitle').innerHTML =
    `<span style="font-size:24px;font-weight:600;letter-spacing:-.015em">${esc(nm)} <span style="font-size:13px;color:var(--muted);font-weight:400">${esc(code)}</span></span> ${lvChip(ov?.level)}`;
  const kl = d.kline || [];
  const dates = kl.map(r => r.date);
  const ohlc = kl.map(r => [r.open, r.close, r.low, r.high]);
  const ma = (n) => kl.map((r, i) => { if (i < n - 1) return null; let s = 0; for (let j = i - n + 1; j <= i; j++) s += kl[j].close; return +(s / n).toFixed(2); });
  const UP = '#ff3b30', DN = '#34c759';
  const series = [{ name: 'K', type: 'candlestick', data: ohlc, itemStyle: { color: UP, color0: DN, borderColor: UP, borderColor0: DN } }];
  [[5, 'var(--warn)'], [10, '#0071e3'], [20, '#0071e3'], [60, 'var(--muted)']].forEach(([n, c]) =>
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
  series.push({ name: 'DEA', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: dea, symbol: 'none', lineStyle: { width: 1, color: 'var(--warn)' } });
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
  chart = echarts.init(document.getElementById('chart'));
  const GRID = '#86868b', SPLIT = 'rgba(0,0,0,.06)';
  chart.setOption({
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, backgroundColor: '#fff', borderColor: 'rgba(0,0,0,.1)', textStyle: { color: '#1d1d1f', fontSize: 12 }, extraCssText: 'box-shadow:0 12px 32px rgba(0,0,0,.14);border-radius:12px;padding:10px 12px;', formatter: function (ps) { const p = ps.find(x => x.seriesType === 'candlestick') || ps[0]; if (!p) return ''; const i = p.dataIndex, k = kl[i]; if (!k) return ''; const prev = i > 0 ? kl[i - 1].close : k.open; const pct = prev ? ((k.close / prev - 1) * 100).toFixed(2) : '0.00'; const cc = k.close >= prev ? UP : DN; return `<b>${esc(k.date)}</b><br>开: ${k.open.toFixed(2)} 收: <b style="color:${cc}">${k.close.toFixed(2)}</b><br>低: ${k.low.toFixed(2)} 高: ${k.high.toFixed(2)}<br>涨跌幅: <b style="color:${cc}">${pct >= 0 ? '+' : ''}${pct}%</b>`; } },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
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
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1], start: 35, end: 100 },
    { type: 'slider', xAxisIndex: [0, 1], bottom: 2, height: 18, start: 35, end: 100, dataBackground: { lineStyle: { color: 'rgba(0,0,0,.15)' }, areaStyle: { color: 'rgba(0,0,0,.04)' } }, selectedDataBackground: { lineStyle: { color: '#0071e3' }, areaStyle: { color: 'rgba(0,113,227,.08)' } }, textStyle: { color: GRID, fontSize: 10 } }],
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
    else { const dz = chart.getOption().dataZoom.find(z => z.type === 'slider'); s0 = dz.start; e0 = dz.end; }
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
  const facRow = (nm, adj, why) => `<tr><th style="width:110px;color:var(--txt);font-weight:500">${esc(nm)}</th><td style="width:48px">${adjChip(adj)}</td><td style="color:var(--muted-2)">${esc(why || "无")}</td></tr>`;
  let facHtml = `<table class="dtable">
    ${facRow("大盘因子", mSeg ? +mSeg[1] : 0, mSeg ? mSeg[2] : "")}
    ${facRow("行业因子", iSeg ? +iSeg[1] : 0, iSeg ? iSeg[2] : "")}
    ${facRow("RS相对强度", rSeg ? +rSeg[3] : (f.rs_adj || 0), rSeg ? (`评级${rSeg[1]}，超额(20/50/120日) ${rSeg[2] || "—"}`) : (f.rs ? `评级${f.rs.rs_rating}（超额 ${f.rs.rs20}/${f.rs.rs50}/${f.rs.rs120}%）` : ""))}
  </table>`;
  // v4.1：反转四维评分（v4.0 前端未改，只显示旧“辅助因子”；这里把当前引擎的评分明细补回）
  let dimHtml = "";
  {
    const sd = ov?.score_detail || (f && f.score_detail) || null;
    if (sd) {
      const r6 = num(f.rsi6 ?? 50), vr = num(f.vol_ratio ?? 1), pos = num(f.pos_in_60d ?? 0.5);
      const q = Math.max(0, Math.min(1, (35 - r6) / 35));
      const dev60 = (f.close && f.ma60) ? ((f.ma60 - f.close) / f.close * 100) : null;
      dimHtml = `<div class="dsec-h">🧭 反转四维评分 <span class="hint" style="font-weight:400">（引擎 v4.1；合计 score_raw）</span></div>
        <table class="dtable">
          <tr><th style="width:110px">超跌趋势</th><td style="width:70px"><b>${fmt(sd.trend, 1)}</b> / 15</td><td>25×√q×0.6；q=(35−RSI6)/35=${fmt(q, 2)}；RSI6=${fmt(r6, 1)}，越超卖越高</td></tr>
          <tr><th>超卖动能</th><td><b>${fmt(sd.momentum, 1)}</b> / 25</td><td>25×q；RSI6 越低越高（当前 ${fmt(r6, 1)}）</td></tr>
          <tr><th>缩量量能</th><td><b>${fmt(sd.volume, 1)}</b> / 25</td><td>12×clip((3−量比)/2.7,0,1)+12.5×q；量比=${fmt(vr, 2)}，缩量/超卖越高</td></tr>
          <tr><th>低位位置</th><td><b>${fmt(sd.position, 1)}</b> / 25</td><td>深度超跌 p_hi/15（MA60−close=${dev60 == null ? "—" : fmt(dev60, 1) + "%"}）+ MA20下方乖离 p_dev/5 + 60日位置低位 p_250/5（pos60=${fmt(pos * 100, 0)}%）；仓位与乖离按 q 放大</td></tr>
        </table>
        <div class="hint" style="font-size:11.5px;margin:4px 0 8px">四维满分 100；v4.1 只改出场/仓位（止损 3.5N、止盈 close+6N），评分口径与 v4.0 相同。综合分 = 原始分 + 大盘/行业/RS 等辅助因子，只用于排序展示，不定档。</div>`;
    }
  }
  const resHtml = `<div class="info-banner" style="margin-top:12px">⚖️ 赔率/操作：现价赔率 <b>${fmt(ov?.rr_now)}</b> · 回踩赔率 <b>${fmt(ov?.rr_zone)}</b> · 建议 <b style="color:var(--blue)">${esc(plainAction(ov?.action || "—"))}</b></div>
  ${(() => {
    const rs = ov?.resonance || (f && f.resonance) || null;
    if (!rs) return "";
    const miss = (rs.missing || []).map(esc).join("、");
    const over = (rs.over || []).map(esc).join("、");
    const band = ov?.conf_band || (f && f.conf_band) || null;
    const off = ov?.conf_offband === 1;
    return `<div style="margin-top:10px;font-size:13px;color:var(--txt)">
      🎯 反转共振 <b>${num(rs.n_hit)}/${num(rs.total)}</b>${miss ? ` · 缺 <b class="up">${miss}</b>` : " · 三条全中"}
      ${over ? ` · ⚠ 风险/环境项：${over}` : ""}
      ${band ? ` · 规则信心档 <b>${num(band[0])}~${num(band[1])}</b>${(ov?.conf_bands || []).length > 1 ? `（或 ${ov.conf_bands.slice(1).map(b => num(b[0]) + "~" + num(b[1])).join("、")}，信号矛盾）` : ""}` : ""}
      ${(() => {
        const pd = ov?.pos_detail || (f && f.pos_detail) || null;
        if (!pd) return "";
        const dev60 = (f.close && f.ma60) ? ((f.ma60 - f.close) / f.close * 100) : null;
        return `<div style="margin-top:4px;font-size:12.5px;color:var(--muted-2)">
          📐 低位位置维 <b>${fmt(pd.total, 1)}</b>/25 = 深度超跌 <b>${fmt(pd.p_hi, 1)}</b>/15（MA60−close ${dev60 == null ? "—" : fmt(dev60, 2) + "%"}）
          + MA20下方乖离 <b>${fmt(pd.p_dev, 1)}</b>/5（${pd.ma20_dev == null ? "—" : fmt(pd.ma20_dev, 2) + "%"}）
          + 60日位置低位 <b>${fmt(pd.p_250, 1)}</b>/5（pos60 ${pd.pos60 == null ? "—" : fmt(pd.pos60 * 100, 1) + "%"}）
          ${pd.p_hi === 0 ? " · ⚠ MA60 未高于现价，深度超跌项为 0" : ""}
          ${pd.p_250 === 0 && pd.pos60 != null ? " · ⚠ 60日位置≥85%，低位项为 0" : ""}
        </div>`;
      })()}
      ${off ? `<b style="color:var(--warn)"> ⚠ 实际信心偏离档位</b>` : ""}
    </div>`;
  })()}`;
  let derHtml = "";
  try {
    const T = _thrCache || {};
    const tFS = num(T.thr_full_score ?? 25), tFC = num(T.thr_full_conf ?? 70), tLS = num(T.thr_light_score ?? 15), tFR = num(T.thr_full_rr ?? 0.30), tLR = num(T.thr_light_rr ?? 0.25);
    const tT = num(T.regime_temp_min ?? 55), tZ = num(T.regime_zbr_min ?? 23.9);
    const raw = num(ov?.score_raw), conf = num(ov?.confidence), rk = num(ov?.risk), rrn = num(ov?.rr_now), rrz = num(ov?.rr_zone), vw = ov?.basalt_view || "—", mkt = num(ov?.factors?.mkt ?? 0);
    const mt = (f.market_temp != null ? num(f.market_temp) : null), zb = (f.zbr != null ? num(f.zbr) : null);
    const regimeOk = mt != null && zb != null && mt >= tT && zb >= tZ;
    const riskOver = (ov?.resonance?.over || []).length;
    const overheat = ov?.overheat === 1 || riskOver > 0;
    const _bandHi = (ov?.conf_band && ov.conf_band[1] != null) ? num(ov.conf_band[1]) : null;
    const g = (ok, txt) => `<div class="derow"><span class="mk" style="color:${ok ? "var(--dn)" : "var(--up)"}">${ok ? "✓" : "✗"}</span><span>${txt}</span></div>`;
    const full = raw >= tFS && vw === "乐观" && conf >= tFC && rk <= 0.55 && rrn >= tFR && mkt > -6 && (_bandHi == null || _bandHi >= 85) && !overheat && regimeOk;
    const light = raw >= tLS && (rrn >= tLR || rrz >= 0.35) && (_bandHi == null || _bandHi >= 40) && vw !== "悲观" && !overheat && regimeOk;
    derHtml = `<div class="dsec-h">🎨 四色推导（v4.1 口径）</div>` +
      g(raw >= tLS, `分数闸：原始分 <b>${fmt(raw, 1)}</b> · 轻仓线${tLS} ${raw >= tLS ? "过" : "不过"} / 满仓线${tFS} ${raw >= tFS ? "过" : "不过"}`) +
      g(vw === "乐观" || (vw !== "悲观" && raw >= tLS), `观点闸：basalt=<b>${esc(vw)}</b>（满仓需乐观；轻仓不吃悲观）`) +
      g(conf >= tFC, `信心闸：<b>${Math.round(conf)}%</b> ≥${tFC}（仅满仓看）`) +
      g(rk <= 0.55, `风险闸：风险分 <b>${fmt(rk)}</b> ≤0.55（仅满仓看）`) +
      g(rrn >= tFR || rrz >= 0.35, `赔率闸：现价赔率 <b>${fmt(rrn)}</b> ≥${tFR}满仓 / ≥${tLR}轻仓（回踩${fmt(rrz)}≥0.35 也算）`) +
      g(mkt > -6, `大盘闸：大盘因子 <b>${fmt(mkt, 1)}</b> > -6（≤-6 时不给满仓）`) +
      g(regimeOk, `regime闸：温度 <b>${mt == null ? "—" : fmt(mt, 1)}</b> ≥${tT} 且 炸板率 <b>${zb == null ? "—" : fmt(zb, 2)}</b> ≥${tZ}`) +
      g(!overheat, `风险/环境项：<b>${overheat ? (ov?.resonance?.over || []).map(esc).join("、") : "无"}</b>（命中任一 → 不给满仓/轻仓）`) +
      g(_bandHi == null || _bandHi >= 85, `机器档位：<b>${ov?.conf_band ? num(ov.conf_band[0]) + "~" + num(ov.conf_band[1]) : "—"}</b>（满仓需上限≥85；轻仓需下限≥40）`) +
      `<div style="margin-top:8px;font-size:15px;font-weight:600">→ 终评：${esc(ov?.level || "—")}${full && ov?.level === "观望" ? "（满仓闸门已过，但被风控/环境降档→观望）" : full ? "（满仓档路径）" : light ? "（轻仓档路径）" : "（观望路径）"}${ov?.level === "满仓猛干" ? ` · 单票 ${T.pos_full_pct ?? 30}% 仓位` : ov?.level === "轻仓尝试" ? ` · 单票 ${T.pos_light_pct ?? 15}% 仓位` : " · 建议仓位 0%"}</div>`;
  } catch (e) { derHtml = ""; }
  /* 价量背离 7 因子只读诊断（不进评分/不改档位）。失败静默，不影响详情主体。 */
  /* 价量背离诊断：慢请求，改为弹窗显示后异步填充，不阻塞 K线秒开。 */
  const _buildDivHtml = (dv) => {
    try {
      const dr = dv && ((dv.rows || []).find(x => x.code === code));
      if (!dr) return '';
      const lvCls = dr.level === '强背离' ? 'bad' : (dr.level === '中等背离' ? 'warn' : 'neutral');
      const facRows = Object.keys(dr.factors || {}).map(k => {
        const raw = dr.factors[k], rk = dr.ranks[k];
        return `<tr><th>${esc(k)}</th><td>${raw == null ? '—' : esc(raw)}</td><td>${rk == null ? '—' : fmt(rk, 0) + '分位'}</td></tr>`;
      }).join('');
      return `<div class="dsec-h">🔀 价量背离诊断 <span class="chip ${lvCls}" style="margin-left:6px">${esc(dr.level)} ${dr.score != null ? fmt(dr.score, 1) : '—'}</span></div>
        <div class="hint" style="font-size:12px;line-height:1.6;margin-bottom:8px">基准 ${esc(dv.date || '')} · ${esc(dv.universe || 0)} 只标的集内相对分位（华泰价量背离 7 因子，VWAP 用真实成交额）。<b>只读诊断，不参与打分/档位；得分高=价量背离强，仅提示关注，不含买卖方向。</b>${Object.values(dr.ranks || {}).some(v => v == null) ? '<br><span style="color:var(--muted-2)">个别因子显示「—」：该股与集内其余票在对应窗口相关性不足（样本内 rank 退化），综合分按其余有效因子计算。</span>' : ''}</div>
        <table class="dtable"><tr><th>因子</th><th>原始值</th><th>集内分位</th></tr>${facRows}</table>
        <details class="disclose" style="margin-top:6px"><summary>因子口径（7 条）</summary><div style="font-size:11.5px;color:var(--muted-2);line-height:1.7;padding:0 12px 8px;word-break:break-word">${Object.entries((dv.factor_desc || {})).map(([k, v]) => '<div>' + esc(k) + ' ' + esc(v) + '</div>').join('')}</div></details>`;
    } catch (e) { return ''; }
  };
  /* 决策信息前置到图表上方：打开弹窗第一屏就看到档位+关键价位，不必先滚过整张图 */
  document.getElementById('mhead2').innerHTML = `
    <div style="padding:4px 0 10px;border-bottom:1px solid rgba(0,0,0,.08);display:flex;align-items:baseline;gap:14px;flex-wrap:wrap">
      <span style="font-size:22px;font-weight:600">${esc(ov?.level || '—')}</span>
      ${(() => { const s = ov?.session, t = ov?.updated_at;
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
      <div style="font-size:13px;color:var(--txt);line-height:1.7;padding-top:6px">${esc(basaltTxt)}</div>
      ${resHtml}
      <div id="div-slot"></div>
    </details>
    <details class="msec" open><summary>🔧 辅助因子（大盘/行业/RS · 仅排序展示）</summary><div style="padding-top:6px">${facHtml}${dimHtml}${derHtml}</div></details>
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
  // 价量背离异步补填：不阻塞弹窗/K线秒开。
  divergencePromise.then(dv => {
    const slot = document.getElementById('div-slot');
    if (slot) slot.innerHTML = _buildDivHtml(dv);
  }).catch(() => {});
}
function closeModal() { document.getElementById('modal').classList.remove('on'); if (chart) { chart.dispose(); chart = null; } }