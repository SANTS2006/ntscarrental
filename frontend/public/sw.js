/* Service worker: makes the site installable, keeps the app's own files for fast starts, and shows a friendly page
   when there is no connection. It never keeps API answers, sign-in data or personal pages. */
const VERSION = 'v1'
const SHELL = `ntscarrental-shell-${VERSION}`
const FILES = `ntscarrental-files-${VERSION}`

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.addAll(['/offline.html', '/logo-160.webp', '/icon-192.png'])).then(() => self.skipWaiting()))
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL && k !== FILES).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  )
})

const NEVER = /^\/(api|ws|admin|static)\//

self.addEventListener('fetch', (event) => {
  const { request } = event
  if (request.method !== 'GET') return
  const url = new URL(request.url)
  if (url.origin !== self.location.origin || NEVER.test(url.pathname)) return // the network answers these

  if (request.mode === 'navigate') {
    // Pages always come fresh from the server; only a failed connection shows the offline page.
    event.respondWith(fetch(request).catch(() => caches.match('/offline.html')))
    return
  }
  if (url.pathname.startsWith('/assets/')) {
    // Built files carry a fingerprint in their name, so a stored copy is never out of date.
    event.respondWith(caches.open(FILES).then(async (cache) => {
      const hit = await cache.match(request)
      if (hit) return hit
      const response = await fetch(request)
      if (response.ok) cache.put(request, response.clone())
      return response
    }))
    return
  }
  if (/\.(png|webp|jpg|jpeg|svg|ico)$/.test(url.pathname)) {
    // Images: show the stored copy at once and refresh it in the background.
    event.respondWith(caches.open(FILES).then(async (cache) => {
      const hit = await cache.match(request)
      const fresh = fetch(request).then((r) => { if (r.ok) cache.put(request, r.clone()); return r }).catch(() => hit)
      return hit || fresh
    }))
  }
})
