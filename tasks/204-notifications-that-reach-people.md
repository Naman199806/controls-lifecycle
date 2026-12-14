# 204 Notifications that reach people

Why: tickets, routing, escalation and the line book create notifications, but today they are in-app only and email/Teams/SMS are previews. A technician on the floor or a manager at home won't see them.

Own: new `features/notifications/**` (extend the existing one if present), `services/worker` notification sender, API routes for channels, preferences and digests, browser specs under your own names. Runs after or alongside 203; coordinate through integration notes.

## Decisions (fixed)
- Channels: in-app (always), email, Microsoft Teams (incoming webhook per team), Slack (incoming webhook), SMS (provider adapter, off by default). Web push for the phone app (205).
- **Nothing leaves Racklore until a plant admin turns a channel on** and a test message succeeds. Demo never sends. Secrets (SMTP, webhook URLs, SMS keys) live in server env/secret store, never in the browser, never logged.
- Each person picks per channel: everything / only assigned to me and escalations / digest only / off. Quiet hours per person; urgent safety items ignore quiet hours only if the plant setting says so.

## Build
1. Plant admin page: add channel, send test, see last 50 deliveries with status (sent, failed, retried), turn off.
2. Sender in `services/worker`: queue with retry and backoff, de-duplication (same event to the same person once), rate limit per channel, failure surfaces in admin page.
3. Messages: short, plant words, link back to the item, no sensitive content in SMS (title and link only); restricted tickets send "You have a restricted ticket" only.
4. Digests: per team per shift and daily per person (open, overdue, waiting for you, changes to line book you must acknowledge).
5. Person settings page; unsubscribe link in email works without login (signed token).
6. Tests first: unit tests for preference resolution, quiet hours, de-dupe; worker tests with fake SMTP/webhook servers (no network); e2e: ticket assigned → email captured by fake SMTP; browser specs for admin channel page and personal settings.

Done means: worker, API, web tests, tsc, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
