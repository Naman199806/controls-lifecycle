# 109 Scheduled reports and notifications: the right summary reaches each role

Why: the line owner, the manager and maintenance each want a different summary at a different time, in the channel they already read. Today reports exist only when someone opens the app.

This brief OWNS: `services/worker/src/worker/schedules/**` (new) + tests, `packages/store/src/store/notifications.py` (new) + tests, `db/migrations/0042_notifications.sql` (tenant tables, RLS: notification_pref (user, kind, channel, schedule, quiet hours), notification_delivery (log, status, error)), `services/api/src/api/routes/notifications.py` (new) + tests, `packages/ai/src/ai/features/digest.py` (new: AI writes the summary text from fixed numbers, cites them; FakeLLM in tests), `apps/web/app/settings/notifications/**` (new), `apps/web/features/notifications/**` (new), `tests/e2e/test_notifications.py`, `docs/screenshots/109/**`.

## Work
1. **Kinds**: end-of-shift report (auto, to the next shift and the line owner), daily line digest (line owner), weekly plant story (manager: KPIs plus the story behind them), "my work today" (maintenance, 6 am), alerts (immediate: critical fault, bulletin, spare below minimum), monthly OEM stats (OEM portal users).
2. **Channels**: in-app, email (SMTP settings per tenant), Microsoft Teams and Slack incoming webhooks. Outbound only; nothing reads back. Fakes in tests, no network.
3. **Defaults by persona** (from brief 104), editable per user; quiet hours; one digest instead of many alerts when more than 5 fire in an hour.
4. **Voice data**: entries created by the voice button carry `data.via = "voice"` and the digest counts them.
5. **Delivery log** for admins: sent, failed, retried; a failed webhook never blocks the job.

## Done means
Worker tests for each schedule with a frozen clock; store/API tests incl. RLS; AI digest tests with FakeLLM (numbers come from rules, the AI only words them and cites); web tests for the settings page; e2e: a shift ends → report delivered to the fake email and Teams sinks with correct numbers. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (107-111) owns. Exception: brief 111 owns `services/api/src/api/core/auth.py` this wave.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
