# Notifications that reach people (brief 204)

How a message gets from a ticket to a phone, and what an admin must do before anything leaves Racklore.

## The rule
Nothing leaves Racklore until a plant admin has **saved** a channel, a **test message succeeded**, and the admin
**turned it on** (Settings › Notifications › Company channels). Saving new or changed settings switches the channel
off and clears its test. A failed test switches it off. The in-app inbox is always on. The demo never sends.

## Secrets
Never stored in the database, never in the browser, never logged. The settings name an environment variable the
**worker** reads:

| Channel | Setting | Worker environment variable |
|---|---|---|
| Email | `password_env` (optional) | e.g. `SMTP_PASSWORD` |
| SMS (Twilio adapter, off by default) | `auth_token_env` | e.g. `SMS_AUTH_TOKEN` |
| Teams / Slack | the incoming-webhook URL itself (https, vendor hosts only) | none: stored, shown masked |
| Unsubscribe links | | `NOTIFY_SIGNING_KEY` on **both** the worker and the API (any long random string) |

Without `NOTIFY_SIGNING_KEY` emails carry no unsubscribe link and the public unsubscribe route answers 404.

## Flow
1. A ticket, escalation or line book change calls `store.notification_events.emit(session, EventIn(...))` inside its
   own transaction (brief 203, 200, 202 hook here; see "Integration" in the PR). One row per thing that happened.
2. The worker (`worker.notifications_queue_tick`, every minute) turns each open event into deliveries: per person and
   channel, from their **mode** (everything / only assigned to me and escalations / digest only / off) and quiet
   hours (`store.notification_rules.decide`). Deduplicated: the same event reaches a person once per channel.
3. Each delivery is sent with retry and backoff (1 min, 5 min, 30 min, 2 h; 5 tries), then shows as **failed** in the
   admin delivery log (last 50) where an admin can retry it. A per-channel rate limit (SMS 10/min, email 60/min,
   Teams and Slack 20/min) delays a burst; it never drops a message.
4. Messages: short, plain words, a link back. SMS is a title and a link only. A restricted ticket says
   "You have a restricted ticket" on every channel and is never posted to Teams or Slack.
5. Digests (`worker.notifications_tick`, every 5 minutes): daily per person at 07:00 local (open, overdue, waiting
   for you, line book changes to acknowledge) and per team at each shift start (to the team's Teams/Slack channel,
   and by email to members on "digest only"). Empty digests are not sent.

Urgent safety items ignore quiet hours only when the plant turned that setting on (default off).

## Troubleshooting
| Symptom | Look at |
|---|---|
| Nothing arrives by email | Channels page: state must be **On**. Then the delivery log: `failed` rows carry the reason (no secret in it). |
| Test message never answers | Is the worker running with beat? `worker.notifications_queue_tick` runs every minute. |
| SMS "no mobile number" | The person must add their own number in Settings › Notifications › How I hear about it. |
| Unsubscribe link says "not valid" | `NOTIFY_SIGNING_KEY` differs between the worker and the API, or the link was cut off. |
