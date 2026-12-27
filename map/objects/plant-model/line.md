---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: One production line: the unit people own, review weekly and connect to a PLC.
entity: db/migrations/0001_core_schema.sql
---

# Line

A line is a group of machines in a plant (table `line`). Most pages live under `/lines/{id}`.

## Why this shape

The line is the unit of work: members, shifts, KPIs, connections, tickets and the weekly review are all per line, because that is how a plant owner thinks about output.

## Shape

- `line(id, tenant_id, plant_id, name)`.
- Setup and stations: `line_setup`, `line_station` (`0196_line_setup.sql:14`, `:27`).
- Members with a line role (`line_member`; roles owner, engineer, maintenance, operator, viewer, contractor; `0057_line_members.sql:15`).

Citations: `db/migrations/0001_core_schema.sql:100`; `db/migrations/0057_line_members.sql:15`; `db/migrations/0196_line_setup.sql:14`; `apps/web/features/lines/tabs.ts:45`

## Connected to

- **owned-by:** [plant](../plant-model/plant.md)
- **owns:** [line-layout](../plant-model/line-layout.md), [machine](../plant-model/machine.md), [connection](../live-data/connection.md), [weekly-review](../numbers/weekly-review.md)
- **looks-like-but-is-not:** a `line_model` (`0036_line_models.sql:13`): a what-if model of a line, not the real one

## If you change this

- **Hits:** line tabs and the line hub, line roles and access, shifts and the live page, the weekly review, every per-line KPI.
- **Also hits:** what-ifs (`packages/rules/src/rules/line_sim.py`), the try-a-change gate (`packages/rules/src/rules/try_change.py`) and the estimate kept with a project (`db/migrations/0361_project_estimate.sql`): a change to machine order, stop reasons or production rows changes what they answer.
- **Does not hit:** tenant-wide settings; the shared parts catalog.

## Surfaces

| Surface | Role |
|---|---|
| Web `/lines/[id]/*` | about 30 sub-pages |
| API `line_hub`, `line_members`, `line_setup` | read and write |

## See

- Source: [db/migrations/0001_core_schema.sql](../../../db/migrations/0001_core_schema.sql)
- Web tabs: [apps/web/features/lines/tabs.ts](../../../apps/web/features/lines/tabs.ts)
