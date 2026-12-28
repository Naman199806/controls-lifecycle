---
type: process
status: verified
verified: 2026-12-20 @ 4e71a511
description: Stops and counts become OEE and library KPIs by fixed rules; AI may only reword the result.
consumes: [../objects/live-data/stop.md, ../objects/numbers/kpi-definition.md]
produces: [../objects/numbers/oee.md, ../objects/numbers/weekly-review.md]
---

# KPI compute and explain

Stops and counts become OEE and library KPIs by fixed rules; AI may only reword the result.

## Input → Movement → Output

Input: stops, counts and states for a line and period. Movement: compute in `rules`, store values with their parts, freeze weekly snapshots. Output: numbers a person can trace, plus optional plain wording.

## Why this shape

Numbers are never produced by a model. The explain feature may use only numbers that the rule gave, and falls back to the rule's own text otherwise, so a wrong sentence cannot become a wrong decision.

## Steps

1. `rules.kpi` computes `Oee` and `LineReport` from frozen inputs (`rules/kpi.py:101`, `:115`, `:168`); a current-shift version exists in `rules/live_kpi.py:116` but is not called by a route yet.
2. Library KPIs: catalog and formulas in `rules/kpi_library/`, recomputed by the worker (`worker/jobs_kpi_library.py:19`), saved as `kpi_value` with `parts` (`db/migrations/0224_kpi_library.sql:9`).
3. The API serves them (`routes/kpis.py:377` (`GET /lines/{line_id}/kpis`), `routes/kpi_library.py:28`); `kpi_check` compares sources: the export check (brief 161), and our live number beside the plant's per shift, each difference split by fixed rules with the rest left "not explained" (`rules/kpi_check.py` `compare_shift`, `GET /lines/{id}/kpi-check/shifts`, brief 369). Typed numbers, agreed limits and notes are append-only (`db/migrations/0369_kpi_check_live.sql`, `store/kpi_check.py`); the pilot report has one section of it.
4. The weekly review freezes a week into `weekly_review_snapshot` (`rules/weekly_review.py:48`, `routes/weekly_review.py:22`).
5. Explain: `phrase_explanation(llm, facts)` rewrites the rule's text (`ai/features/explain_number.py:101`); numbers not in the facts are rejected (`:83`, `:87`).

## If you change this

- **Hits:** KPI formulas and their cited sources, the stored `parts`, the review snapshot, goal and manager views.
- **Speed at a big plant (brief 327):** a line writes a production row per machine per hour, so the KPI, cockpit and weekly review reads are thousands of rows. They use `store.kpis.period_rows` (what-changed: `run_starts`, one row per day and shift), and `rules.kpi` looks only at the stops that overlap a period. A new column a rule reads has to be added to `period_rows`. Check with `tests/perf/test_load.py` at scale 1.0.
- **Does not hit:** compatibility verdicts (`rules.engine`), which is a separate decision path.

## Surfaces

| Surface | Role |
|---|---|
| Worker | recomputes |
| API | serves |
| Web overview, KPIs, review | show |
| ai.explain_number | rewords |

## See

- Objects: [oee](../objects/numbers/oee.md), [kpi-definition](../objects/numbers/kpi-definition.md), [weekly-review](../objects/numbers/weekly-review.md), [stop](../objects/live-data/stop.md)
- Source: [packages/rules/CONTEXT.md](../../packages/rules/CONTEXT.md)
