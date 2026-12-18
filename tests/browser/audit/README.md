# Audit: crawl and interactions (brief 112)

Two specs keep the app from regressing into broken pages, buttons and states. They run in the
`mock` project on every PR that touches the web app (`.github/workflows/ci-browser.yml`, 2 shards).

| Spec | What it does | Fails on |
|---|---|---|
| `specs/audit-crawl.spec.ts` | Starts at every route under `apps/web/app` (dynamic segments from the mock seed, `routes.ts`), follows every internal link, at 1440, 768 and 390 px | console errors, page errors, same-origin 4xx/5xx, Next.js 404 pages, "undefined" / "NaN" / "[object Object]" / "Invalid Date", page-level horizontal scroll (names the culprit element), empty `<main>` |
| `specs/audit-interactions.spec.ts` | One test per route: clicks every enabled button, tab and menu item that does not delete or send (`DESTRUCTIVE` in `interact.ts`), opens and closes every dialog, changes every select, submits every form empty and filled | errors, dead buttons (no DOM change, navigation, popup, download or file chooser), dialogs that do not close on Escape or Close/Cancel, focus left on `<body>` after a dialog closes |

Rules the audit accepts on purpose: clicking the tab or filter that is already selected
(`aria-pressed` / `aria-selected` / `aria-current`), an empty search that does nothing, a submit
blocked by native validation or a disabled button, and quiet buttons (download, export, print,
copy). `/design` is a specimen page whose buttons are inert samples, so it is skipped.

## Mock

```
cd tests/browser
SKIP_WEB_BUILD=1 npx playwright test specs/audit-crawl.spec.ts specs/audit-interactions.spec.ts --project=mock
```

## Live path (real API and Postgres)

Same specs against a web app wired to the real API. Seeds are static routes only (no mock ids);
links lead to the seeded plant. API 4xx/5xx are recorded too when `LIVE_API_URL` is set.

```
python -m tests.load.localdb --start                       # Postgres (pgserver) + migrations
python scripts/seed_demo.py --database-url <url>           # demo tenant (see the note below)
APP_ENV=dev AI_PROVIDER=fake DATABASE_URL=<url> DEV_TENANT_ID=<demo tenant> DEV_USER_ID=<demo user> \
  CORS_ORIGINS='["http://localhost:3102"]' python -m uvicorn api.main:app --port 8077
cd apps/web && NEXT_PUBLIC_INGEST_URL=http://localhost:8077 npx next dev -p 3102
cd tests/browser && LIVE_API=1 LIVE_API_URL=http://localhost:8077 npx playwright test --project=live
```

On pgserver (no Supabase grants) the seed's placeholder `auth.users` insert needs
`grant select, insert on auth.users to public` on that throwaway database first.
Results of the December 2026 run: `docs/qa/bug-bash-2026-12.md`.

## Clean console (brief 265)

`specs/clean-console.spec.ts` visits every route in the access matrix as each of the 8 departments at 390 and 1440 px
and fails on any console error or warning, page error, failed request, 4xx/5xx other than 403/404, and React
hydration/key warnings. Third-party noise goes in `audit/console-allowlist.txt` (`regex | reason`, reason required).
React warnings only exist in dev builds, so also run it against `next dev` (mock env) now and then:
`MOCK_PORT=<dev port> ERROR_PORT=<dev port> npx playwright test specs/clean-console.spec.ts --project=mock`.
