# 118 No cleanup needed: results on day one from the plant's messy CMMS export, as it is

Why (buyer panel rerun, Dec 8 2026, same 20 simulated plant buyers): price is no longer the blocker (nobody rejects $6K for the first line) and 18 of 20 would consider the free pilot, but trust is still the top reason to say no (9), habit doubled (6: "a second system next to my CMMS", "techs won't open another app at 2 a.m."), the IT/OT review would eat the 30-day pilot, messy data sounds like months of setup, and the $12K plant cap now reads as too expensive next to $6K per line. This brief fixes "our data is a mess, it will take months".

This brief OWNS: `packages/parser/src/parser/messy/**` (new: tolerant readers and normalisers) + tests, `packages/rules/src/rules/repeat_faults.py` (new) + tests, `packages/rules/src/rules/line_health.py` (extend, brief 107's), `packages/store/src/store/failure_codes.py` (new) + tests, `db/migrations/0050_failure_codes.sql` (tenant tables, RLS: failure_code_map (raw text pattern → failure code, source: suggested | confirmed), machine_alias (raw name → machine, confirmed_by)), `services/api/src/api/routes/day_one.py` (new) + tests, `apps/web/features/onboarding/**` (extend), `tests/fixtures/messy/**` (synthetic, deliberately ugly), `tests/e2e/test_day_one.py`, `docs/screenshots/118/**`.

## Work
1. **Read anything**: CSV and XLSX with junk header rows, merged cells, mixed date formats, mixed units, Excel serial dates, duplicated rows, free-text machine names ("Rbt 4", "ROBOT-04", "robot four") and free-text descriptions. Never ask the plant to clean the file first.
2. **Machine matching**: fuzzy match raw names to machines with a score; high scores apply automatically and are listed; low scores go to one short review list, biggest impact first. Confirmed aliases are saved and reused.
3. **Repeat faults without failure codes** (`rules.repeat_faults`, deterministic): group work orders by normalised description, fault codes found in text, machine and part numbers; suggest a failure-code map; a person confirms. This replaces brief 107's description-only grouping (its open question).
4. **Day-one report**: within one upload, show what we found with what we have: discontinued parts with no spare, top repeat faults with hours and cost, and "what more data would add", each number cited to rows. Missing data never blocks the report.
5. **Baseline**: if the export has fewer than 90 days before the pilot start, the report says so and uses what is there (brief 107's open question).

## Done means
Parser tests on each ugly fixture; rules tests for grouping and matching with hand-checked expected groups; store/API tests incl. RLS; e2e: upload a messy synthetic CMMS export and a messy spares sheet → day-one report with repeat faults and parts with no spare, nothing cleaned by hand. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (116-120) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
