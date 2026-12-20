---
type: object
cluster: work
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A message sent to a person; three families of tables use the word.
entity: db/migrations/0058_alerts.sql
---

# Alert

Alert can mean an installed-base change (`alert`), a line alert rule and its sent event (`alert_rule`, `alert_event`) or a fired alert with quality tracking (`alert_fire`).

## Why this shape

A fixed rule decides (`rules.alerting`, `rules.live_alerts`), the worker sends, and the database guarantees one alert per event (unique tenant, recipient, event key), so retries are safe.

## Shape

- Installed-base change: `alert` (`0014_alerts.sql:27`), written by `store/alerts.py` with a deterministic diff.
- Line owner alerts: `alert_rule` (`0058_alerts.sql:12`), `alert_event` (`:66`); rules in `rules/live_alerts/rules.py`, `rules/alerting.py`.
- Quality and mutes: `alert_fire`, `alert_mute` (`0240_alert_quality.sql:34`, `:57`).

Citations: `db/migrations/0058_alerts.sql:12`; `db/migrations/0014_alerts.sql:27`; `packages/rules/src/rules/alerting.py`; `services/worker/src/worker/jobs_alerts.py`; `services/api/src/api/routes/alerts.py:28`

## Connected to

- **joins:** [stop](../live-data/stop.md), [alarm](../live-data/alarm.md) as inputs
- **looks-like-but-is-not:** [alarm](../live-data/alarm.md): an alarm is what the machine said

## If you change this

- **Hits:** notification routing, push subscriptions, alert quality scores, digests.
- **Does not hit:** alarm storage and fault history.

## Points in from outside

- **Web Push endpoints** stored in `push_subscription` belong to people's browsers; the sending keys are environment secrets on the API host.

## Surfaces

| Surface | Role |
|---|---|
| Worker | scans and sends |
| Web alerts and settings | read and write rules |

## See

- Source: [packages/rules/src/rules/alerting.py](../../../packages/rules/src/rules/alerting.py)
