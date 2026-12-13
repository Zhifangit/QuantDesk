/* QuantDesk apple dq v6 — 范式：健康度KPI + 问题清单表 */
PAGES.dq = async function (app) {
  app.innerHTML = '<div class="loading">⏳ 加载中...</div>';
  let d; try { d = await api('/api/dataquality'); } catch (e) { app.innerHTML = `<div class="alert-banner">加载失败：${esc((e && e.message) || e)} <button class="btn sm ghost" onclick="go('dq')">重试</button></div>`; return; }
  const items = Array.isArray(d) ? d : (d.items || []);
  const score = Number(d.score) || 0;
  const bad = items.filter(x => x && x.level && x.level !== 'ok');
  let html = `<div style="margin-bottom:24px"><h1 style="font-size:var(--text-heading);font-weight:600;letter-spacing:-.015em;margin:0">数据质量</h1><p class="hint" style="margin:6px 0 0">${items.length}项检查 · ${bad.length}项异常 <button class="btn sm ghost" onclick="go('dq')">🔄 重跑体检</button></p></div>`;
  html += `<div class="kpi-row">` + kpi('健康度', `${Math.round(score)}/100`, bad.length ? `${bad.length}项` : '正常', '') + `</div>`;
  html += sec('检查清单', '', tbl([
    { k: 't', label: '项目' }, { k: 'lv', label: '级别', cls: 'gl' }, { k: 'msg', label: '说明' }
  ], items.map(x => {
    const lv = x.level || 'ok';
    // 级别用中文+符号，比裸英文 "ok" 更直观；配色走 good/warn/lv-stop 三个已校正的类
    const badge = lv === 'ok' ? `<span class="chip good">✓ 正常</span>`
      : lv === 'warn' ? `<span class="chip warn">! 告警</span>`
        : `<span class="chip lv-stop">✕ 异常</span>`;
    return { t: esc(x.title || x.name || ''), lv: badge, msg: esc(x.msg || x.body || '') };
  })));
  app.innerHTML = html;
};