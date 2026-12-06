// App-shell service worker: /site opens with no network. API calls, the live socket and SSE are never cached
// (entries recorded offline go to IndexedDB and are uploaded by the page when the network returns).
const CACHE = 'munshi-shell-v1'
const SHELL = ['/', '/site', '/manifest.webmanifest', '/favicon.svg', '/icons/icon-192.png', '/icons/icon-512.png',
  '/worklets/capture.js', '/worklets/playback.js']

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()))
})

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()))
})

self.addEventListener('fetch', (e) => {
  const req = e.request
  const url = new URL(req.url)
  if (req.method !== 'GET' || url.origin !== location.origin) return
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/ws/')) return // always live data
  if (req.mode === 'navigate') {
    // network first so a new deploy shows up; the cached shell when offline
    e.respondWith(fetch(req).then((r) => { const c = r.clone(); caches.open(CACHE).then((x) => x.put('/', c)); return r })
      .catch(() => caches.match('/').then((r) => r || caches.match('/site'))))
    return
  }
  if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/') || url.pathname.startsWith('/worklets/')) {
    // hashed build assets: cache first, fill on first use
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((r) => {
      if (r.ok) { const c = r.clone(); caches.open(CACHE).then((x) => x.put(req, c)) }
      return r
    })))
  }
})
