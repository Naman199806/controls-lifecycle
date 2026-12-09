# 137 Follow-ups from 123-132, and an investor demo tour through the five use cases

This brief OWNS only the files each item names; shared files via integration notes.

1. Cockpit morning digest worker job (brief 123 note): a `send_cockpit_digest` job using the brief 109 schedules; email/Teams card text only, links back to the cockpit. Job kind via integration notes.
2. Troubleshoot route language fields (brief 131 note): accept `language` and `user_locale`; answers in the user's language with citations and part numbers unchanged.
3. `moc_link.project_id` foreign key to `project(id)` (brief 125 note): `db/migrations/0063_moc_project_fk.sql`.
4. `chat_answer` job kind for Teams/Slack answers that outlive the webhook timeout (brief 117 note).
5. Guided tour v2 (`apps/web/features/tour/**`): a "Show me Racklore" tour for investors and buyers that follows the five use cases from brief 133 (tolerate their absence: skip a step whose target is missing), with a reset-demo button. Update `tour.demo.spec.ts`.
6. Demo app: the Home page (`/`) for the demo user shows the line cockpit (already merged in #158); make sure the tour starts there.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
