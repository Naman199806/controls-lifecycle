---
type: object
cluster: numbers
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: Availability times performance times quality for a line and period, with a live version for the current shift.
entity: packages/rules/src/rules/kpi.py
---

# OEE

OEE is computed by `rules.kpi` (served at `/lines/{id}/kpis`). `rules.live_kpi` holds a second, current-shift version that nothing in the services calls yet.

## Why this shape

Deterministic and cited: inputs are frozen models, and the same stops feed both, so the two versions are meant to agree (`tests/e2e/test_live_kpis.py` checks that the shift-close live number equals the daily number). AI may explain a number (`ai/features/explain_number.py`) but never computes it.

## Shape

- `OeeInputs`, `Oee`, `LineReport` (`rules/kpi.py:101`, `:115`, `:168`).
- `live_line_oee`, `live_machine_oee`, `live_numbers` (`rules/live_kpi.py:116`, `:129`, `:294`): no caller outside tests at this commit (checked by grep); the web mirrors the idea in `apps/web/features/live/kpi-logic.ts`. `GET /lines/{id}/live` does its own running-% arithmetic from `store.live` (`routes/live.py:168`).
- Routes `kpis.py:377` (`GET /lines/{line_id}/kpis`); consistency check in `kpi_check.py`.

Citations: `packages/rules/src/rules/kpi.py:115`; `packages/rules/src/rules/live_kpi.py:116`; `services/api/src/api/routes/live.py:168`; `services/api/src/api/routes/kpis.py:377`

## Connected to

- **joins:** [stop](../live-data/stop.md), [reading](../live-data/reading.md)
- **looks-like-but-is-not:** [kpi-definition](../numbers/kpi-definition.md)

## If you change this

- **Hits:** line KPIs, the weekly review, pilot scorecard, ROI, the company portfolio (`/portfolio`, `routes/portfolio.py`: ranks only lines on the current KPI library definition with trusted, fresh data). Not the live page (it does not call `rules.live_kpi`).
- **Also hits:** the AI number guard (`packages/ai/src/ai/core/claims.py`) reads the field names of tool results (`availability_pct`, `change_points`, `previous`, `by_shift`); renaming one stops it recognising that figure.
- **Does not hit:** AI answers' values (they read them, never write them); ingest guards (they run before OEE and are separate).

## Surfaces

| Surface | Role |
|---|---|
| Web line KPIs and overview | read |
| Web company portfolio (`/company/portfolio`) | read |

## See

- Source: [packages/rules/src/rules/kpi.py](../../../packages/rules/src/rules/kpi.py)
