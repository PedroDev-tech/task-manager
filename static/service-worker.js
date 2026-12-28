const CACHE_NAME = 'task-manager-shell-v8';
const SHELL = [
  '/',
  '/tasks',
  '/static/style.css?v=55',
  '/static/css/tokens.css?v=55',
  '/static/css/base.css?v=55',
  '/static/css/layout.css?v=55',
  '/static/css/components.css?v=55',
  '/static/css/pages.css?v=55',
  '/static/css/responsive.css?v=55',
  '/static/task-manager-logo.png?v=31',
  '/static/manifest.webmanifest',
  '/static/fonts/manrope-latin.woff2',
  '/static/fonts/manrope-latin-ext.woff2'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL.map((u) => new Request(u, { cache: 'reload' })))).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Navigation: network-first, fallback to cached shell/home
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => {});
        return res;
      }).catch(() => caches.match(req).then((r) => r || caches.match('/tasks') || caches.match('/')))
    );
    return;
  }

  // Static/assets: cache-first
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(
      caches.match(req).then((cached) => cached || fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => {});
        return res;
      }))
    );
  }
});
