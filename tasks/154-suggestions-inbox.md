# 154 One suggestions inbox: scheduled analyses across the line, accept or reject

Why: our AI and rule outputs (problem reports, PM optimiser, spares, shift handover, what changed) live on separate pages. MaintainX's Smart Hub runs skills on a schedule into one inbox of cards; ours runs across the whole line, cites its records, and lives in the existing Review queue. Source: `MaintainX and Racklore, side by side` (Dec 10), which compares MaintainX's AI features with ours. Take the insight, not the method: a fixed rule computes, AI only explains with sources, a person confirms, read-only toward plant systems.

Own: `packages/rules/src/rules/suggestions.py` (new), `services/worker/src/worker/jobs_suggestions.py` (new), `services/api/src/api/routes/suggestions.py` (new), `packages/store/src/store/suggestions.py` (new), `db/migrations/0070_suggestions.sql` (new), `apps/web/features/suggestions/**` (new), tests under your own names.

- **A suggestion** = kind, line, title, one-sentence why, the records it cites, the proposed action, status (open, accepted, rejected with reason, expired). Migration 0070, RLS like other tenant tables.
- **Producers (scheduled, weekly per line, plus on demand)**, each a thin adapter over what exists: repeat stops worth a problem report (brief 89), PMs to change (brief 94, and 156 when merged), spares at risk (brief 61), what changed this week (cockpit, 157 when merged). Each adapter decides with existing rules; AI may phrase the title only.
- **Inbox**: a "Suggestions" filter in the Review queue (`/review`), grouped by line, newest first; accept opens the right page with the action pre-filled; reject asks why. Nothing changes until a person acts.
- Job kind `run_suggestions` and a weekly beat entry are Integration notes (KINDS and the worker app are shared).
- Tests: each adapter on synthetic data, dedupe (the same finding is not suggested twice while open), expiry, accept and reject.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
