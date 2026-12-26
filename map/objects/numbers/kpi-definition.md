---
type: object
cluster: numbers
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A named measure with a formula, owner and written definition: built-in catalog plus admin custom KPIs.
entity: packages/rules/src/rules/kpi_library/catalog.py
---

# KPI definition

The KPI library is `rules.kpi_library` (catalog, formulas, compute, custom) and its stored values.

## Why this shape

A KPI must be explainable, so a stored value keeps its `parts` and is null exactly when status is `no_data`. Custom KPIs are built from existing measures only.

## Shape

- `kpi_value`, `kpi_custom` (`0224_kpi_library.sql:9`, `:34`).
- Formulas and compute: `kpi_library/formulas.py`, `compute.py`, `run.py:14`.
- Worker recompute: `jobs_kpi_library.py:19`; routes `kpi_library.py:28`.

Citations: `packages/rules/src/rules/kpi_library/catalog.py:9`; `db/migrations/0224_kpi_library.sql:9`; `services/api/src/api/routes/kpi_library.py:28`

## Connected to

- **owns:** `kpi_value` rows
- **joins:** [department](../plant-model/department.md) owners, [oee](../numbers/oee.md)
- **looks-like-but-is-not:** [oee](../numbers/oee.md) (one KPI with its own code path)

## If you change this

- **Hits:** manager views, goals, the KPI check page, what the AI explain feature is shown, and the label table of the AI number guard (`packages/ai/src/ai/core/claims.py`: renaming OEE, availability, performance, quality rate or scrap changes which sentences pass).
- **Does not hit:** live alerts and the weekly review snapshot (separate computations).

## Surfaces

| Surface | Role |
|---|---|
| Worker | computes |
| Web KPIs and goals | read |

## See

- Source: [packages/rules/src/rules/kpi_library/catalog.py](../../../packages/rules/src/rules/kpi_library/catalog.py)
