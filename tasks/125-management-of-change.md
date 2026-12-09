# 125 Management of change: every change to the line is requested, risk-checked, approved and recorded

Why: line owners are accountable for what changes on their line: PLC edits, parameter changes, fixture swaps, new parts. Auditors (IATF 16949, ISO 9001) ask for management-of-change records. Racklore already sees PLC changes (brief 97) and parameters (77); it should own the approval trail.

This brief OWNS: `db/migrations/0055_moc.sql` (moc_request (line, machines, kind: plc | parameter | mechanical | part substitution | procedure, reason, risk notes, linked PFMEA rows, requested by, status: draft | review | approved | rejected | implemented | verified, rollback plan), moc_approval, moc_link (to plc change, parameter change, project, line main revision)), `packages/store/src/store/moc.py` + tests, `packages/rules/src/rules/moc_routing.py` (who must approve, deterministic: safety-related changes need the line owner plus a safety reviewer; PLC changes need a controls engineer; cited to ISO 9001 8.5.6 and IATF 16949 8.5.6.1) + tests, `services/api/src/api/routes/moc.py` + tests, `apps/web/app/lines/[id]/changes/**`, `apps/web/features/moc/**`, `tests/e2e/test_moc.py`, `docs/screenshots/125/**`.

## What it does
- Request a change with reason, affected machines, risk check (links to FMEA rows from brief 106 and shows their RPN), rollback plan.
- Routing from `rules.moc_routing`; uses brief 121 stewards and away mode for cover.
- When a PLC change is detected (brief 97) with no approved MOC, flag it as "unapproved change" on the cockpit and in the change log; never block or touch the PLC.
- Verify step: after implementation, the requester confirms the result; optional KPI check via brief 124 when linked.
- Export an MOC register (CSV and PDF) for audits.

## Done means (specific)
Routing rules tests (safety, PLC, no backup). RLS tests. e2e: request a PLC change → approvals → seeded PLC change detected and linked → verified → register export lists it; an unlinked PLC change is flagged.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
