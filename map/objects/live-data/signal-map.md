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

Since brief 365 one approval may cover a group of rows that are the same decision (the same tag on machines of one kind, or built the same way). Fixed rules decide the group (`rules.signal_groups`); a spelling that is not certain, a value the role cannot show, two candidates or a neighbour's different tag go one by one; a group whose live values disagree (running while the counter stands still) is refused. The audit log still names each signal.

## Shape

- `signal_map`: tag, topic or column to one machine and one role (run_state, good_count, reject_count, fault_code, speed) plus params (`0045_connections.sql:47`). `approval_id` ties the rows of one group approval, so it can be undone whole or one machine at a time (`0365_signal_approvals.sql`).
- `connection.candidates_until`: while someone looks at the approval screen the collector's map also lists the waiting tags (no machine), so their values show before approval; nothing from them reaches the numbers.
- API: `GET /lines/{id}/signal-groups`, `POST .../read`, `.../approve`, `.../undo` (`routes/signal_groups.py`).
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
| Web mapping wizard (approve in groups, or the table by hand) | read and write |
| rules.signal_groups | decides what may share one approval |
| Collector | reads |
| rules.signals | applies the roles to signals |

## See

- Source: [services/collector/src/collector/mapping/signal_map.py](../../../services/collector/src/collector/mapping/signal_map.py)
