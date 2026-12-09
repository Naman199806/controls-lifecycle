# 136 Case study builder: a pilot's measured results become a one-page case study the plant approves

Why (investor call, Dec 9): "Data / case study." When a pilot ends, Racklore already has the numbers (brief 107 pilot report, brief 124 project impact). Turn them into a case study in minutes, never published without the plant's written approval.

This brief OWNS: `db/migrations/0062_case_study.sql` (case_study: tenant, pilot plan, title, anonymized flag, plant display name, metrics snapshot jsonb with sources, quote text and quote approver, status: draft | sent for approval | approved | published | withdrawn, approval record), `packages/store/src/store/case_studies.py` + tests, `packages/rules/src/rules/case_study.py` (which metrics may be shown: only measured ones with a data window; never estimates) + tests, `services/api/src/api/routes/case_studies.py` + tests, `packages/reports/**` case study template (PDF, one page), `apps/web/app/settings/case-studies/**`, `apps/web/features/case-studies/**`, `tests/e2e/test_case_study.py`, `docs/screenshots/136/**`. Landing customers page loader changes go in integration notes (brief 119 owns it).

## What it does
- Pull the pilot's measured results: faults solved, median time to fix before and after, repeat stops, discontinued parts found, OEE change with its window.
- Anonymized by default ("a packaging plant in the Southeast"); the plant name only with explicit approval.
- A quote only in the approver's own words, saved with who approved it and when.
- Approval flow: send for approval (a signed link to the plant contact), approve or request changes, then publish to the references library (brief 119) and the landing customers page.
- Withdraw at any time; withdrawn studies disappear from the site.

## Rules
No invented numbers, quotes or logos. Demo-data tenants cannot publish.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
