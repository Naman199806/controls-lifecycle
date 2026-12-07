# 60 Guided demo tour (investor mode)

Why: a 2-minute guided walk through the demo for investor and pilot meetings.

Own: `apps/web/features/tour/**` (new), `apps/web/components/**` (to mount the tour and add a "Take the tour" entry; keep every existing export), `apps/web/app/layout.tsx`, `docs/screenshots/60/**`.

- 6-8 steps across real screens in mock mode: dashboard risk tiles → top risk → device page (lifecycle with source, rule verdict, migration plan) → review queue (AI suggestion needs a person) →
  report export → walkdown on phone. Each step: a short title, one or two plain sentences, Next/Back/Exit, step count. Highlights the target element (spotlight with focus ring), scrolls it into view, navigates between pages.
- No external tour library unless it is small and accessible; keyboard (Esc, arrows), screen-reader friendly (live region), works at 390px (bottom sheet instead of popover).
- Starts from `?tour=1` or a "Take the tour" button on the dashboard/sidebar in mock mode only. Remembers "seen" in localStorage (try/catch). Never shown when a real API is configured unless started by hand.
- Unit tests for the step machine; one Playwright spec in `tests/browser` that runs the tour end to end (add only new spec files there).

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, and any file another wave-13 brief owns. You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility, risk or quantities. Commit, push, open the PR. Final report under 200 words.
