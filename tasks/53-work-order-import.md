# 53 Work-order import (CMMS CSV) and failure-aware risk

Why: real failure history makes the risk score believable. Read-only: we import exports, never write to a CMMS.

Own: `packages/parser/src/parser/workorders/**` (new), `packages/parser/tests/test_workorders*.py`, `packages/store/src/store/work_orders.py` (new),
`db/migrations/0011_work_orders.sql` (new, RLS like the other tenant tables), `packages/rules/src/rules/risk.py` + its tests,
`services/api/src/api/routes/work_orders.py` (new) + tests, `apps/web/features/work-orders/**` (new), `apps/web/app/work-orders/**` (new), `tests/e2e/test_work_orders.py`, `docs/screenshots/53/**`.

- Parse CSV exports from IBM Maximo, SAP PM (IW39/IW49 style) and Fiix, plus a generic CSV with a user-supplied column mapping. Auto-detect the format from headers.
  Normalise to `WorkOrder(external_id, opened_at, closed_at, asset_ref, part_ref, description, failure_code, downtime_minutes, type)`. Use `normalize_catalog_number`.
  Bad rows are reported with row number and reason, never silently dropped. Fixtures are synthetic.
- Match each work order to a device (catalog number) and/or machine (asset name, fuzzy but deterministic: exact, then normalised, then token match with a threshold). Keep unmatched rows for review.
- Store with provenance (source file, row). Endpoints: upload (job via jobqueue if large), list per machine/device, unmatched list, manual match. Scopes: `ingest:write`, `plant:read`, `plant:write`.
- Risk: add failure frequency (last 24 months) and downtime as factors in `rules.risk`, each with a cited explanation string. Devices with no history keep today's score exactly (regression test).
- Web: import screen (drop zone, detected format, preview of the first 20 rows, mapping editor for generic CSV, result summary) and a "Failure history" list component for the device page (placement under Integration notes).

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (router registration), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `apps/web/components/**` (nav), `docs/error-codes.md`. Register your router/scope/job kind in your own tests with a local app or fixture.
You may regenerate `contracts/openapi.json` and `apps/web/lib/api/schema.d.ts`; Claude regenerates them again when merging.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario in `tests/e2e/` for the new capability. UI follows `docs/design-system.md` (tokens, primitives, four states, 390px, trust labels) with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility or risk. Commit, push, open the PR. Final report under 200 words.
