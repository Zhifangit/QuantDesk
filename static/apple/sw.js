/* QuantDesk PWA Service Worker
 * 策略：
 *  - 导航(document)：network-first，离线回退缓存外壳
 *  - /api/ GET：network-first，离线回退最近一次成功响应（快照）
 *  - /static/ 与图标/manifest：stale-while-revalidate
 *  - 写操作(POST/PUT/DELETE)：永不缓存，直接透传
 * 说明：网关靠 cookie 鉴权，SW 内 fetch 同源自动带 cookie；不依赖 sharecode。
 */
const SHELL_CACHE = 'qd-shell-v5';
const API_CACHE = 'qd-api-v1';
const STATIC_CACHE = 'qd-static-v27';
const SHELL_URLS = [
  '/',
  '/static/apple/style.css',
  '/static/apple/core.js',
  '/static/apple/dash.js',
  '/static/apple/board.js',
  '/static/apple/watchpool.js',
  '/static/apple/gelh.js',
  '/static/apple/auction.js',
  '/static/apple/reassess.js',
  '/static/apple/ledger.js',
  '/static/apple/dq.js',
  '/static/apple/sim.js',
  '/static/apple/settings.js',
  '/static/apple/detail.js',
  '/static/apple/boot.js',
  '/static/apple/zoom.js',
  '/static/echarts.min.js',
  '/static/apple/manifest.webmanifest',
  '/static/apple/icon-192.png',
  '/static/apple/icon-512.png'
];

self.addEventListener('install', (e) => {
  e.waitUntil((async () => {
    const c = await caches.open(SHELL_CACHE);
    // 单个失败不影响整体安装（如某些资源暂时 404）
    await Promise.all(SHELL_URLS.map((u) => c.add(u).catch(() => null)));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    const keep = new Set([SHELL_CACHE, API_CACHE, STATIC_CACHE]);
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => !keep.has(k)).map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

function isApi(url) {
  return url.pathname.startsWith('/api/');
}

async function networkFirst(req, cacheName) {
  const c = await caches.open(cacheName);
  try {
    const r = await fetch(req);
    if (r && r.ok) c.put(req, r.clone()).catch(() => null);
    return r;
  } catch (err) {
    const hit = await c.match(req);
    if (hit) return hit;
    // 无缓存：给 GET 一个明确的离线 JSON，前端 api() 能读到 msg
    return new Response(JSON.stringify({ msg: '离线且无缓存数据' }), {
      status: 503,
      headers: { 'Content-Type': 'application/json' }
    });
  }
}

async function staleWhileRevalidate(req, cacheName) {
  const c = await caches.open(cacheName);
  const hit = await c.match(req);
  const net = fetch(req).then((r) => {
    if (r && r.ok) c.put(req, r.clone()).catch(() => null);
    return r;
  }).catch(() => null);
  if (hit) return hit;
  return (await net) || new Response('', { status: 503 });
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return; // 写操作不缓存
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return; // 跨域（CDN echarts）不管

  // 导航：network-first，回退外壳
  if (req.mode === 'navigate') {
    e.respondWith(networkFirst(req, SHELL_CACHE));
    return;
  }
  // API：network-first + 快照兜底
  if (isApi(url)) {
    e.respondWith(networkFirst(req, API_CACHE));
    return;
  }
  // 静态资源：stale-while-revalidate
  e.respondWith(staleWhileRevalidate(req, STATIC_CACHE));
});

self.addEventListener('message', (e) => {
  if (e.data === 'SKIP_WAITING') self.skipWaiting();
});
