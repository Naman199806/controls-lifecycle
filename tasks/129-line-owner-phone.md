# 129 Line owner on the phone: the right alert when the line needs them, and approvals in one tap

Why: line owners are on the floor, in meetings and sometimes away. They need to know when the line is down longer than normal and to approve reviews and changes without opening a laptop.

This brief OWNS: `db/migrations/0058_alerts.sql` (alert_rule (line, kind: line down over N minutes | OEE below target for a shift | unapproved PLC change | review waiting over N hours | critical spare below minimum, channel, quiet hours, escalate after), push_subscription, alert_event), `packages/rules/src/rules/alerting.py` (deterministic: thresholds, quiet hours, escalation to the backup steward, no duplicate alerts within a window) + tests, `packages/store/src/store/alerts.py` + tests, `services/api/src/api/routes/alerts_rules.py` + tests, a worker job for evaluating rules (kind name in integration notes), web push in `apps/web/features/alerts-mobile/**` (PWA service worker additions under that folder), `apps/web/app/me/alerts/**`, `tests/e2e/test_alerts.py`, `docs/screenshots/129/**`.

## What it does
- Sensible defaults per role; the owner can change thresholds and quiet hours.
- Alerts deep-link to the incident, review or MOC; approve or request changes from the phone screen (brief 121 and 125 actions).
- Escalate to the backup steward when the owner is away or doesn't respond.
- Never more than one alert per event; a daily cap per person.

## Done means (specific)
Rules tests (thresholds, quiet hours, escalation, de-duplication). e2e: seeded 40-minute stop → one alert to the owner → no response in 15 minutes → backup alerted → approve a review from the mobile view.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
