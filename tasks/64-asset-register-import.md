# 64 Asset register import (every machine, any vendor)

Why: every plant has an equipment list in its maintenance system, whatever the vendor (Atlas Copco compressors, FANUC robots, Mitutoyo gauges, Keyence sensors...). It is a smaller ask than PLC files and covers the whole plant.

Own: `packages/parser/src/parser/assets/**` (new) + tests, `packages/ai/src/ai/features/asset_normalize.py` (new) + tests, `packages/store/src/store/assets.py` (new) + tests,
`db/migrations/0016_asset_register.sql` (new, only if needed; RLS like other tenant tables), `services/api/src/api/routes/assets.py` (new) + tests,
`apps/web/app/import/assets/**` (new), `apps/web/features/assets/**` (new), `tests/e2e/test_asset_import.py`, `docs/screenshots/64/**`.

- **Parse** equipment-master exports: IBM Maximo (ASSET), SAP PM equipment list (IE05/IH08 style columns), Fiix assets, and generic CSV/XLSX with a column mapping. Auto-detect format from headers.
  Normalise to `AssetRow(external_id, description, manufacturer_raw, model_raw, serial, location, parent, criticality, install_year, category_raw)`. Bad rows reported with row and reason.
- **Map** to machines (and parent/child hierarchy into lines/locations) deterministically where fields are clean. Category from `data/taxonomy/equipment.yml` (deterministic keyword rules first).
- **AI normalisation** (`asset_normalize`): for messy free text like "ATLAS GA37 COMP #2" propose manufacturer (full name), model and category with a confidence and the input text as evidence.
  Each proposal goes to the existing review queue (extractions); nothing is written as confirmed until a person accepts. Batch, capped, logged in llm_call_log.
- **API**: preview, import (job for large files), list unmatched / low confidence. Scopes `ingest:write`, `plant:read`, `plant:write`.
- **Web** `/import/assets`: drop zone, detected format, first-20-rows preview, mapping editor, result summary (machines created, proposals waiting for review), link to review queue.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (only brief 63 may edit it), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/**` (nav), `data/taxonomy/equipment.yml` and `db/migrations/0015_all_equipment.sql` (already merged: use them, do not change them).
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only, no real customer data). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms in the review queue, fixed rules decide. No LLM or network in tests (FakeLLM, fake fetchers). Commit, push, open the PR. Final report under 200 words.
