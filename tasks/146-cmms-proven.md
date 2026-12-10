# 146 CMMS connections, proven: from sample data to real accounts

Why (Naman, Dec 10: run alongside the CMMS with near one-click setup): live read-only connections exist for MaintainX and Fiix (brief 81), and file imports recognise Maximo, SAP PM, UpKeep, Limble and eMaint exports (briefs 53, 118). The live connections were built against invented fixtures and have never touched a real account. Before a pilot depends on them, they must be proven, and setup must be as close to one click as each vendor allows.

Own: `packages/store/src/store/integrations.py`, `services/api/src/api/routes/integrations.py`, the CMMS client modules and their tests, `apps/web/app/settings/integrations/**`, `apps/web/features/integrations/**`, `docs/integrations/cmms.md`, `scripts/cmms_check.py` (new), `tests/e2e/test_cmms_*.py` (new).

- **Check against the current public API docs** of MaintainX and Fiix (note the date checked and the URL for every field mapping) and fix any field, auth or pagination difference. Mark anything you could not confirm.
- **`python scripts/cmms_check.py --vendor maintainx`** (and fiix): run by Naman with a trial account's key in his own environment variable. It makes read-only GET calls only, prints counts and the first record's field names (never values, never the key), and says whether our mapping covers them. This is how we prove a connection without putting keys in the repo or in chat.
- **Setup in the app**: one screen per vendor with exactly what to click in that vendor's admin to create a read-only key (from their docs), a paste box, a "Test connection" button that runs the same check, and a clear message for each failure (wrong key, no permission, rate limited, wrong region or URL).
- **Read-only guaranteed**: a test asserts every client exposes no write methods and only sends GET.
- **Everything else is a file**: for Maximo, SAP PM, UpKeep, Limble and eMaint, the setup screen shows how to export the right report from that system (from vendor docs), and the upload recognises it. List which vendors have a live connection and which are file-only in `docs/integrations/cmms.md`.
- Do not add new vendors' live connections in this brief; that waits for a plant that needs one.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
