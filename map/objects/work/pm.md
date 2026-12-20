---
type: object
cluster: work
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A scheduled maintenance task and its recommendation.
entity: db/migrations/0029_pm_pfmea.sql
---

# PM (preventive maintenance task)

A PM is a `pm_task` with `pm_recommendation` rows; FMEA data sits beside it.

## Why this shape

PM tasks are proposals checked against failure modes; an AI draft is only a suggestion until a person accepts it.

## Shape

- `pm_task` (`0029_pm_pfmea.sql:18`), `pm_recommendation` (`:59`).
- Plans: `store/pm_plans.py`; routes `pm.py:53`.
- Rules: `rules/fmea.py`, `rules/pfmea.py`; AI draft in `ai/features/pm_tasks`.

Citations: `db/migrations/0029_pm_pfmea.sql:18`; `packages/store/src/store/pm_plans.py`; `services/api/src/api/routes/pm.py:53`

## Connected to

- **joins:** [machine](../plant-model/machine.md)
- **looks-like-but-is-not:** [work-order](../work/work-order.md) (an imported CMMS job)

## If you change this

- **Hits:** PM pages, PM audit summaries, operator rounds.
- **Does not hit:** live stops (PM does not read them).

## Surfaces

| Surface | Role |
|---|---|
| Web `/lines/[id]/pm` | read and write |

## See

- Source: [services/api/src/api/routes/pm.py](../../../services/api/src/api/routes/pm.py)
