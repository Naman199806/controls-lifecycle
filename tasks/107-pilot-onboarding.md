# 107 First line live in a day, and the pilot report that sells it

Why: our next 90 days are 3 design-partner lines. Each pilot must go from "here are our files" to a headline result (for example "14 discontinued parts with no spare on a line that costs $25K an hour") in one working day, with no help from us. This brief is the path and the proof.

This brief OWNS: `apps/web/app/onboard/**` (new), `apps/web/features/onboarding/**` (new), `packages/rules/src/rules/line_health.py` (new) + tests, `packages/store/src/store/pilot.py` (new) + tests, `db/migrations/0040_pilot.sql` (tenant tables, RLS: pilot (line, start date, goals, baseline KPIs, cost of downtime per hour), pilot_result (kind, value, evidence ids, confirmed_by)), `services/api/src/api/routes/pilot.py` (new) + tests, `services/api/src/api/reports/line_health/**` (new: PDF + XLSX, deterministic bytes like the sample report), `tests/e2e/test_pilot_onboarding.py`, `docs/pilot/**` (new), `docs/screenshots/107/**`. Call existing importers (PLC/robot/HMI parsers, manuals, spares, work orders, migration center); do not change them.

## Product: /onboard (a checklist for one line)
1. **Name the line and its cost of downtime per hour** (default $25K, editable, with the source shown).
2. **Drop files**, one card each, with a tick when done: PLC project, robot/HMI backups, manuals folder, spares list, CMMS work-order export. Each card says what we read and that we never write back. Skippable; the report shows what is missing.
3. **Review queue**: matches that need a person (machines, parts) in one short list, biggest impact first.
4. **Line health report** (`rules.line_health`, deterministic, every number cited to rows):
   - discontinued or end-of-life parts installed, and how many have no spare on the shelf;
   - top repeat faults (last 90 days of work orders), hours lost, cost at the line's rate;
   - PM gaps: machines with failures and no PM plan;
   - knowledge gaps: machines with no manual or no fault codes;
   - one headline sentence built from fixed templates, never by the AI.
5. **Pilot tracker**: baseline vs now (downtime hours, MTTR, repeat faults), results a person confirms ("found 14 parts", "avoided a 6-hour stop"), exported as a one-page PDF for the plant manager.

## Docs: `docs/pilot/`
`playbook.md` (day 1 / week 1 / week 4 checklist, success criteria agreed up front, what we need from the plant), `one-pager.md` (what a plant gets, what we never do).

## Done means
Rules tests with synthetic data for every report section and the headline templates; store/API tests incl. RLS; report bytes stable across runs; e2e: onboard a line from synthetic files → report shows parts with no spare and repeat faults with cost → confirm a result → pilot PDF. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (107-111) owns. Exception: brief 111 owns `services/api/src/api/core/auth.py` this wave.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
