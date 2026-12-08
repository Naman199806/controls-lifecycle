# 70 Equipment risk end to end

Why: score_equipment exists in rules, but the API and pages still score only PLC modules. Whole machines must show risk on the dashboard, plant and machine pages.

Own: `services/api/src/api/routes/machines.py` + `schemas/machines.py` + tests, `services/api/src/api/routes/risk.py` + `schemas/risk.py` + tests,
`packages/store/src/store/machines.py` + `models.py` (add category/oem/model to Machine) + tests, `packages/store/src/store/risk_scores.py` + tests,
`apps/web/components/dashboard/**`, `apps/web/app/machines/[id]/page.tsx`, `apps/web/features/risk/**`, `tests/e2e/test_equipment_risk_api.py`, `docs/screenshots/70/**`.

- Machine API carries `category`, `oem`, `model` (create, update, list, get). Validated against the taxonomy.
- Machine-level lifecycle: when a machine's oem+model matches a catalog part with category `equipment`, its confirmed lifecycle is used (store.catalog.latest_lifecycle).
- `POST /machines/{id}/risk/refresh` also stores a machine-level score from `score_equipment` (own lifecycle + key spare parts from manual parts lists + failure history + criticality), with cited factors; `GET /machines/{id}/risk` returns both the machine score and its parts.
- Dashboard "Top risks" mixes machines and parts, each labelled; stat tiles count machines and parts separately. Machine page shows the machine's own status pill and score next to its parts table.
- PLC-module scores unchanged (regression test). Mock data covers the non-PLC machines.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `data/taxonomy/equipment.yml`, and any file another wave-15 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms, fixed rules decide. No LLM or network in tests. Commit, push, open the PR. Final report under 200 words.
