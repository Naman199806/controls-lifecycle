# 17 Contract pipeline: OpenAPI -> TypeScript types, drift check in CI

Goal: one source of truth for API shapes. Python schemas generate `contracts/openapi.json`;
the web app's types are generated from it; CI fails if anything is out of date.

Own: `contracts/**`, `scripts/export_openapi.py`, `apps/web/lib/api/**` (new), `apps/web/package.json`
(add dev dependency + scripts only), `docs/contracts.md`.

Requirements
- `scripts/export_openapi.py`: imports `api.main:app`, writes `contracts/openapi.json` (sorted keys,
  stable output, trailing newline). `--check` mode exits 1 with a diff summary if the file is stale.
- Web: add `openapi-typescript` dev dependency; `npm run gen:api` writes `apps/web/lib/api/schema.d.ts`
  from `../../contracts/openapi.json`; `npm run check:api` regenerates to a temp file and fails on diff.
- `apps/web/lib/api/client.ts`: small typed fetch wrapper (base URL from NEXT_PUBLIC_INGEST_URL,
  X-API-Key from NEXT_PUBLIC_API_KEY when set, X-Request-ID per call, typed errors with code +
  request_id, timeout). Do NOT migrate existing pages (lead/next wave does that); export the client.
- `docs/contracts.md`: the workflow (change Python schema -> export -> gen -> commit all three).
- CI: describe the job you need under Integration notes (python export --check, then web check:api).
- Note: brief 14 is adding endpoints in parallel; generate from current main, the lead regenerates
  after merging 14.
