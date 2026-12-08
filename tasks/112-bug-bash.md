# 112 Bug bash: find every broken page, link, button and state, fix them, and keep them fixed

Why: the founder is finding bugs while clicking around. A crawl of 450 pages in mock mode found dead links (fixed in PR #126) and one layout bug, but a crawl only follows links. Forms, buttons, filters, empty states and the live API path have not been audited. Pilots start soon; a plant manager who hits a broken button stops trusting the answers too.

Runs AFTER briefs 107-111 are merged (it touches pages across the app). This brief OWNS: `tests/browser/specs/audit-*.spec.ts` (new), `tests/browser/audit/**` (new), `docs/qa/**` (new), and fixes in any feature or page file that has a bug (keep each fix small; list every file in the PR). It may NOT change API contracts, migrations or shared shell files except to fix a bug, and must list those under Integration notes.

## Work
1. **Permanent crawl in CI** (`audit-crawl.spec.ts`, mock project): start at every route under `apps/web/app`, follow every internal link, and fail on console errors, page errors, same-origin 4xx/5xx, Next.js 404 pages, "undefined", "NaN", "[object Object]", "Invalid Date", page-level horizontal scroll, and an empty main. Run at 1440, 768 and 390 px wide. Budget it under 8 minutes (shard if needed).
2. **Interaction audit** (`audit-interactions.spec.ts`): on each page, click every enabled button and menu item that does not delete or send, open every dialog and close it, change every filter and select, and submit every form with valid and with empty input. Fail on errors, dead buttons (nothing happens), dialogs that cannot close, and focus lost.
3. **Live path audit**: run the same flows against the real API (e2e stack with Postgres), not only mock data. List mismatches between the mock and the API (missing fields, different shapes).
4. **Known bug: FMEA editor scrolls the whole page sideways by about 889 px** (`/lines/line-a1/engineering/fmea/<id>`, mock mode, 1440 px). The wide table sits inside `overflow-x-auto`, yet `document.documentElement.scrollWidth` is 2329. Find the cause and fix it so only the table scrolls.
5. **Empty states**: every empty state names the next action and links to it. On machine Performance with no KPI data, say "Connect this line's MES or PLC (Settings › Integrations)" as well as "import a file" (see brief 113).
6. **Write it up**: `docs/qa/bug-bash-2026-12.md` lists every bug found (page, steps, severity, fixed in which commit) and anything left open, with the reason.

## Done means
The crawl and interaction specs pass in CI on the merged app; every bug in the list is fixed or written up with a reason; lint/test/build/check:api; browser suites green. Screenshots of before and after for visual bugs.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (112-115) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.

## Also finish these loose ends from the 107-115 merges (PRs #131, #132)
- Login page: SSO button from `GET /auth/sso/discover` (brief 111, note 5); hide the password field when SSO is enforced.
- Bulletin alerts in the main Alerts inbox (`service_bulletin` kind; brief 108).
- Machine and line pages: "Onboard this line" (`/onboard?line=`), "Open on the floor" and "Labels" links (briefs 107, 110).
- Machine Performance copy: "from MES exports" becomes "from this line's live connection or MES exports" (brief 113); troubleshoot prefills from `?fault=`.
- "Connection down" alerts delivered through notifications (briefs 109 and 113).
- `<ViewInCopia>` on troubleshoot rung citations and PLC changes; `<SparetechFacts>` on spares and risk; partner proposals in /review (brief 114).
- Pilot tracker evidence posts to plan criteria; co-branded line health report for referred plants (briefs 107 and 115).
- `services/collector/Dockerfile` from `docs/connect/collector.md`; CI `perf` job from `tests/perf/README.md`.
