# 56 Alerts and weekly digest

Why: brings users back every week. Starts after one of 52-55 merges.

Own: `packages/store/src/store/alerts.py` (new), `db/migrations/0013_alerts.sql`, `services/worker/src/worker/jobs_alerts.py` (new), `services/api/src/api/routes/alerts.py` (new),
`apps/web/features/alerts/**`, `apps/web/app/alerts/**`, `tests/e2e/test_alerts.py`.

- Alert when a device in the tenant's installed base changes lifecycle status (confirmed facts only), a spare drops to zero, or a risk score crosses a threshold.
- In-app alert list with unread count; weekly digest email (provider behind an interface, console provider in dev/tests, no real sending in tests). Per-user opt-out.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (router registration), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `apps/web/components/**` (nav), `docs/error-codes.md`. Register your router/scope/job kind in your own tests with a local app or fixture.
You may regenerate `contracts/openapi.json` and `apps/web/lib/api/schema.d.ts`; Claude regenerates them again when merging.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario in `tests/e2e/` for the new capability. UI follows `docs/design-system.md` (tokens, primitives, four states, 390px, trust labels) with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility or risk. Commit, push, open the PR. Final report under 200 words.
