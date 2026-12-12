// App-shell service worker: /site opens with no network. API calls, the live socket and SSE are never cached
// (entries recorded offline go to IndexedDB and are uploaded by the page when the network returns).
const CACHE = 'munshi-shell-v4'
const SHELL = ['/', '/site', '/manifest.webmanifest', '/favicon.svg', '/icons/icon-192.png', '/icons/icon-512.png',
  '/worklets/capture.js', '/worklets/playback.js']

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()))
})

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()))
})

/** Network first; keep a copy only of a good response (a cold-start 5xx must never become the offline shell). */
function networkFirst(req, key) {
  return fetch(req).then((r) => {
    if (r.ok) { const c = r.clone(); caches.open(CACHE).then((x) => x.put(key || req, c)) }
    return r
  }).catch(() => caches.match(key || req).then((hit) => hit || (key === '/' ? caches.match('/site') : undefined))
    .then((hit) => hit || Response.error()))
}

self.addEventListener('fetch', (e) => {
  const req = e.request
  const url = new URL(req.url)
  if (req.method !== 'GET' || url.origin !== location.origin) return
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/ws/')) return // always live data
  if (req.mode === 'navigate') { e.respondWith(networkFirst(req, '/')); return } // a new deploy shows up at once
  // worklets have stable names (not content-hashed): network first, or a fix never reaches returning devices
  if (url.pathname.startsWith('/worklets/')) { e.respondWith(networkFirst(req)); return }
  if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/')) {
    // hashed build assets: cache first, fill on first use
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((r) => {
      if (r.ok) { const c = r.clone(); caches.open(CACHE).then((x) => x.put(req, c)) }
      return r
    })))
  }
})

// ---- Web Push: approval alerts reach the PM with the tab closed or the phone locked
self.addEventListener('push', (e) => {
  let d = {}
  try { d = e.data ? e.data.json() : {} } catch { d = { title: 'AI Munshi', body: e.data ? e.data.text() : '' } }
  e.waitUntil(self.registration.showNotification(d.title || 'AI Munshi', {
    body: d.body || '', icon: '/icons/icon-192.png', badge: '/icons/icon-192.png',
    tag: d.approval_id ? `approval-${d.approval_id}` : undefined, renotify: true, requireInteraction: true,
    data: { url: d.url || '/pm' },
  }))
})

self.addEventListener('notificationclick', (e) => {
  e.notification.close()
  const url = (e.notification.data && e.notification.data.url) || '/pm'
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((wins) => {
    for (const w of wins) if (new URL(w.url).pathname.startsWith('/pm') && 'focus' in w) { w.navigate(url); return w.focus() }
    return self.clients.openWindow(url)
  }))
})
