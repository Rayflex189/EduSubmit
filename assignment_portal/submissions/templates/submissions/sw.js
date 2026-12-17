const CACHE_NAME = 'edusubmit-cache-v3';
const ASSETS = [
  '/static/submissions/logo.svg',
  '/manifest.json'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', event => {
  // Never intercept POST/PUT/DELETE
  if (event.request.method !== 'GET') return;

  const url = new URL(event.request.url);

  // Never cache dynamic pages (login, dashboards, admin, api)
  if (
    url.pathname === '/login/' ||
    url.pathname === '/register/' ||
    url.pathname.startsWith('/admin/') ||
    url.pathname.startsWith('/api/') ||
    url.pathname.startsWith('/student/') ||
    url.pathname.startsWith('/lecturer/')
  ) {
    return; // let browser fetch fresh from Django
  }

  // Cache-first only for static assets
  event.respondWith(
    caches.match(event.request).then(cached => {
      return cached || fetch(event.request);
    })
  );
});