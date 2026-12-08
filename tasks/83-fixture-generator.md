# 83 Fixture and bracket generator (simple parts, engineer approves)

Why: short-term fixes often need a small part: a sensor bracket, a guard panel, a part nest. Generating a ready-to-make STEP file with a drawing turns a proposal into something the maintenance shop can build today. Approach inspired by earthtojake/text-to-cad (MIT): models are code in build123d (Open CASCADE).

Own: `packages/cad/**` (new package: parametric templates + DFM checks + exporters) + tests, `services/worker/src/worker/jobs_cad.py` (new) + tests, `db/migrations/0023_cad_parts.sql` (tenant table, RLS: template, parameters JSON, status draft|approved, file refs, checks, approved_by), `services/api/src/api/routes/cad.py` (new) + tests,
`apps/web/features/cad/**` (new, incl. a small three.js GLB viewer), `apps/web/app/cad/**` (new), `tests/e2e/test_cad_parts.py`, `docs/cad.md` (new), `docs/screenshots/83/**`. New dependency `build123d` only in `packages/cad` and the worker's `cad` extra; add the extra to CI under Integration notes.

- **Templates, not free-form CAD**: 5 parametric templates to start: L-bracket for M8/M12/M18/M30 sensors (slot for adjustment), flat mounting plate with hole pattern, sensor clamp block, sheet guard panel with bend, V-nest / locating block. Each template is a Python function with typed, range-checked parameters and units (mm).
- **AI fills parameters only**: from a proposal or a short request ("bracket for an M18 prox, 40 mm standoff, bolt to 30x30 profile"), AI proposes parameter values with reasons; the person edits them. Geometry is built by code, never by the model.
- **Deterministic DFM checks** with cited rules: minimum wall thickness, hole edge distance, bend radius vs thickness for sheet, slot length vs adjustment needed, material and process (3D print, laser + bend, CNC). Fail = cannot approve.
- **Outputs**: STEP and STL, a GLB for the viewer, a one-page PDF drawing with key dimensions, material, quantity, "draft: verify before use". Files in object storage.
- **Never** label a part safety-rated or a guard as compliant; guards get a fixed note that a qualified person must assess them against the machine's risk assessment.
- **Web**: CAD page: pick template or start from a proposal, parameter form, 3D preview, checks list, download, approve. Link from proposal cards (Integration notes).
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-18 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
