# 123 Line owner cockpit: one screen that says how the line is doing and what to do today

Why (founder, Dec 8): Racklore is the AI partner for line owners: run your line from one place. The buyer panel valued the line-owner pitch about 50% higher than the old one, so the product must open on the line owner's day, not on a list of features.

This brief OWNS: `apps/web/app/lines/[id]/page.tsx` (the line overview), `apps/web/features/cockpit/**` (new), `packages/rules/src/rules/today.py` (new) + tests, `packages/store/src/store/cockpit.py` (new, read-only queries over existing tables) + tests, `services/api/src/api/routes/cockpit.py` (new) + tests, `packages/reports/**` digest template if the package exists (otherwise `services/worker` digest job via integration notes), `tests/e2e/test_line_cockpit.py`, `tests/browser/specs/cockpit.spec.ts`, `docs/screenshots/123/**`. No migration.

## The screen (line overview)
1. **Line health strip**: OEE today, this week and the target (from brief 75/113 data); availability, performance and quality with the trend; a red/amber/green state from fixed thresholds.
2. **Top 3 losses this week** in minutes and in dollars (cost per downtime hour from line settings), each linked to its machine and fault history.
3. **Do today**: a ranked list of at most 7 items, ranked by `rules.today` (deterministic, every item says why it is there): open incidents on this line, reviews waiting for me (brief 121), PMs due, discontinued parts with no spare (risk), project milestones due (brief 124 if merged; tolerate absence), actions from the last daily meeting.
4. **Projects** card: the line's open projects with status (read from brief 124 tables when present; hide the card when not).
5. **What changed**: line main changes, PLC changes, parameter changes this week.
6. Empty states that say exactly which data to connect or upload to fill each card.

## Morning digest
The same content as a short email/Teams card at the owner's shift start (reuse brief 109 schedules). One screen, no attachments, links back to the cockpit.

## Done means (specific)
Rules tests for ranking (ties, missing data, max 7). Store tests on Postgres. API tests. e2e: seed a line with losses, a waiting review, a PM due and a discontinued part → cockpit lists them in the right order with reasons. Browser test at 1440 and 390.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
