---
type: object
cluster: work
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A maintenance job imported from a customer CMMS; a read-only copy.
entity: db/migrations/0001_core_schema.sql
---

# Work order

A work order here is a copy of the CMMS record (`work_order`, `work_order_import`), not the system of record.

## Why this shape

Racklore is read-only toward the CMMS, so work orders come in as imports and are matched to machines; the thing people act on in Racklore is the ticket.

## Shape

- `work_order` (`0001_core_schema.sql:164`), `work_order_import` (`0011_work_orders.sql:9`).
- Store: `StoredWorkOrder`, `WorkOrderImport` (`store/work_orders.py:33`, `:61`).
- Parsing: `parser.cmms`, `parser.workorders`.

Citations: `db/migrations/0001_core_schema.sql:164`; `packages/store/src/store/work_orders.py:33`; `services/api/src/api/routes/work_orders.py:30`

## Connected to

- **joins:** [machine](../plant-model/machine.md)
- **looks-like-but-is-not:** [ticket](../work/ticket.md) (the native task) and [pm](../work/pm.md) (a scheduled plan)

## If you change this

- **Hits:** CMMS import mapping, PM audit, maintenance history on a machine page.
- **Does not hit:** tickets (there is no automatic link in either direction).

## Surfaces

| Surface | Role |
|---|---|
| Web work pages | read |
| CMMS export via file or integration | comes in; never written back |

## See

- Source: [packages/store/src/store/work_orders.py](../../../packages/store/src/store/work_orders.py)
