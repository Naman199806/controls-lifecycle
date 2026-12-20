---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: One of eight departments of the company model; a department owns goals and department work.
entity: db/migrations/0223_org.sql
---

# Department

A department is a row of `org_department` (maintenance, quality and so on, listed in `docs/departments.md`).

## Why this shape

Goals, decisions and KPI owners need a stable owner above the person: a seat can change hands, a department does not.

## Shape

- `org_department(tenant_id, key, plant_id)`; company rows have fixed ids, a null `plant_id` means company-wide (`0223_org.sql:13`, unique index `:24`).
- Work and decisions: `department_work`, `department_decision`, `stop_cause` (`0227_department_work.sql:11`, `:32`, `:46`).

Citations: `db/migrations/0223_org.sql:13`; `db/migrations/0227_department_work.sql:11`; `services/api/src/api/routes/org.py:41`; `services/api/src/api/routes/department_work.py:32`

## Connected to

- **owned-by:** [tenant](../plant-model/tenant.md)
- **joins:** [person-and-role](../plant-model/person-and-role.md) through `org_position.department_id`; [kpi-definition](../numbers/kpi-definition.md) owners (`kpi_value.department_key`)
- **looks-like-but-is-not:** the web `departments/` route group, which is a screen, not the table

## If you change this

- **Hits:** department pages, goals, KPI owner roll-ups, who is asked to sign off.
- **Does not hit:** line roles (those are `line_member`, a different axis).

## Surfaces

| Surface | Role |
|---|---|
| Web `/departments` | read and write |
| Worker `jobs_kpi_library.py` | writes department-owned KPI values |

## See

- Source: [db/migrations/0223_org.sql](../../../db/migrations/0223_org.sql)
- As-built: [docs/departments.md](../../../docs/departments.md), [docs/org-contract.md](../../../docs/org-contract.md)
