# 77 Process parameters and drift

Why: many defects and stops start as process drift (temperature, pressure, torque, cycle time). Watching parameters against spec is core to owning a line.

Own: `packages/parser/src/parser/process/**` (new) + tests, `packages/rules/src/rules/spc.py` (new, deterministic) + tests, `packages/store/src/store/process_params.py` (new) + tests,
`db/migrations/0020_process_parameters.sql` (tenant tables, RLS: parameter definitions with unit, target, LSL/USL per machine; time-series samples with retention cap), `services/api/src/api/routes/process.py` (new) + tests,
`apps/web/app/machines/[id]/process/**` (new), `apps/web/features/process/**` (new), `tests/e2e/test_process_drift.py`, `docs/screenshots/77/**`.

- **Import** historian/MES/PLC-log CSV exports (timestamp + one or more parameter columns, or long format tag/value/time). Units kept. Spec limits from a small CSV or entered in the UI.
- **SPC in `rules.spc`**: control limits from a baseline window, Cpk, and Western Electric / Nelson rules (point beyond 3σ, runs, trends), plus out-of-spec events. Every flag cites the rule and the samples. No AI decides a flag.
- **AI explains** (optional, labelled): for a flagged drift, a short likely-cause note citing the machine's manuals and similar work orders; goes through the existing assistant tools when available, otherwise omitted.
- **Web**: Process tab on the machine page: parameter list with status, control chart per parameter (line chart with limits), events list. Mock data with one drifting parameter.
- Caps: rows per import and samples per parameter; downsample for charts.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
