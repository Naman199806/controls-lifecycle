# Performance: first-load JS and the speed budget (brief 245)

Plant laptops are old. Two things keep every page fast: how much JavaScript a page needs before it can show anything
(this file), and the timed budget in `tests/browser/specs/perf-budget.spec.ts` (useful content in 1.5 s, settled in 3 s,
CLS under 0.1, on a 4x slowed CPU, median of 3 runs, strict in its own CI job `browser-perf`).

## Measuring

```
cd apps/web
npm run build                       # mock build, same as CI
node scripts/first-load.mjs         # first-load JS (gzip) of the measured routes
npm run analyze                     # Next's interactive bundle analyzer (next experimental-analyze)
ANALYZE=1 npm run build && TOP=60 node scripts/first-load.mjs --modules /   # source files in one route's first load
node scripts/check-first-load.mjs   # the guard below
```

First-load JS of a route = the framework and polyfill chunks + the root layout (the shell) + the route's own layouts and
page, gzip, as the browser downloads them before the page can run. Chunks that are `dynamic()`-imported are not counted:
they load when the part they hold is shown.

## Where it stood, and where it is (kB gzip)

Before is the build at the start of brief 245 (after 236-238). The 25% target of the brief is met on `/me`; the other
routes are 15-21% down. What is left is mostly the shell every page shares (React, Next's router, Base UI menus and
dialogs, the persona, tenant, notification and tour providers, about 330 kB of the figure).

| Route | Before | Now | Change |
|---|---:|---:|---:|
| Home `/` | 457.4 | 377.3 | -17.5% |
| Me `/me` | 478.8 | 353.1 | -26.3% |
| My lines `/my-lines` | 406.5 | 345.3 | -15.1% |
| Plant hub `/plant/[id]` | 432.9 | 345.6 | -20.2% |
| Line overview `/lines/[id]` | 487.6 | 402.9 | -17.4% |
| Tickets `/tickets` | 459.4 | 388.0 | -15.5% |
| Results `/lines/[id]/kpis` | 423.0 | 361.4 | -14.6% |
| Work orders `/work-orders` | 459.4 | 388.0 | -15.5% |

What moved out of the first load:
- Supabase (about 600 kB of source): imported on first use, and not at all in a build without Supabase env vars.
- The command palette and the customize-sidebar panel: loaded when first opened.
- `/me` tabs, the plant hub tabs, the Home variants (focus, role, engineer, manager), the ticket bulk-action and undo
  bars, and the line overview cards under the answer: loaded when shown, with 239's skeleton meanwhile.

Next steps if more is needed: Base UI's menu and popover behind a lazy trigger (about 45 kB gzip, shared by every page),
the tour provider, and the access matrix (`features/access/matrix.json`, loaded eagerly by the shell).

## The guard

`apps/web/scripts/check-first-load.mjs` runs in CI job `browser-perf` after the build and fails when a route's first-load
JS is more than 5% above the figure below. If a change grows a route on purpose, update the figures in the same PR and
say why in the description. Brief 319 raised `/lines/[id]` from 402.9 to 405.0: the Spanish words for the app shell,
stop reasons and changeover (the route was already 5 kB under its limit before them).
Brief 386 raised `/my-lines` from 370.9 to 372.1 and `/plant/[id]` from 362.1 to 363.3: the part that holds back a read
a person would be refused adds 1.2 kB to every page, and both routes were within 0.5 kB of their limit.

Brief 348 made Spanish a separate file (`/i18n/es.json`), fetched only by a Spanish reader, reset the figures to the
sizes of that build and tightened the margin from 10% to 5%. Before and after, kB gzip: `/` 396.6 / 396.0, `/me`
383.1 / 382.6, `/my-lines` 371.5 / 370.9, `/plant/[id]` 362.7 / 362.1, `/lines/[id]` 433.8 / 423.6, `/tickets` 429.2 / 428.7,
`/lines/[id]/kpis` 392.1 / 391.6, `/work-orders` 429.2 / 428.7. Only `/lines/[id]` had every screen's words in its first load.

<!-- first-load:start -->
```json
{
  "/": 396.0,
  "/me": 382.6,
  "/my-lines": 372.1,
  "/plant/[id]": 363.3,
  "/lines/[id]": 423.6,
  "/tickets": 428.7,
  "/lines/[id]/kpis": 391.6,
  "/work-orders": 428.7
}
```
<!-- first-load:end -->

## Instant writes and look-ahead (brief 260)

- Writes show first. `apps/web/lib/api/optimistic.ts` wraps the pattern (apply, call, reconcile or roll back with the
  server's words beside the control). Used by ticket changes (`features/tickets/server-store.ts`, `rollback.ts`), PM task
  and recommendation decisions, alert acknowledge and resolve, the line book General-section edit, and the project board
  move. Round answers were already kept on the phone as the person walks; they stay that way.
- `changeLog` keeps overlapping changes apart: a refused older change never undoes a newer one.
- Hover or focus on a sidebar link or list row prefetches the route and, for ticket rows, the ticket read
  (`lib/api/prefetch.ts`, `warm.ts`). The warm answer is used once within 15 s. `useLoad` already keeps the last data while it refetches.
- Test hook (offline demo only): `localStorage["racklore.test.api"] = {"delay":1500,"fail":["pm.review"]}` slows or fails the mock calls
  (`lib/api/mock-latency.ts`); `specs/instant.spec.ts` uses it.
- Budgets in `perf-budget.spec.ts`: a status change paints in under 100 ms and a sidebar click in under 300 ms (strict under PERF_STRICT).

### Note (brief 294)

`/tickets` and `/work-orders` were already at 426.7 kB on `main` (their 388 kB line was stale, so they sat on the 10% ceiling with no
headroom). The line now says what main measures. Brief 294 adds nothing meaningful to them: the offline queue, its storage and panels are
`dynamic()` chunks (`features/work-orders/offline-orders.tsx`), the service worker registers after idle as its own chunk, and the queue's
public names live in `features/offline/device.ts`, not in the `features/offline` barrel the root layout loads.
