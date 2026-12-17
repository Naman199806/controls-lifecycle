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
JS is more than 10% above the figure below. If a change grows a route on purpose, update the figures in the same PR and
say why in the description.

<!-- first-load:start -->
```json
{
  "/": 377.3,
  "/me": 353.1,
  "/my-lines": 345.3,
  "/plant/[id]": 345.6,
  "/lines/[id]": 402.9,
  "/tickets": 388.0,
  "/lines/[id]/kpis": 361.4,
  "/work-orders": 388.0
}
```
<!-- first-load:end -->
