# 128 Line main everywhere: answers, floor app and machine pages read the line's official knowledge, and lines get their own members

Why: brief 121 built line main. Its integration notes 7 and 9 and its open question on line access are still open.

This brief OWNS: `db/migrations/0057_line_members.sql` (line_member (line, user, role: owner | engineer | maintenance | operator | viewer | contractor, until date for contractors); RLS so line main is readable by line members, with a tenant setting "everyone in the plant can read every line" defaulting to on so nothing breaks), `packages/store/src/store/line_members.py` + tests, `services/api/src/api/routes/line_members.py` + tests, the answer-source wiring inside `packages/ai` troubleshooting, the Teams/Slack answer path (brief 117) and the floor machine card (brief 110), `apps/web/features/line-members/**`, `apps/web/app/lines/[id]/members/**`, the floor app's offline cache for line main items, `tests/e2e/test_line_main_everywhere.py`, `docs/screenshots/128/**`.

## What it does
- Troubleshoot AI, Teams/Slack bot and the floor card call `line_hub.answer_sources` first; never another person's draft; the asker's own draft is labelled "draft".
- Machine page shows "Line main for this machine" (link via integration notes for the machine page file).
- Line members page: add people to a line with a role; contractors get an end date and lose access after it.
- The floor app keeps the line's main items for its machines offline (brief 110 cache).

## Done means (specific)
AI tests with FakeLLM proving source order and draft labelling. RLS tests for line membership and contractor expiry. e2e: a contractor reads line main until their end date, then cannot.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
