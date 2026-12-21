# Browser tests (Playwright)

Walks through `docs/demo-script.md` in a real browser. Selectors are roles and visible text.

```
cd tests/browser
npm ci
npx playwright install chromium
npm test                 # mock + api-error: builds apps/web, starts it, runs the specs (~1 min cold)
SKIP_WEB_BUILD=1 npm test  # reuse an existing apps/web build
DEMO_STACK=1 npm test    # stack project against http://localhost:3000 (make up + scripts/seed_demo.py)
```

Which project a spec runs in is decided by its file name (`projects.ts`), so adding a spec edits no shared file: `specs/x.spec.ts` runs in `mock`;
`x.api-error.spec.ts`, `x.perf.spec.ts`, `x.stack.spec.ts`, `x.live.spec.ts` and `specs/journeys/x.journey.spec.ts` run in the project of that name.
`DORMANT_SPECS` in `projects.ts` lists specs found on disk that no project ever ran: delete a name there when you have checked the spec passes.

| Project | Web app | Specs |
|---|---|---|
| `mock` | `next build && next start -p 3100`, no API or Supabase env (offline mock data) | `specs/demo.spec.ts` |
| `api-error` | `next dev -p 3101` with `NEXT_PUBLIC_INGEST_URL` at a fake origin that Playwright answers with a 500 | `specs/error-notice.spec.ts` |
| `stack` (only with `DEMO_STACK=1`) | whatever runs at `DEMO_WEB_URL` (default `http://localhost:3000`) | `specs/demo.spec.ts` |

Per-target names (plant, line, machine, devices) live in `fixtures/demo-data.ts`.
Screenshots are kept on failure and a trace on retry (CI retries once), under `test-results/`.
