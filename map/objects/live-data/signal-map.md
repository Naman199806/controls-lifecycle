---
type: object
cluster: live-data
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: Which tag of a connection is which role (run state, good count, fault code, speed) on which machine.
entity: db/migrations/0045_connections.sql
---

# Signal map (tag map)

The signal map is the table `signal_map` and, on the plant PC, the file the collector loads (`load_signal_map`).

## Why this shape

Names only suggest; a person confirms each row. Without that gate a wrong tag would turn into wrong OEE that looks right.

## Shape

- `signal_map`: tag, topic or column to one machine and one role (run_state, good_count, reject_count, fault_code, speed) plus params (`0045_connections.sql:47`).
- Collector side: `load_signal_map` and `save_signal_map` (`mapping/signal_map.py:51`, `:72`).
- Tag-name suggestions come from `parser.tagmap` (deterministic).

Citations: `db/migrations/0045_connections.sql:47`; `services/collector/src/collector/mapping/signal_map.py:51`; `services/api/src/api/routes/connections.py:540`, `:669`

## Connected to

- **owned-by:** [connection](../live-data/connection.md)
- **joins:** [machine](../plant-model/machine.md)
- **looks-like-but-is-not:** the HMI `alarm_map` (`0027_hmi_alarms.sql:35`), which maps alarm texts to fault causes

## If you change this

- **Hits:** which stops and counts a machine gets, KPI correctness, the collector's local config format.
- **Does not hit:** stored readings (rows already written keep their trace; a new map applies from the next batch).

## Surfaces

| Surface | Role |
|---|---|
| Web mapping wizard | read and write |
| Collector | reads |
| rules.signals | applies the roles to signals |

## See

- Source: [services/collector/src/collector/mapping/signal_map.py](../../../services/collector/src/collector/mapping/signal_map.py)
