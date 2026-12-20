---
type: object
cluster: live-data
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A PLC or HMI fault announcement (code and text) kept as an event; not the same as an Alert.
entity: db/migrations/0282_alarm_events.sql
---

# Alarm

An alarm is a row of `alarm_event`, a fault the machine itself announced.

## Why this shape

Alarms say what the machine reported; stops say what time was lost; alerts say who is told. Keeping them apart lets a fault repeat 100 times without 100 messages to a person.

## Shape

- `alarm_event`, `alarm_reason_map`, `alarm_suggestion` (`0282_alarm_events.sql:15`, `:32`, `:44`).
- `alarm_map` and `live_watch_tag` for the HMI path (`0027_hmi_alarms.sql:35`, `:17`).
- `alarm_maps.on_live_events` may auto-open an incident, best effort (`routes/collector_ingest.py:145`).

Citations: `db/migrations/0282_alarm_events.sql:15`; `packages/store/src/store/alarm_events.py:70`; `packages/store/src/store/alarm_maps.py`; `services/api/src/api/routes/hmi.py:47`

## Connected to

- **owned-by:** [machine](../plant-model/machine.md)
- **joins:** [stop](../live-data/stop.md) (a stop may carry an alarm), [fix](../work/fix.md) (fault history copies the alarm text)
- **looks-like-but-is-not:** [alert](../work/alert.md) (a message to a person)

## If you change this

- **Hits:** alarm reason mapping, suggestions, incidents auto-opened from faults, fault matching (`rules.fault_match.normalise_alarm`).
- **Does not hit:** alert rules and quiet hours.

## Surfaces

| Surface | Role |
|---|---|
| Collector alarm sources | write |
| Web HMI and incidents pages | read |

## See

- Source: [packages/store/src/store/alarm_events.py](../../../packages/store/src/store/alarm_events.py)
