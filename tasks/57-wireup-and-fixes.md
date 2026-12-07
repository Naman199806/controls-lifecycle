# 57 Wire-up and fixes: persisted risk with failure history, demo IDs, CI browser job

Own: `services/api/src/api/routes/risk.py` + tests, `services/api/src/api/schemas/risk.py`, `packages/store/src/store/risk_scores.py` (new) + tests,
`apps/web/features/plants/**`, `apps/web/features/installed-base/**`, `apps/web/lib/mock*.ts`, `apps/web/lib/store.ts`, `.github/workflows/ci-browser.yml` (new), `tests/e2e/test_risk_persisted.py`.

- **Persisted risk**: `POST /machines/{id}/risk/refresh` (scope `plant:write`) computes scores for every stored device of the machine using confirmed lifecycle
  (`store.catalog.latest_lifecycle`), storeroom matches and failure history (`store.work_orders` + `rules.failure_history`), and saves them in the existing
  `risk_score` table (check its columns in db/migrations/0001; if a column is missing, write migration `0015_risk_score_fields.sql`). `GET /machines/{id}/risk` (plant:read) returns the latest saved scores with factors.
  Keep `POST /risk/devices` unchanged for backward compatibility. Deterministic; same input, same scores (test).
- **Demo IDs**: mock devices get stable UUID-style ids so `/devices/<id>` never uses the tag name. Machines in the mock plants list link to `/machines/<id>` (today the list has no machine links).
- **CI browser job**: new workflow `ci-browser.yml` running `tests/browser` (Playwright, mock project only) on pull requests that touch `apps/web/**` or `tests/browser/**`, with `concurrency` cancel-in-progress and a failure artifact.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, and any file another wave-13 brief owns. You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility, risk or quantities. Commit, push, open the PR. Final report under 200 words.
