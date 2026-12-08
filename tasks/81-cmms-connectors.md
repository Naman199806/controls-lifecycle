# 81 MaintainX and Fiix connectors (read-only)

Why: plants keep assets and work orders in a CMMS. Syncing them read-only removes the export step and keeps our data fresh.

Own: `packages/parser/src/parser/cmms/**` (new: maps CMMS JSON to our asset and work-order records) + tests, `services/worker/src/worker/jobs_cmms.py` (new) + tests, `packages/store/src/store/integrations.py` (new) + tests,
`db/migrations/0022_integrations.sql` (tenant table, RLS: integration kind, status, last sync, cursor; secrets NOT in the database: reference to an env/secret name only), `services/api/src/api/routes/integrations.py` (new) + tests,
`apps/web/app/settings/integrations/**` (new), `apps/web/features/integrations/**` (new), `tests/e2e/test_cmms_sync.py`, `docs/integrations/cmms.md` (new), `docs/screenshots/81/**`.

- **Read-only clients** for MaintainX and Fiix REST APIs (assets/locations, work orders, parts). GET requests only; a test asserts the client has no write methods. Pagination, rate-limit backoff, incremental sync by updated-since cursor.
- **Mapping** into existing asset-register and work-order import paths (reuse their store functions and dedupe rules); new assets go to the review queue like file imports.
- **Tests use recorded synthetic fixtures** (no network): a fake transport returns canned JSON. Document field mappings and which API docs they came from in `docs/integrations/cmms.md`; mark anything unverified.
- API keys: entered by an admin, stored as a host secret (env var name per tenant) or in Supabase Vault if available; never logged, never returned by the API. Job kind `sync_cmms` with a daily beat entry under Integration notes.
- **Web**: Settings → Integrations: connect (key form), status, last sync, counts, "sync now", disconnect.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 or wave-17 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
