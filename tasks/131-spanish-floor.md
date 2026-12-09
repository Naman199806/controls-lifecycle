# 131 Spanish on the floor: the floor app, troubleshooting answers and alerts in the tech's language

Why: many US plant technicians and operators work in Spanish first. A fix they can read fast at 2 a.m. is the whole point.

This brief OWNS: `db/migrations/0060_locale.sql` (user preference locale: en | es; tenant default), `apps/web/lib/i18n/**` (new, tiny message catalog, no heavy library), Spanish catalogs for the floor app (brief 110 screens), the troubleshoot answer view and alert texts, `packages/ai` answer language parameter (answers in the user's language; citations and part numbers unchanged; manual quotes stay in the source language with a translated gist labelled as such), `tests/e2e/test_spanish_floor.py`, `docs/screenshots/131/**`.

## Rules
- Safety text (LOTO steps, warnings) is shown in the source language AND the translation, never only a machine translation.
- Part numbers, tag names and PLC addresses are never translated.
- Glossary file for plant terms (`data/glossary/es.yml`) reviewed by a person; tests check glossary terms are used.

## Done means (specific)
Catalog completeness test for the floor screens. FakeLLM tests for answer language and safety-text rule. Screenshots of the floor app in Spanish at 390.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
