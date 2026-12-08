# Bug bash, December 2026 (brief 112)

How it was found: `tests/browser/specs/audit-crawl.spec.ts` (every route, every internal link, at
1440 / 768 / 390 px) and `audit-interactions.spec.ts` (every safe button, menu item, dialog, select
and form), on the offline mock build and on the live path (API + Postgres with
`scripts/seed_demo.py`). How to run them: `tests/browser/audit/README.md`.

Runs: mock crawl 497–509 pages per width, 95 interaction routes; live crawl 289 pages at 1440 px,
47 interaction routes. Final state: mock 127/127 browser tests green (both audits included);
live crawl and live interactions clean at the commits below.

Severity: **High** = wrong or missing data, or a control that silently does nothing.
**Medium** = layout broken or keyboard/screen-reader user loses their place. **Low** = cosmetic or dev-only warning.

## Fixed

| # | Page | Steps | Severity | Cause | Fixed in |
|---|---|---|---|---|---|
| 1 | `/lines/{id}/engineering/fmea/{id}` (known bug) | Open the FMEA editor at 1440 px: the whole page scrolls sideways (scrollWidth 2329) | Medium | `sr-only` text in the table head is `position: absolute`; with no positioned ancestor its containing block is the root, so its static position past the `overflow-x-auto` scroller widened the page | `2181a08` (`app/globals.css`) |
| 2 | 152 pages at 390 px (machine and line sections, breadcrumb) | Open any machine section on a phone: page scrolls sideways 22–48 px | Medium | Same `sr-only` cause, in tab bars with count badges ("(2 to look at)") | `2181a08` |
| 3 | `/devices/{id}` (10 pages), `/`, `/lines/{id}/engineering` | Open at 768 px: page wider than the screen (up to 970 px) | Medium | Grid without `grid-cols-1`: implicit `auto` column grows to its widest child | `2181a08` (device page, dashboard, library view) |
| 4 | `/settings/*` | Open at 768 px: forms squeezed to 232 px and overflowing | Medium | Settings nav beside content from `md`; now from `lg` | `2181a08` (`app/settings/layout.tsx`) |
| 5 | `/review` | Open at 768 px: detail panel overflows | Medium | Two-column grid from `md` with a 300 px minimum; now from `lg` | `2181a08` |
| 6 | `/onboard` | Open at 390 px in sample mode: the sample-data note runs off screen | Low | Long note in a `whitespace-nowrap` badge; now a wrapping note | `2181a08` |
| 7 | `/design` | 768 px: specimen row overflows | Low | Missing `flex-wrap` | `2181a08` |
| 8 | 11 dialogs: integrations (Connect / Replace key), partners (Connect Copia / SPARETECH), LOTO "Record a lockout", plan "Add evidence" | Open the dialog, press Escape: focus drops to `<body>` | Medium | Callers unmount `<Dialog>` instead of closing it, so the browser never returns focus; `Dialog` now returns it to the opener | `eb36fac` (`features/tenants/settings-ui.tsx`) |
| 9 | `/machines/{id}/manuals` | Open a manual page citation, close it: focus on `<body>` | Medium | Drawer did not return focus | `eb36fac` (`features/manuals/page-viewer.tsx`) |
| 10 | `/` | Take the tour, Escape: focus on `<body>` | Medium | Tour moves to other pages; the opener is hidden by the router. Focus returns to the opener if visible, else the page heading | `eb36fac` (`features/tour/tour-provider.tsx`) |
| 11 | `/lines/{id}/proposals`, `/machines/{id}/manuals` (every part row) | Click "Add to work order" without clipboard access (plain-http plant LAN, permission denied): nothing happens | High | Clipboard error swallowed; now shows the line to copy by hand | `eb36fac` (`features/parts/part-availability.tsx`) |
| 12 | `/lines/{id}/simulate` | Selected run shown by colour only | Low | Added `aria-pressed` | `eb36fac` |
| 13 | `/alerts` (live) | Click "Check for changes now": no feedback until the job is queued | Medium | State set only after the POST returns; now "queued" at once | `ada929a` (`features/alerts/alerts-view.tsx`) |
| 14 | Every line and machine page (live, 120 hits) | Console shows `404 /lines/{id}` | Low | Web asked for `GET /lines/{id}`, which the contract does not have, before its fallback; now goes straight to the fallback | `af48799` (`features/plants/api.ts`) |
| 15 | Machine overview, parts, reports, device pages (live, 38 hits) | `422 /machines/{id}/coverage` | High | API requires `storeroom_id`; web sent none. Web now sends it when known and otherwise shows no coverage. See open item A | `af48799` |
| 16 | Spares and onboarding (live) | `405 /plants/{id}/storerooms` | Low | Contract has POST only; web no longer asks. See open item B | `af48799` |
| 17 | `/select` (live) | Console: duplicate React keys `inductive`, `capacitive`, `ultrasonic` | Low | API lists a sensing type once per catalog family; options are de-duplicated | `af48799` (`features/selection/logic.ts`, test added) |
| 18 | `/devices/{id}` (live) | Console: `<div>` cannot be a descendant of `<p>` | Low | Loading skeleton inside the description `<p>` | `2181a08` |
| 19 | `tests/e2e/test_review_all_kinds.py` | Fails on real Postgres | Low | Review counts gained `fault_code`; the test expectation was stale | `af48799` |

Before / after screenshots (visual bugs): `docs/screenshots/112/` (`fmea-before.png` is the same
page with the old `sr-only` positioning restored, scrollWidth 2329; `fmea-after.png` 1440;
`phone-tabs-before.png` 438 → `phone-tabs-after.png` 390; `settings-768-after.png`).

## Mock vs API mismatches (live path)

| Endpoint | Mock | API | Status |
|---|---|---|---|
| `GET /lines/{id}` | returns the line | no such route (404) | web works around it (#14); open item C |
| `GET /machines/{id}/coverage` | no parameters | `storeroom_id` required (422 without it) | open item A |
| `GET /plants/{id}/storerooms` | lists storerooms | POST only (405) | open item B |
| `GET /selection/options` | each sensing type once | repeats per catalog family | handled in web (#17) |

## Open, with reason

- **A. Coverage on the live path is empty.** The API needs `storeroom_id`, and the web cannot list
  storerooms (B), so no caller can pass one. Fixing it changes the API contract (a default storeroom
  per plant, or coverage across the plant's storerooms), which this brief may not do. Integration note in the PR.
- **B. No `GET /plants/{id}/storerooms`.** Needs a new route (contract change). Integration note.
- **C. No `GET /lines/{id}`.** The fallback lists plants and lines, which is fine at plant scale. A direct route would be cheaper. Integration note.
- **D. `tests/e2e/test_demo_seed.py` errors on pgserver** (`permission denied for table users`). The local pgserver
  database lacks the grant on `auth.users` that the seed's placeholder insert needs. This branch changes no seed or auth code; not verified against CI's Postgres here.
- **E. Troubleshoot PLC citations have no "View in Copia" link on live data.** The API returns no PLC routines in troubleshoot answers yet, so the link shows only once it does (brief 114).
