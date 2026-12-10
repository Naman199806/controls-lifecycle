# 149 No stop log? Find the stops in the work orders

Why (goal doc: the impact number is measured from the plant's own history): many plants never log stops separately. Their only record of a breakdown is a CMMS work order ("Filler down, jammed star wheel", opened 02:14, completed 03:05). Without a stop log the baseline is empty and the pilot cannot show downtime recovered.

Own: `packages/rules/src/rules/stops_from_work_orders.py` (new), `packages/rules/tests/test_stops_from_work_orders.py` (new), `services/api/src/api/routes/derived_stops.py` (new), `apps/web/features/derived-stops/**` (new), `docs/impact-method.md` (add a section; brief 140 created it), tests under your own names. No migration (derived stops are stored as stops with a source flag only if that column exists; otherwise write it as an Integration note).

- **Rules decide** which work orders were breakdowns: type or priority fields (corrective, emergency, breakdown), words in the title and notes in English and Spanish (down, stopped, jam, fault, tripped, no arranca, parado), opened outside a PM schedule, and an asset on the line. Each match keeps the reason.
- **Duration**: from fields in order of trust (downtime field, then started/completed, then opened/completed with a cap), and the method used is recorded per stop. Overlapping work orders on the same machine merge.
- **A person confirms** the derived list once in a review screen (rule, reason, duration method, include / exclude), then it feeds brief 140's impact rule like any stop log.
- Labelled everywhere as "stops found in work orders" so nobody mistakes it for a stop log; the pilot report says which method was used.
- Synthetic fixtures: MaintainX-, Fiix- and Maximo-style exports with mixed breakdown and PM work orders, Spanish notes, overlaps, missing completion times.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
