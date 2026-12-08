/*
 * Floor app service worker (brief 110), registered with scope /floor only (features/floor/register-sw.tsx).
 *
 * - The /floor page and its static files are kept so the app opens without signal. Pages are network-first
 *   (fresh when online), static files cache-first (their names change on every build).
 * - A scanned label URL /floor/t/<token> is answered with a redirect to /floor?t=<token>: the app then resolves the
 *   token itself, from the API or from the tokens this device saved.
 * - API calls are never cached here: the app keeps the last 50 machine cards and the log queue in IndexedDB.
 * Read-only toward plant systems: this worker only serves files of this web app.
 */
const VERSION = "floor-v1";
const SHELL = "/floor";
const PRECACHE = [SHELL, "/manifest.webmanifest", "/floor/icon.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(VERSION);
    await cache.addAll(PRECACHE).catch(() => undefined);
    // The shell's own scripts and styles, so the very first visit is enough to work offline.
    try {
      const html = await (await fetch(SHELL, { credentials: "same-origin" })).text();
      const assets = [...new Set(html.match(/\/_next\/static\/[^"'\s)\\]+/g) || [])];
      await cache.addAll(assets);
    } catch { /* offline during install: cached as they are used */ }
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) if (key !== VERSION) await caches.delete(key);
    await self.clients.claim();
  })());
});

async function networkFirst(request, cacheKey) {
  const cache = await caches.open(VERSION);
  try {
    const res = await fetch(request);
    if (res.ok && res.type === "basic") await cache.put(cacheKey || request, res.clone());
    return res;
  } catch (e) {
    const hit = (await cache.match(cacheKey || request, { ignoreSearch: true })) || (await cache.match(SHELL));
    if (hit) return hit;
    throw e;
  }
}

async function cacheFirst(request) {
  const cache = await caches.open(VERSION);
  const hit = await cache.match(request);
  if (hit) return hit;
  const res = await fetch(request);
  if (res.ok) await cache.put(request, res.clone());
  return res;
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;               // the API and anything else: untouched

  const scan = url.pathname.match(/^\/floor\/t\/([A-Za-z0-9_-]{22,64})\/?$/);
  if (req.mode === "navigate" && scan) {
    event.respondWith(Response.redirect(`/floor?t=${encodeURIComponent(scan[1])}`, 302));
    return;
  }
  if (req.mode === "navigate" && (url.pathname === SHELL || url.pathname.startsWith(SHELL + "/"))) {
    event.respondWith(networkFirst(req, url.pathname === SHELL ? SHELL : url.pathname));
    return;
  }
  if (url.pathname.startsWith("/_next/static/")) {
    event.respondWith(cacheFirst(req));
    return;
  }
  if (url.pathname === "/manifest.webmanifest" || url.pathname === "/floor/icon.svg" || url.pathname.startsWith("/_next/image")) {
    event.respondWith(networkFirst(req));
  }
});
