/*
 * Floor app service worker (brief 110, widened by brief 294 to every floor page), registered with scope / (features/offline/register-sw.ts).
 * It only ever answers the floor pages listed in FLOOR_PAGE below; every other request goes to the network untouched.
 *
 * - The /floor page and its static files are kept so the app opens without signal. Pages are network-first
 *   (fresh when online), static files cache-first (their names change on every build).
 * - A scanned label URL /floor/t/<token> is answered with a redirect to /floor?t=<token>: the app then resolves the
 *   token itself, from the API or from the tokens this device saved.
 * - API calls are never cached here: the app keeps the last 50 machine cards and the log queue in IndexedDB.
 * Read-only toward plant systems: this worker only serves files of this web app.
 */
const VERSION = "floor-v4";
const RSC = `${VERSION}-rsc`;      // page data requests live apart from pages: a page lookup ignoring the query must never find one
const SHELL = "/floor";
const SPANISH = "/i18n/es.json";   // brief 348: kept for everyone, so switching to Spanish with no signal works
const ROUNDS = "/floor/rounds";   // brief 218: a round must open with no signal, even on the first visit
// Brief 294: the floor pages that open offline: floor app, my work, capture, a machine, the shift handover, rounds and the line screen (TV).
const FLOOR_PAGE = /^\/(floor(\/.*)?|my-work\/?|capture\/?|machines\/[^/]+\/?|lines\/[^/]+\/shift\/?|screen\/[^/]+\/?)$/;
const PAGES = [SHELL, ROUNDS, "/my-work", "/capture"];
const PRECACHE = [...PAGES, "/manifest.webmanifest", "/floor/icon.svg", "/icon-192.png", "/icon-512.png", SPANISH];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(VERSION);
    // One by one: a page that redirects (not signed in) or fails must not stop the others.
    await Promise.all(PRECACHE.map((u) => cache.add(u).catch(() => undefined)));
    // The shell's own scripts and styles, so the very first visit is enough to work offline.
    try {
      const pages = await Promise.all(PAGES.map(async (u) => (await fetch(u, { credentials: "same-origin" }).then((r) => r.text(), () => ""))));
      const html = pages.join("\n");
      const assets = [...new Set(html.match(/\/_next\/static\/[^"'\s)\\]+/g) || [])];
      await cache.addAll(assets);
    } catch { /* offline during install: cached as they are used */ }
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) if (key !== VERSION && key !== RSC) await caches.delete(key);
    await self.clients.claim();
  })());
});

async function networkFirst(request, cacheKey, event) {
  const cache = await caches.open(VERSION);
  try {
    const res = await fetch(request);
    // Keep a copy in the background: waiting for it would hold the page back until the whole (streamed) body is read.
    if (res.ok && res.type === "basic" && !res.redirected) event.waitUntil(cache.put(cacheKey || request, res.clone()).catch(() => undefined));
    return res;
  } catch (e) {
    const path = new URL(request.url).pathname;
    // Only the floor app falls back to its own shell; another page with no saved copy fails like any page offline.
    const hit = (await cache.match(cacheKey || request, { ignoreSearch: true })) || (path === SHELL || path.startsWith(SHELL + "/") ? await cache.match(SHELL) : undefined);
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

/* Brief 294: a page opened before this worker controlled it (the first visit) asks to be kept, with its scripts and styles,
 * so the very first visit is enough to open it again with no signal. Only floor pages are kept. */
self.addEventListener("message", (event) => {
  const d = event.data;
  if (!d || d.type !== "keep-page" || typeof d.path !== "string" || !FLOOR_PAGE.test(d.path)) return;
  event.waitUntil((async () => {
    try {
      const cache = await caches.open(VERSION);
      const res = await fetch(d.path, { credentials: "same-origin" });
      if (!res.ok || res.redirected) return;
      const html = await res.clone().text();
      // What the page already loaded (it knows better than its HTML: route chunks are named in scripts, not in the markup), plus the markup's own.
      const told = Array.isArray(d.assets) ? d.assets.filter((a) => typeof a === "string" && a.startsWith("/_next/static/")).slice(0, 300) : [];
      const assets = [...new Set([...told, ...(html.match(/\/_next\/static\/[^"'\s)\\]+/g) || [])])];
      await Promise.all(assets.map((a) => cache.add(a).catch(() => undefined)));
      await cache.put(d.path === SHELL ? SHELL : d.path, res);          // last: a kept page always has its scripts
    } catch { /* offline: it is kept next time */ }
  })());
});

/* The page data request of a floor route (?_rsc=...): fresh when online, the last one (any hash) when not. */
async function rscFirst(request, url, event) {
  const cache = await caches.open(RSC);
  try {
    const res = await fetch(request);
    if (res.ok && res.type === "basic" && !res.redirected) event.waitUntil(cache.put(request.url, res.clone()).catch(() => undefined));
    return res;
  } catch (e) {
    const exact = await cache.match(request.url, { ignoreVary: true });
    if (exact) return exact;
    for (const k of await cache.keys()) {
      const u = new URL(k.url);
      if (u.pathname === url.pathname && u.searchParams.has("_rsc")) { const hit = await cache.match(k, { ignoreVary: true }); if (hit) return hit; }
    }
    throw e;
  }
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;               // the API and anything else: untouched
  if (url.searchParams.has("_rsc") && FLOOR_PAGE.test(url.pathname)) { event.respondWith(rscFirst(req, url, event)); return; }

  const scan = url.pathname.match(/^\/floor\/t\/([A-Za-z0-9_-]{22,64})\/?$/);
  if (req.mode === "navigate" && scan) {
    event.respondWith(Response.redirect(`/floor?t=${encodeURIComponent(scan[1])}`, 302));
    return;
  }
  if (req.mode === "navigate" && FLOOR_PAGE.test(url.pathname)) {
    event.respondWith(networkFirst(req, url.pathname === SHELL ? SHELL : url.pathname, event));
    return;
  }
  if (url.pathname.startsWith("/_next/static/")) {
    event.respondWith(cacheFirst(req));
    return;
  }
  if (url.pathname === SPANISH || url.pathname === "/manifest.webmanifest" || url.pathname === "/floor/icon.svg" || url.pathname.startsWith("/icon-") || url.pathname.startsWith("/_next/image")) {
    event.respondWith(networkFirst(req, undefined, event));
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
