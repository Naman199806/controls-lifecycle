# 47 UI: app shell, dashboard home, login, component gallery

Own: `apps/web/app/layout.tsx`, `apps/web/app/page.tsx`, `apps/web/app/login/**`, `apps/web/app/design/**` (new),
`apps/web/app/globals.css`, `apps/web/components/**` (including `components/ui/**`), `docs/design-system.md`, `docs/screenshots/47/**`.

- Replace the top bar with a left sidebar app shell: Racklore AI wordmark, nav (Home, Plants, Installed base, Review (with pending count badge), Capture, Upload, Settings),
  tenant switcher and account menu at the bottom. Collapses to a top bar + slide-out drawer below `md`. Active item uses the accent.
- `/` becomes the **dashboard home** (mock data via existing features' mock modules, read-only imports): risk stat tiles
  (devices tracked, End of Life, Discontinued, no spare on shelf), "Top risks" list (5 devices, StatusPill, CatalogNo, machine, link),
  pending review count, and a first-run card linking to /upload and /capture when the tenant has no devices.
  Move the current upload screen's import out of `/`: link to `/upload` (brief 51 creates that route; until it merges, the link may 404 — fine).
- `/login`: centered card, wordmark, magic-link/email form as today, short line on what Racklore does. Mock mode shows "Demo mode: no sign-in needed" + Enter demo button.
- `/design`: living gallery of every primitive and state (buttons, pills for all 5 statuses, table, empty, skeleton, error, form fields). Not in nav.
- Polish primitives as needed but keep every existing export name and prop compatible (4 other briefs build on them in parallel).
- Add an e2e-free smoke unit test for `toLifecycleStatus`.

## Rules for all wave-11 UI briefs
- Read `docs/design-system.md` first. Use the tokens and `components/ui/primitives.tsx`; no raw palette classes in code you touch.
- Stay inside the files you own. Missing primitive → build it in your feature folder, list it under "Promote to components/ui".
- Keep every existing behaviour, API call and mock. This is a redesign, not a rewrite of data logic. Existing tests must still pass.
- Four states on every list (loading skeleton, empty, error, data). Works at 390px. Trust labels per the design doc.
- Screenshots: `docs/screenshots/<brief>/` at 1440×900 and 390×844 (use `npx playwright screenshot` against `npm start` in mock mode). Embed them in the PR body so Naman can review before merge.
- Before finishing, in `apps/web`: `npm run lint`, `npm run build`, `npm test`, `npm run check:api`. All must pass.
