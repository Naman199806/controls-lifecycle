# 159 Journeys on the tidy pages, and in CI

Update (Dec 11): brief 162 replaces the flat sidebar with folding sections (Plant, Maintenance, Improve, Parts, Data, Admin) and a "Go to" box. If its PR is merged when you start, write the journeys against it; if not, fetch \`origin/Naman199806/162-Sidebar-sections\` and base your selectors on it, and say so in the PR. Use role and name selectors, not sidebar positions.

Why (goal doc, blocker 3, "the demo must not break in front of a buyer"): the four persona journeys from brief 144 (`tests/browser/specs/journeys/`) walk the pages a line owner, a maintenance manager, a new admin and a night tech use in a pilot. They were written before brief 143 tidied the line pages, and 8 of 13 now fail on main. They are not in CI, so nobody noticed. The app works. The tests point at links that moved.

Own: `tests/browser/specs/journeys/**`, `tests/browser/journeys/**`, `docs/journeys.md`, tests under your own names.

Failures on main (run on 2026-12-10, mock mode, 1440 and 390):
- **Line owner and new admin**: `getByRole('main').getByRole('link', { name: 'Onboard this line' })` is not found. Since 143 it sits in the line's actions menu on Overview (`features/lines/line-overview.tsx`, `lineHubLinks`). Open the menu, then take the link. For the line owner's "Open Results" step, use the Results page from brief 141 (`features/focus/items.ts`, `RESULTS_HREF`) instead of the pilot-tracker stand-in, and close that "Left open" note.
- **Maintenance manager**: `link /^Recurring /` is not found. The line Overview now shows repeat stops as the "biggest loss" card ("what to fix first"). Walk through that card. Repeat stops found in work orders are at `/work-orders/stops` (brief 149).
- **Night tech**: `button 'Ask'` matches two elements, the submit button and the "More · Ask / fault code" tab. Use `{ name: 'Ask', exact: true }`.
- Update `docs/journeys.md` for each step that changed, and remove issues that 143 to 158 fixed.

Then put them in CI: an Integration note with a `journeys` step for `.github/workflows/ci.yml` (browser-mock job, after the mock shards; `--project=journeys --workers=2`). Keep the run under 3 minutes.

Done means all 13 journeys pass locally, twice in a row (no flakes), and `npx playwright test --project=mock` still passes.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, `.github/workflows/**`, and any file another brief owns.
Do not change app code to make a test pass. If a step shows a real bug, write it under "Open questions" in the PR.

## Done means
Read `docs/goal-q1-2027.md` first. Tests only, synthetic data only. Your journeys and `npx playwright test --project=mock` pass; `npm run lint` passes. No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
