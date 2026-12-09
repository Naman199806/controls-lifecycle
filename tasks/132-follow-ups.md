# 132 Follow-ups and API gaps from briefs 112-121

Why: small items noted at merge time. Each is small; together they remove rough edges a pilot plant would hit.

This brief OWNS only the files each item names; for shared files use integration notes.

1. `GET /plants/{id}/storerooms` and coverage when a plant has no storeroom yet (bug bash 112).
2. Pilot route creates pilots as `proposed`, not active, until IT sign-off (brief 116).
3. QR redirect `/q/{code}` resolves machine QR codes (brief 117), plus the CopyRackloreLink button on machine pages (integration notes for the page file).
4. `chat_answer` job kind for Teams/Slack answers that take longer than the webhook timeout (brief 117; KINDS change via integration notes).
5. Landing: footer and nav link to Customers and About consistently; `customers.js` loader only on the customers page.
6. Member removal returns 409 `LINE_HUB_HANDOVER_REQUIRED` with a link to `/workspace/handover` in the admin UI (API side done in the 121 merge; show it in the UI).
7. Promote `DiffView` from `features/line-hub/shared.tsx` to `components/ui` (brief 121 note).
8. Crawl test runtime: split `audit-crawl.spec.ts` by route group so each test stays under 6 minutes.

## Done means (specific)
A test for each item. Browser crawl passes in CI within its time budget.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
