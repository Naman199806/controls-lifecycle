# 144 Persona journeys: test the app the way a person uses it

Why (Naman, Dec 10): the browser suite already clicks every button on every page (dead buttons, broken links, lost focus), and brief 139 rehearses a pilot through the API. Nothing yet walks a real person's day through the screens and checks that it makes sense: that the next step is findable, that the numbers agree from page to page, that nothing dead-ends.

Own: `tests/browser/specs/journeys/**` (new), `tests/browser/journeys/**` (new helpers), `docs/journeys.md` (new), and small fixes in feature folders where a journey breaks (list each in the PR; shared files as Integration notes, including the playwright config entry).

- **Write each journey as a short story first** in `docs/journeys.md`, then as a Playwright spec on the mock build, at 1440 and at 390:
  1. **Line owner's morning**: open Home, see last 24 hours and the week, open the biggest loss, see what is being done, open Results, export the one-page summary.
  2. **Tech at 2 a.m., phone width**: a stop alert arrives, open it, troubleshoot the fault code, check the cited manual page, find the spare and its bin, log the fix, confirm or reject the answer.
  3. **Maintenance manager's week**: repeat stops, open work, parts at risk, review queue, approve one item, see it reflected where it appears.
  4. **New plant admin, day one**: sign in, add a line, upload a messy work-order export, see the day-one report, invite a tech.
  5. **Investor demo**: take the tour start to finish, then reset the demo.
  6. **Founder**: pipeline, a letter of intent, a case study draft.
- **Checks on every step**: the next action is visible without scrolling more than one screen, the same number shows the same value on every page it appears (assert, for example, that this week's lost minutes on Home equal the Results page), no step needs the URL bar, Back returns where you were, and no console errors.
- A run prints a journey table (step, pass/fail, screenshot path). Failures get a screenshot.
- Fix what breaks, smallest change each. List every break found, fixed or left open.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
