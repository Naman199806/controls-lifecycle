/** Registers public/sw.js for the whole app (brief 294), so every floor page opens with no signal. The worker itself only
 *  answers the floor pages it lists; anything else goes to the network. Called from the floor layout and from OfflineBar. */
export const SW_URL = "/sw.js";
export const SW_SCOPE = "/";

export function registerOfflineSw(): void {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
  if (process.env.NODE_ENV !== "production" && !window.location.search.includes("sw=1")) return;  // dev: opt in
  // The first version of the floor worker was scoped to /floor only: drop that one so one worker answers.
  void navigator.serviceWorker.getRegistrations().then((all) => {
    for (const r of all) if (new URL(r.scope).pathname === "/floor" || new URL(r.scope).pathname === "/floor/") void r.unregister();
  }).catch(() => undefined);
  navigator.serviceWorker.register(SW_URL, { scope: SW_SCOPE }).then(() => navigator.serviceWorker.ready).then((reg) => {
    // Keep this page too (the worker did not control it yet if it is the first visit), so one visit is enough. A moment after load,
    // so the route's own scripts are in the list of what the page fetched.
    const keep = () => window.setTimeout(() => {
      const assets = performance.getEntriesByType("resource").map((e) => new URL(e.name).pathname).filter((p) => p.startsWith("/_next/static/"));
      reg.active?.postMessage({ type: "keep-page", path: window.location.pathname, assets });
    }, 1500);
    if (document.readyState === "complete") keep(); else window.addEventListener("load", keep, { once: true });
  }).catch(() => undefined);
}

/** After the page is idle, so the worker never competes with first paint. */
export function registerWhenIdle(): void {
  const w = window as Window & { requestIdleCallback?: (f: () => void, o?: { timeout: number }) => number };
  if (w.requestIdleCallback) w.requestIdleCallback(registerOfflineSw, { timeout: 5000 }); else window.setTimeout(registerOfflineSw, 2000);
}
