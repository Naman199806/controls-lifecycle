# 294 The floor works without Wi-Fi

Why: plant Wi-Fi drops behind machines and in cages. A technician who loses a captured fix or a signed handover stops using Racklore.

Own: `apps/web/features/offline/**`, `apps/web/public/sw.js` (or the Next service-worker setup), and the floor pages' data hooks.

1. **Offline shell:** the floor pages (my work, a machine, capture, handover, rounds) open offline from cache with the last data and a clear 'Offline, showing 10:42' line.
2. **Queue and sync:** captures (voice and photo), work-order updates, round entries and handover signatures queue on the device and sync when back online, in order, idempotently, with conflicts shown in plain words (someone else closed this order).
3. **Never lose work:** a queued item survives a reload and a phone restart; the person sees what is waiting to send.
4. **Kiosk mode** for a floor TV (the 284 strip): full screen, no sign-out button, reconnects on its own, shows stale data as stale.
5. **Test:** unit tests for the queue, and Playwright specs that go offline, capture, reload, come back and see it synced (390 px).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
