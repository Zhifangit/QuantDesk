/* QuantDesk apple dq v6 — 范式：健康度KPI + 问题清单表 */
PAGES.dq = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let d; try { d = await api('/api/dataquality'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('dq')">重试</button></div>`; return; }
  const items = Array.isArray(d) ? d : (d.items || []);
  const score = items.reduce((x, y) => x + (Number(y && y.score) || 0), 0);
  const bad = items.filter(x => x && x.level && x.level !== 'ok');
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">数据质量</h1><p class="hint" style="margin:6px 0 0">${items.length}项检查 · ${bad.length}项异常 <button class="btn sm ghost" onclick="go('dq')">🔄 重跑体检</button></p></div>`;
  html += `<div class="kpi-row">` + kpi('健康度', `${Math.round(score)}/100`, bad.length ? `${bad.length}项` : '正常', '') + `</div>`;
  html += sec('检查清单', '', tbl([
    { k: 't', label: '项目' }, { k: 'lv', label: '级别' }, { k: 'msg', label: '说明' }
  ], items.map(x => ({ t: esc(x.title || x.name || ''), lv: `<span class="chip ${x.level === 'ok' ? 'good' : x.level === 'warn' ? 'warn' : 'lv-stop'}">${esc(x.level)}</span>`, msg: esc(x.msg || x.body || '') }))));
  app.innerHTML = html;
};