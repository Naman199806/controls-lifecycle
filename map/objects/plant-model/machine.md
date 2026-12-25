---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: One machine on a line; the product says machine or asset, the table is `machine`.
entity: db/migrations/0001_core_schema.sql
---

# Machine (asset)

A machine is the thing a stop, a fault, a ticket and a PM attach to (table `machine`; `machine_record` holds its record).

## Why this shape

Machine-first: everything useful (counters, states, fault codes, manuals) is about one machine, so those rows join on `machine_id`, and renames never move history (fault history copies the name at write time).

## Shape

- `machine(id, tenant_id, line_id, name, criticality 1-5, downtime_cost_per_hour)`.
- `machine_record` with documents, fault codes and a change log (`0080_machine_record.sql:13`, `:31`, `:46`, `:59`); `machine_alias` (`0050_failure_codes.sql:39`); `known_name` (`0329_known_names.sql`: what a file calls a line or machine, with a person's yes or no; read by `store/known_names.py`); `machine_owner` (`0200_teams_routing.sql:53`).
- Installed-base devices (`Device` from `parser.core`) belong to a machine (`device.machine_id`), from PLC and robot files or the PLC and drive rows of an asset register.
- `machine_model` (`0314_machine_model.sql`): at most one 3D model per machine. STEP / IGES upload (`routes/machine_models.py`), worker job `convert_machine_model`, three GLB levels in the document store; the 3D line view reads them through `apps/web/features/machine-models`. `turn_deg` (`0318_machine_model_turn.sql`, `PUT /machines/{id}/model/turn`) is which way the model faces and `tip_x_deg` / `tip_z_deg` (`0324_line_map_loose_ends.sql`, `PUT /machines/{id}/model/tip`) stand up a model exported on its side; the machine page's "3D model" card (`features/machine-models/model-card.tsx`) uploads, turns, tips and removes, and the list under the 3D view says which machines have their own model.
- `machine_shape` (`0338_machine_shape.sql`, brief 338): the shape a person chose for a machine without its own model, with who and when. No row, or a null shape, means the fixed rule in `apps/web/features/machine-models/shape.ts` suggests one from the name, then `category`; unknown is a plain block. Read per line by `GET /machines/{id}/line-shapes`, changed by `PUT /machines/{id}/shape` from the same card.

Citations: `db/migrations/0001_core_schema.sql:107`; `db/migrations/0080_machine_record.sql:13`; `services/api/src/api/routes/machines.py:24`; `services/api/src/api/routes/machine_record.py`; `services/api/src/api/routes/machine_summary.py`; `packages/store/src/store/machine_summary.py`

## Connected to

- **owned-by:** [line](../plant-model/line.md)
- **owns:** panels, devices, `machine_record`
- **joins:** [stop](../live-data/stop.md), [alarm](../live-data/alarm.md), [ticket](../work/ticket.md), [work-order](../work/work-order.md), [signal-map](../live-data/signal-map.md) rows

## If you change this

- **Hits:** the machine card (`GET /machines/{id}/summary`, trimmed by role on the server from the access matrix), signal map rows that point at it, stops and OEE of its line, ticket and PM routing, fault history, spares matching.
- **Does not hit:** the live `connection` itself (a connection belongs to a line and maps many machines).

## Surfaces

| Surface | Role |
|---|---|
| Web equipment pages | read and write |
| Machine card (`apps/web/features/machine-card`, popover on hover or tap) | read only: live state, alarms, work, spares, documents, OEE by role |
| Collector | never touches it: it reaches `machine_id` only through the confirmed signal map |

## See

- Source: [db/migrations/0080_machine_record.sql](../../../db/migrations/0080_machine_record.sql)
