# Org, KPI and goal contract (briefs 223–228 run in parallel)

223–227 are built at the same time. Each one codes against the names below, never against another brief's internals. The brief that owns a name implements it. Each owner also ships an in-memory fake (`*_fake.py` or `fake.ts`). Until the owner merges, a consumer writes its own minimal fake under its own tests, following this contract exactly. The lead swaps it for the real one at integration. Change this file only through your PR's Integration notes.

## 223 owns: `store.org` (Python) and `features/org` (web)
- `Department{id, key, name, scope: "company"|"plant", plant_id|None, hidden}`. Keys: plant_leadership, production, maintenance, quality, controls, process_engineering, continuous_improvement, npi.
- `Position{id, person_id, title, department_id, plant_id|None, level: "director"|"manager"|"lead"|"individual", reports_to_position_id|None}`.
- `DottedLine{position_id, target_kind: "line"|"project"|"area", target_id}`.
- `Ownership{position_id, kind: "line"|"machine"|"area"|"process"|"launch"|"department", target_id}`.
- Functions:
  - `can_see(viewer_user_id, person_user_id) -> bool`
  - `subtree(user_id, direct_only=False) -> list[user_id]`
  - `owned_by(user_id) -> list[Ownership]`
  - `owners_of(kind, target_id) -> list[user_id]`
  - `department_of(user_id) -> Department|None`
  - `manager_of(user_id) -> user_id|None`
- Fake: `store.org_fake.FakeOrg` (same functions, seeded sample org). Web: `features/org/fake.ts`.

## 224 owns: `store.kpi_values` and `rules.kpi_library`
- `KpiDef{key, name, department_key, unit, direction: "up"|"down", grain: "day"|"week", owner_kind, formula_text, source}`.
- `KpiValue{kpi_key, owner_kind, owner_id, period_start, value|None, status: "live"|"partial"|"no_data", coverage_pct, feed_hint}`.
- Functions:
  - `kpis_for(user_id) -> list[KpiValue]`, which uses `owned_by`
  - `kpi_series(kpi_key, owner_kind, owner_id, weeks=4)`
- Fake: `store.kpi_values_fake`.

## 225 owns: `store.goals`
- `Goal{id, kpi_key|None, project_id|None, owner_kind, owner_id, target, baseline, due, parent_goal_id|None, status: "on_track"|"at_risk"|"off_track"|"proposed"}`.
- Functions:
  - `goals_for(user_id)`
  - `goals_under(user_id)`
  - `checkins(goal_id)`
- Fake: `store.goals_fake`.

## 227 owns: department ticket kinds
- Kind keys: `eng_change`, `standard_work`, `ci_idea`, `kaizen`, `a3`, `npi_issue`, `ppap_item`, `gate_review`, `escalation`. Each kind carries a `department_key`.
- Function: `work_counts(department_key, plant_id, since)`, which 224 reads.

## 226 reads all of the above. It owns no shared names.
