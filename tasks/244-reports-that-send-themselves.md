# 244 Reports that send themselves

Why: reports (features/reports, 229 one-pagers, 241 summaries) exist, but someone has to open them. Line owners and managers want the same pack every Monday or every month in their inbox or Teams, with the right scope, without asking.

Own: `features/reports/**` (extend), new `features/report-schedules/**`, `packages/reports/src/reports/packs.py`, `services/api/src/api/routes/report_schedules.py`, worker job `report_schedules`, migration `0244_report_schedules.sql`, and specs under your own names. Render with 236's metric components; deliver through 204. Respect 230 access: a report holds only what its recipient can open.

1. **Packs:**
   - Line owner weekly: my lines, KPIs against goals, losses, stops left untagged, projects.
   - Department weekly: goals, queue health, projects at risk.
   - Plant monthly: departments side by side, cost of downtime, verified wins.
   - Pilot weekly (for 243): checklist status and first wins.
2. **Schedules:** each person subscribes to packs, picks the day, time and channel (email PDF, Teams, Slack), and can pause or unsubscribe in one click from the message. Admins set default subscriptions per role.
3. **Correct scope:** the pack is built as the recipient, through `can_see` and the access matrix. A test proves a pack never includes a line or person the recipient can't open.
4. **The same numbers:** pack values must equal the page values on the same day (reuse 236's consistency test).
5. **Send log:** what was sent, to whom, and whether it was delivered or failed, with a retry.
6. **Tests first:** schedule timing across time zones, the scope proof, unsubscribe, the send log. Browser specs for subscribing and a preview. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
