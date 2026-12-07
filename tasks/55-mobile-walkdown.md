# 55 Mobile walkdown mode

Why: covers machines with no PLC file (presses, welders, drives) and keeps data true to what is really in the cabinet.

Own: `apps/web/app/walkdown/**` (new), `apps/web/features/walkdown/**` (new), `packages/store/src/store/walkdowns.py` (new) + tests,
`db/migrations/0012_walkdowns.sql` (new, RLS), `services/api/src/api/routes/walkdowns.py` (new) + tests, `tests/e2e/test_walkdown.py`, `docs/screenshots/55/**`.

- Phone-first flow (390px is the primary design): pick plant → line → machine → cabinet/rack (grouped from device parent/chassis; "Unassigned" bucket) → device cards one at a time.
  Per device: Confirm, Wrong part (enter seen catalog number), Missing, Add nameplate photo (reuse the existing extract_nameplate job, result labelled AI suggestion · needs review), Spares on shelf count, note.
  "Add device" for parts with no PLC data. Progress bar per machine. Big tap targets, one-handed.
- Observations are stored separately with provenance (user, time, walkdown id). They never overwrite imported PLC data; the device page shows "Seen in walkdown" next to "From PLC file" when they differ.
- Offline-tolerant: queue observations locally (try/catch around storage), sync when back online, show pending count, no duplicate on retry (client-generated ids, idempotent API).
- Endpoints: start walkdown, record observation (batch), finish, list. Scopes `plant:read` / `plant:write`. Mock mode works end to end.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (router registration), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `apps/web/components/**` (nav), `docs/error-codes.md`. Register your router/scope/job kind in your own tests with a local app or fixture.
You may regenerate `contracts/openapi.json` and `apps/web/lib/api/schema.d.ts`; Claude regenerates them again when merging.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario in `tests/e2e/` for the new capability. UI follows `docs/design-system.md` (tokens, primitives, four states, 390px, trust labels) with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility or risk. Commit, push, open the PR. Final report under 200 words.
