# 156 PM audit: failures despite PM, and PMs that never find anything

Why: MaintainX's PM Plan Auditor checks one asset at a time for PM completion, failures despite PM, PMs that find nothing, and OEM intervals. Ours runs on every machine of the line inside the PM optimiser (brief 94), with fixed rules and the records behind each flag. Source: `MaintainX and Racklore, side by side` (Dec 10), which compares MaintainX's AI features with ours. Take the insight, not the method: a fixed rule computes, AI only explains with sources, a person confirms, read-only toward plant systems.

Own: `packages/rules/src/rules/pm_audit.py` (new) + tests, the PM optimiser's feature folder and route (extend; list files in the PR), `apps/web/features/pm-audit/**` (new), tests under your own names. No migration.

- **Flags per machine**, each a rule with its evidence: PM completion below 80% in 90 days; a corrective stop within 7 days after a completed PM on the same machine for a fault the PM's tasks cover ("failure despite PM"); a PM completed 6 or more times in a row with no finding and no part used ("PM that never finds anything", suggest stretching the interval); a PM interval longer than the OEM interval only when a manual page states it (cite the page; otherwise "OEM interval not found").
- **Line view**: one table, machine by machine, with the flags and a suggested change; feeds brief 154's inbox as an adapter when merged.
- AI never decides a flag; it may summarise the table in two sentences with the flags it cites.
- Tests on synthetic PM and stop histories for each rule, and a manual with and without an interval.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
