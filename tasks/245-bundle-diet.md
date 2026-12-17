# 245 Bundle diet: every page useful in 1.5 s again

Why: 239 added a speed budget: useful content within 1.5 s and settled within 3 s, measured on the mock build at 4x CPU. After 236–238 merged, every measured page misses the 1.5 s "useful" mark on CI (about 1.7–2.2 s). The slowest requests are dozens of JS chunks at about 500 ms each, so the first load ships too much code. The useful check is report-only for now (see `perf-budget.spec.ts`). This brief makes it strict again.

Own: `apps/web/next.config.*`, the dynamic-import boundaries in feature pages (move heavy, rarely used parts behind `next/dynamic`), `components/shell/**` only for lazy loading (coordinate under Integration notes), and `tests/browser/specs/perf-budget.spec.ts`. Don't change page logic or layout.

1. **Measure first:** add `@next/bundle-analyzer` (dev only). Record first-load JS per route for Home, Me, My lines, plant hub, line overview, tickets, results and work orders. Save it in `docs/perf.md`.
2. **Cut the first load:**
   - Lazy-load what isn't on screen at first paint: charts below the fold, dialogs, editors (line book, A3), board and timeline views, the command palette, the bulk-action bar, the customize-sidebar panel, and PDF and export code.
   - Dedupe libraries that are loaded twice.
   - Make sure server components stay server components.
   - Keep the shell's shared chunk small.
3. **Targets,** enforced in CI: each measured route's first-load JS 25% or more below today's figure, and the useful time under 1.5 s on CI. Give the perf spec its own CI job (one worker, no other shards on the runner, median of 3 runs per page) and make it strict there (`PERF_STRICT=1`). Today it only reports on shared runners, because their timing varies 2x between runs.
4. **Guard:** a test fails CI if any measured route's first-load JS grows more than 10% from the number in `docs/perf.md`.
5. **Plant hub (`/plant/{id}`)** misses even the 3 s settled budget on CI: 3.4–6 s, with requests fast and the time spent rendering. Profile it in React DevTools. Render only the active tab, virtualise long lists, memoise line cards and sparklines, and load goals, departments and people on demand. Remove its report-only branch.
6. **No regressions:** all existing specs pass, there's no layout shift (CLS under 0.1), and lazy parts show 239's skeletons while loading.

Done means: tests, tsc, build, and the perf budget strict and green on CI. Open a normal PR. Keep your report under 200 words.
