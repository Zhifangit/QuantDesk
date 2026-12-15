/* QuantDesk apple boot v4 — 分组侧边栏 + 进仪表盘 */
(function () {
  const nav = document.getElementById('sidenav');
  let grp = '';
  for (const [t, label] of NAV) {
    const g = { dash: '总览', board: '决策', watchpool: '决策', gelh: '行情', auction: '交易', re: '交易', rescreen: '交易', ledger: '数据', dq: '数据', sim: '系统', settings: '系统' }[t];
    if (g !== grp) { grp = g; const d = document.createElement('div'); d.className = 'grp'; d.textContent = g; nav.appendChild(d); }
    const b = document.createElement('button');
    b.dataset.t = t; b.textContent = label; b.onclick = () => go(t);
    nav.appendChild(b);
  }
  /* 日夜主题切换 */
  const apply = th => {
    document.documentElement.dataset.theme = th;
    localStorage.setItem('qd_theme', th);
    // 系统状态栏跟随主题（PWA/移动浏览器沉浸式状态栏）：浅色主题配浅色状态栏，深色配黑
    const tc = document.querySelector('meta[name="theme-color"]');
    // 状态栏色 = 顶栏色(--surface-card-white)：浅色#ffffff / 深色#171717，避免割裂
    if (tc) tc.setAttribute('content', th === 'dark' ? '#171717' : '#ffffff');
    const ab = document.querySelector('meta[name="apple-mobile-web-app-status-bar-style"]');
    if (ab) ab.setAttribute('content', th === 'dark' ? 'black-translucent' : 'default');
    // 通知原生 APK 壳同步状态栏（若桥接存在；纯网页无此对象时静默跳过）
    try { if (window.QuantDeskBridge && window.QuantDeskBridge.setTheme) window.QuantDeskBridge.setTheme(th); } catch (e) { }
    const b = document.getElementById('theme-toggle');
    if (b) b.textContent = th === 'dark' ? '☀️ 日间模式' : '🌙 夜间模式';
  };
  apply(localStorage.getItem('qd_theme') || 'dark');
  const tb = document.createElement('button');
  tb.id = 'theme-toggle'; tb.className = 'theme-toggle';
  tb.textContent = (localStorage.getItem('qd_theme') || 'dark') === 'dark' ? '☀️ 日间模式' : '🌙 夜间模式';
  tb.onclick = () => apply(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  nav.appendChild(tb);
  go('dash');
})();