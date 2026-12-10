# 147 Weekly pilot check-in: one page for the founder's call with each plant

Why (goal doc; Q1 cohort promise "weekly check-ins with the founder"): every cohort plant gets a weekly call. Today Naman would have to click through five screens to prepare. A pilot is won or lost in those calls: are the success criteria moving, are techs using it, what is blocking.

Own: `packages/rules/src/rules/pilot_week.py` (new), `services/api/src/api/routes/pilot_week.py` (new), `apps/web/features/pilot-week/**` (new), `apps/web/app/admin/pilots/**` (new), tests under your own names. No migration.

- **For each live pilot, per pilot week**: progress on each agreed success criterion (from the pilot plan, brief 116) with this week's value and the trend, the impact so far (brief 140's rule, with its comparability notes), stops logged and how many were handled with Racklore, answers confirmed / rejected / unanswered, data still missing (for example "no stop log since Tuesday"), and the three things to raise on the call.
- "Things to raise" come from fixed rules (criterion off track, usage dropped, data gap, rejected answers above a threshold), each with the record it points to. AI may phrase them; it never decides them.
- `/admin/pilots`: every live pilot, its week, a red / amber / green status from the same rules, and the one-page view per pilot. Print / PDF friendly. Platform admin only.
- A short plain-text version Naman can paste into his own email (Racklore never sends it).
- Tests: each rule, week boundaries, a pilot with no data, a pilot on track.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
