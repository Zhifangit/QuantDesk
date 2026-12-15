/* QuantDesk — 双指缩放（pinch zoom）
 *
 * 为什么不用浏览器原生缩放：微信/各 App 内嵌 WebView 普遍把 user-scalable 关掉，
 * meta 里写 maximum-scale=5 也无效。这里由页面自己接管：
 *   - 两指距离变化 → 改 .layout 的 CSS zoom（重排渲染，文字仍清晰）
 *   - 缩放围绕视口中心，手指下的内容不会跑
 *   - 结果存 localStorage，下次打开保持
 *   - 桌面 Ctrl+滚轮 同效；右下角浮层按钮兜底（无双指手势的环境也能用）
 */
(function () {
  var KEY = 'qd_zoom';
  var MIN = 0.7, MAX = 2.2, STEP = 1.12;
  var el = null;
  var z = parseFloat(localStorage.getItem(KEY) || '1');
  if (!isFinite(z) || z < MIN || z > MAX) z = 1;

  function layout() {
    if (!el) el = document.querySelector('.layout');
    return el;
  }
  function clamp(v) { return Math.min(MAX, Math.max(MIN, Math.round(v * 1000) / 1000)); }

  function paint() {
    var box = layout();
    if (!box) return;
    box.style.zoom = z;                 // Chrome/Edge/Safari 15.4+/Android WebView
    box.style.setProperty('--qd-zoom', z);
    document.documentElement.setAttribute('data-zoom', z.toFixed(2));
    var lab = document.getElementById('zoomlabel');
    if (lab) lab.textContent = Math.round(z * 100) + '%';
  }

  /* 围绕视口中心缩放：先换算中心点对应的文档坐标，缩放后再滚回去 */
  function apply(v, anchor) {
    var before = z;
    var next = clamp(v);
    if (Math.abs(next - before) < 0.001) return;
    flashBar();
    if (anchor && window.scrollY > 0) {
      var cx = window.innerWidth / 2, cy = window.innerHeight / 2;
      var dx = (window.scrollX + cx) / before;
      var dy = (window.scrollY + cy) / before;
      z = next;
      paint();
      window.scrollTo(dx * z - cx, dy * z - cy);
    } else {
      z = next;
      paint();
    }
    try { localStorage.setItem(KEY, String(z)); } catch (e) {}
    /* 让 ECharts 之类按新尺寸重绘，避免放大后发虚 */
    if (typeof window.dispatchEvent === 'function') {
      try { window.dispatchEvent(new Event('resize')); } catch (e) {}
    }
  }

  /* 浮层默认隐藏：仅缩放动作时短暂浮现，避免常驻右下角影响观感 */
  var barTimer = null;
  function flashBar() {
    var bar = document.getElementById('zoombar');
    if (!bar) return;
    bar.hidden = false;
    if (barTimer) clearTimeout(barTimer);
    barTimer = setTimeout(function () { bar.hidden = true; }, 1800);
  }

  var d0 = 0, z0 = 1;
  function spread(t) {
    var a = t[0], b = t[1];
    return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
  }

  document.addEventListener('touchstart', function (e) {
    if (e.touches.length === 2) { d0 = spread(e.touches); z0 = z; }
  }, { passive: true });

  document.addEventListener('touchmove', function (e) {
    if (e.touches.length === 2 && d0 > 0) {
      e.preventDefault();                       // 接管手势，不让页面跟着原生滚动
      apply(z0 * (spread(e.touches) / d0), false);
    }
  }, { passive: false });

  document.addEventListener('touchend', function (e) {
    if (e.touches.length < 2 && d0 > 0) {
      d0 = 0;
      apply(z, true);                            // 收尾时按中心点校正一次滚动
    }
  }, { passive: true });

  /* 桌面：Ctrl/⌘ + 滚轮 */
  window.addEventListener('wheel', function (e) {
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    apply(z * (e.deltaY < 0 ? 1.08 : 1 / 1.08), true);
  }, { passive: false });

  window.qdZoom = {
    in: function () { apply(z * STEP, true); },
    out: function () { apply(z / STEP, true); },
    reset: function () { apply(1, true); },
    get: function () { return z; }
  };

  function boot() {
    paint();
    /* 浮层默认隐藏（index.html 里 hidden），不再因触屏常驻；缩放时由 flashBar 短暂显示 */
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
