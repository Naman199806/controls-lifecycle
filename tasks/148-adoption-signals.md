# 148 Adoption: are the techs actually using it?

Why (buyer panel: "techs won't open another app at 2 a.m."; goal doc): a pilot only proves anything if the people at the line use Racklore when a stop happens. We need to see adoption per person and per shift, early enough to fix it, without turning it into surveillance.

Own: `packages/rules/src/rules/adoption.py` (new), `services/api/src/api/routes/adoption.py` (new), `packages/store/src/store/adoption.py` (new, read-only queries over existing tables), `apps/web/features/adoption/**` (new), tests under your own names. No migration unless an index is needed (then 0068).

- **Signals from records we already keep**: stops on the line vs stops where someone opened troubleshooting, an answer was confirmed or rejected, or a fix was logged; by shift and by day; median minutes from stop start to first use. Channels counted separately (app, phone, Slack/Teams, floor tablet).
- **Team level by default**: per shift and per role. Per-person view only for the line owner and admins, labelled as coaching, never ranked.
- **Nudges from rules**: a shift with zero use on three stops in a row, a person who signed up and never used it, a channel that fails. Each nudge says what to try (show the QR code at the line, add the Slack channel, a two-minute walkthrough link).
- Feeds brief 147's check-in ("handled with Racklore") through the same function.
- Tests with synthetic stop and usage histories.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
