// Bilgi Yarışması service worker: uygulama kabuğunu önbelleğe alır.
// API ve WebSocket asla önbelleğe alınmaz (canlı oyun + oturum verisi).
const CACHE = 'bilgi-shell-v3';
const SHELL = ['/', '/icons/icon-192.png', '/icons/icon-512.png', '/manifest.webmanifest'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('bilgi-shell-') && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.startsWith('/api') || url.pathname.startsWith('/ws') || url.pathname === '/healthz') return;
  // Sayfa: önce ağ (her zaman güncel sürüm), ağ yoksa önbellek
  if (req.mode === 'navigate') {
    if (url.pathname !== '/') return;
    e.respondWith(fetch(req).then(r => { if (!r.ok) return r; const cp = r.clone(); caches.open(CACHE).then(c => c.put('/', cp)); return r; })
      .catch(() => caches.match('/')));
    return;
  }
  // Statik dosyalar (?v= sürümlü): önce önbellek, yoksa ağdan alıp sakla
  e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(r => {
    if (r.ok) { const cp = r.clone(); caches.open(CACHE).then(c => c.put(req, cp)); }
    return r;
  })));
});
