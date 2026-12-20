---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A customer site; it groups lines.
entity: db/migrations/0001_core_schema.sql
---

# Plant

A plant is one physical site of a tenant (table `plant`).

## Why this shape

Plants exist so a company with several sites can scope people, goals and departments per site without a second tenant.

## Shape

- `plant(id, tenant_id, name)`.
- Plant-level security and per-plant department rows hang off it (`plant_security` in `0206_permissions.sql:23`; `org_department.plant_id`).

Citations: `db/migrations/0001_core_schema.sql:94`; `db/migrations/0206_permissions.sql:23`; `services/api/src/api/routes/plants.py:22`; `packages/store/src/store/plants.py`

## Connected to

- **owned-by:** [tenant](../plant-model/tenant.md)
- **owns:** [line](../plant-model/line.md)
- **joins:** [department](../plant-model/department.md) (a department may be per plant or company-wide)

## If you change this

- **Hits:** the line list, plant hub pages, per-plant permissions and goals.
- **Does not hit:** machine data and live connections (those attach to a line, never directly to a plant).

## Surfaces

| Surface | Role |
|---|---|
| Plant hub page | lists lines and plant health |
| API `plants` routes | read and write |

## See

- Source: [services/api/src/api/routes/plants.py](../../../services/api/src/api/routes/plants.py)
