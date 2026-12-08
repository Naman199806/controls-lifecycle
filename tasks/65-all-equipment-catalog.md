# 65 All-equipment catalog and risk

Why: Racklore must cover every asset (compressors, tools, instruments, robots, drives, pneumatics), not only PLC modules.

Own: `packages/store/src/store/catalog.py` + `machines.py` + tests, `packages/rules/src/rules/risk.py` + `packages/rules/data/risk_weights.yml` + tests,
`packages/rules/src/rules/taxonomy.py` (new: loads `data/taxonomy/equipment.yml`), `apps/web/features/plants/**`, `apps/web/features/installed-base/**`, `apps/web/lib/mock*.ts`, `tests/e2e/test_equipment_risk.py`, `db/tests/**` (add a sync test), `docs/screenshots/65/**`.

- **Taxonomy**: `rules.taxonomy` loads the YAML; a test checks it matches the CHECK constraints in migration 0015 (machine, machine_profile, catalog_part). Store validates categories against it.
- **Machine-level lifecycle**: a whole machine (e.g. Atlas Copco GA37, FANUC R-2000iC) can be a catalog part with category `equipment`, so it gets lifecycle records, successors and sources like a module does. Store helpers for that, tenant-read.
- **Risk for non-PLC assets**: score a machine from its own lifecycle status + its key spare parts + failure history + criticality, with cited reasons; PLC-module scoring unchanged (regression test with today's scores). Weights in YAML, version bumped.
- **Web**: category labels and simple icons on machine lists/pages, a category filter on installed base, and mock data that includes a compressor, a robot, a CNC machine, a torque tool and a measuring instrument next to the PLC cells (vendors in full names). Demo must look like a whole plant, not only a controls cabinet.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (only brief 63 may edit it), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/**` (nav), `data/taxonomy/equipment.yml` and `db/migrations/0015_all_equipment.sql` (already merged: use them, do not change them).
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only, no real customer data). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms in the review queue, fixed rules decide. No LLM or network in tests (FakeLLM, fake fetchers). Commit, push, open the PR. Final report under 200 words.
