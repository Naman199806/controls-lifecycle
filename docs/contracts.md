# API contracts

One source of truth: the Python schemas. `contracts/openapi.json` is generated from `api.main:app`,
and the web types in `apps/web/lib/api/schema.d.ts` are generated from that file.

## Workflow
1. Change the Python schema / route in `services/api`.
2. Export: `python scripts/export_openapi.py` (writes `contracts/openapi.json`).
3. Generate: `cd apps/web && npm run gen:api` (writes `lib/api/schema.d.ts`).
4. Commit all three together.

## Checks (CI fails when anything is stale)
- `python scripts/export_openapi.py --check` exits 1 with a diff summary.
- `cd apps/web && npm run check:api` regenerates to a temp file and fails on diff.

## Using the client
`import { api, ApiError } from "@/lib/api"`. Base URL from `NEXT_PUBLIC_INGEST_URL`, `X-API-Key` from
`NEXT_PUBLIC_API_KEY` when set, a fresh `X-Request-ID` per call, 30s default timeout.
Failures throw `ApiError` with `code`, `message`, `status`, `requestId`. Types: `paths` from `./schema`.
