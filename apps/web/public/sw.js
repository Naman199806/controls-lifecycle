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
const VERSION = "floor-v3";
const SHELL = "/floor";
const ROUNDS = "/floor/rounds";   // brief 218: a round must open with no signal, even on the first visit
const PRECACHE = [SHELL, ROUNDS, "/manifest.webmanifest", "/floor/icon.svg", "/icon-192.png", "/icon-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(VERSION);
    await cache.addAll(PRECACHE).catch(() => undefined);
    // The shell's own scripts and styles, so the very first visit is enough to work offline.
    try {
      const pages = await Promise.all([SHELL, ROUNDS].map(async (u) => (await fetch(u, { credentials: "same-origin" })).text()));
      const html = pages.join("\n");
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
  if (url.pathname === "/manifest.webmanifest" || url.pathname === "/floor/icon.svg" || url.pathname.startsWith("/icon-") || url.pathname.startsWith("/_next/image")) {
    event.respondWith(networkFirst(req));
  }
});

/* Web push (brief 205): assigned and escalated items, only after the person tapped "Notify me". Shows a notice and opens
 * a same-app page; it never calls the API. */
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = { title: "Racklore", body: event.data ? event.data.text() : "" }; }
  event.waitUntil(self.registration.showNotification(String(d.title || "Racklore").slice(0, 120), {
    body: String(d.body || "").slice(0, 300),
    tag: String(d.tag || d.ticket_id || "racklore"),
    icon: "/icon-192.png",
    data: { url: typeof d.url === "string" ? d.url : "/floor?v=work" },
    requireInteraction: Boolean(d.escalated),
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const raw = (event.notification.data && event.notification.data.url) || "/floor?v=work";
  const url = /^\/[A-Za-z0-9/_\-?=&.%]*$/.test(raw) && !raw.startsWith("//") ? raw : "/floor?v=work";
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) { if ("focus" in c) { await c.focus(); if ("navigate" in c) await c.navigate(url); return; } }
    await self.clients.openWindow(url);
  })());
});
