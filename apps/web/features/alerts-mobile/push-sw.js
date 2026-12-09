/*
 * Web Push handlers for line alerts (brief 129). Loaded by the app's service worker with
 *   importScripts("/alerts-push-sw.js");
 * (copy or serve this file at that path; see the PR's integration notes). It only shows a notification and opens a
 * same-app page: it never calls the API and never touches a plant system.
 */
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = { title: "Line alert", body: event.data ? event.data.text() : "" }; }
  const title = String(d.title || "Line alert").slice(0, 120);
  event.waitUntil(self.registration.showNotification(title, {
    body: String(d.body || "").slice(0, 300),
    tag: String(d.tag || d.alert_id || "line-alert"),     // one notification per event: a repeat replaces, never stacks
    data: { url: typeof d.url === "string" ? d.url : "/me/alerts" },
    requireInteraction: Boolean(d.escalated),
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const raw = (event.notification.data && event.notification.data.url) || "/me/alerts";
  // Same-app paths only: anything else opens the inbox.
  const url = /^\/[A-Za-z0-9/_\-?=&.%]*$/.test(raw) && !raw.startsWith("//") ? raw : "/me/alerts";
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) {
      if ("focus" in c) { await c.focus(); if ("navigate" in c) await c.navigate(url); return; }
    }
    await self.clients.openWindow(url);
  })());
});
