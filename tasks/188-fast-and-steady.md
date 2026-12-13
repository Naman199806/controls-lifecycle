# 188 Fast and steady on a plant's laptop and Wi-Fi

Why: plant laptops are old and Wi-Fi drops on the floor. A slow page or a white screen after one failed request loses a user.

Own: `app/layout.tsx` error and loading boundaries, `lib/fetch*` or the shared API client, `components/ui/error-notice*`, `next.config.*` performance settings, a new `tests/browser/specs/perf-budget.spec.ts`. Not page content.

1. Budgets on Home, line Overview, Results, Work orders, Machines (mock build, 1440 and 390): first content under 1.5 s, interactive under 3 s on a throttled CPU (4x) in the spec; measure before and after in the PR.
2. Cut the biggest costs: lazy-load charts and heavy panels below the fold, split large client bundles, no blocking data on first paint; report the top 5 bundles before and after.
3. Network: one shared retry with backoff for GET requests, a quiet "Reconnecting…" bar when offline, and forms that keep what was typed when a save fails.
4. Every route has an error boundary with "Try again" and a link home; no white screen.
5. Tests first: perf-budget spec, an offline spec (route goes offline, bar shows, comes back), an error-boundary spec.

Done means: web tests, tsc, lint, your specs and `ui-regressions` pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
