# 143 One clear hierarchy, tidy pages: Plant > Line > Machine, the answer first

Why (Naman, Dec 10; goal doc blocker 4): every demo call starts with a plant manager looking at a screen. Today many pages put every number, table and badge on screen at once. A line owner should understand each page in five seconds. Brief 141 cut the menu to five items; this brief tidies what is on the pages.

Inspiration (Naman, Dec 10, from MaintainX, which he likes: do not copy it): everything sits in one hierarchy, a list and the selected item side by side, and each asset page has three tabs (Insights, Details, History) that hold everything about that asset. Today our line has 5 sections and 25 sub-pages and a machine has 16; that is the sprawl to fix.

## The hierarchy
- **Plant > Line > Machine > Component**, shown as a breadcrumb on every page, and every record (stop, work order, project, change, part) shows the chain it belongs to and links up it.
- **Line page, four tabs**: **Overview** (the answer: status now, at most three numbers for the week against the baseline, open stops, the biggest loss and what is being done), **Equipment** (the machine tree with a status dot each; selecting a machine opens it beside the tree, list and detail side by side, like a panel view), **Work** (one list of stops, work orders and PMs due for this line, filtered by chips: open, mine, this week, by machine), **Improve** (KPIs and losses, projects, changes).
- Everything else the line has today (library, FMEAs, DOE, designs, SOPs, skills, safety, roadmap, sourcing, OEM, simulate, readiness, accuracy, members, meeting, shift report, live) moves under a single **More** menu on the line, grouped, still one click away. Nothing is removed; every old URL still works or redirects.
- **Machine page, three tabs**: **Now** (status, stops on this machine over 30 days as one small chart, open work, and "Ask about this machine" with cited answers), **Parts and documents** (its parts with spare count, bin and lifecycle status, manuals, the PLC program, sub-assemblies), **History** (one timeline merging stops, work orders, fixes, PLC changes and part swaps, newest first, filterable by kind). The machine's other pages today (fault trace, process, retrofit, LOTO, performance, knowledge) move under its **More** menu.
- Where we differ from a CMMS on purpose: we are line-first (the line owner's question leads), answers appear inline with their sources, and we never write back to the plant's systems.
- If brief 141's pilot focus is on, its five sidebar items still lead; this brief is about what is inside the line and machine pages.

Own: `apps/web/features/lines/tabs.ts` (this brief owns it), `apps/web/app/lines/**`, `apps/web/app/machines/**`, `apps/web/components/ui/**` (shared primitives: add, do not break), `docs/design-system.md`, `docs/page-audit.md` (new), and the page and feature folders you change (list them in the PR). Start after brief 141 is merged (`git merge origin/main`).

- **Audit first**: for every page a line owner, tech or maintenance manager reaches in two clicks, write one line in `docs/page-audit.md`: the one question the page answers, what is on screen today, what moves under "Show details", what goes. Screenshot each page before (1440 and 390).
- **Rules, added to `docs/design-system.md`** and applied to every page in the audit:
  - The answer to the page's question is the first thing on screen, in one sentence or one number with its unit and period ("62 minutes lost to stops this week, down from 95").
  - At most three key numbers above the fold. Everything else under a "Show details" disclosure or a tab.
  - One primary action per page. Secondary actions in a menu.
  - Plain words: no internal terms (no "proposal", "extraction", "ingest" in titles); say what it is for the person.
  - Empty states say what to do next and link to it.
  - Badges only where they change what someone does.
  - Same layout order on every page: header with the question, the answer, the main list, details.
- Add the shared pieces you need (a `KeyNumber`, a `Details` disclosure, a page-question header) to `components/ui` and use them, so the rules hold on new pages too.
- Do not remove any feature or route: move, collapse or relabel only.
- After screenshots for every page in the audit, embedded side by side in the PR.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
