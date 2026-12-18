# Test coverage

Line coverage per package, measured with `pytest --cov` (python) and `node --test --experimental-test-coverage` (web). Brief 267.
Floors are enforced in CI (`.github/workflows/ci.yml`, `apps/web` script `test:coverage`) and may only go up: when you raise coverage, raise the floor in the same PR.

| Package | Before | Now | CI floor |
|---|---|---|---|
| rules | 97.0 | 97.0 | 97 |
| store (with Postgres) | 85.2 | 94.4 | 94 |
| api (no Postgres, as in the `api` CI job) | 80.5 | 92.1 | 92 |
| web logic (node test runner) | 86.7 lines | 86.7 lines | 85 lines / 85 branches / 90 functions |

Floors are set at or just under the measured level so noise does not fail CI.

## API route modules

Every route module is at least 80%. The 13 marked `DB` need Postgres (`STORE_TEST_DATABASE_URL`) for their new tests and are run in the `db-e2e` CI job; without a database those tests skip.

| Module | Before | Now |
|---|---|---|
| ai_usage.py | 75 | 98 |
| alerts_quality.py | 68 | 100 |
| alerts_rules.py | 75 | 100 |
| answer_feedback.py | 64 | 99 |
| audit.py | 50 | 100 |
| back_up_time.py | 68 | 94 (DB) |
| bulk.py | 79 | 83 (DB) |
| bulletins.py | 62 | 99 |
| changeovers.py | 80 | 99 |
| chat.py | 72 | 82 |
| cockpit.py | 57 | 100 |
| embed.py | 75 | 100 |
| fault_history.py | 0 | 100 |
| go_live.py | 75 | 99 (DB) |
| goals.py | 55 | 97 (DB) |
| hmi.py | 65 | 100 (DB) |
| incidents.py | 53 | 100 |
| ingest_registry.py | 80 | 86 |
| input_checks.py | 47 | 100 |
| integrations.py | 50 | 100 |
| job_notes.py | 66 | 100 |
| kpi_check.py | 63 | 100 |
| line_hub.py | 63 | 99 |
| line_members.py | 63 | 100 (DB) |
| line_setup.py | 77 | 100 (DB) |
| loto.py | 68 | 100 |
| machine_record.py | 79 | 100 |
| me.py | 55 | 100 |
| migration.py | 57 | 99 |
| moc.py | 59 | 100 |
| oem.py | 72 | 100 |
| org.py | 76 | 99 |
| partners.py | 58 | 100 (DB) |
| permissions.py | 51 | 100 (DB) |
| person_onboarding.py | 50 | 97 |
| pilot.py | 76 | 100 |
| pilot_week.py | 79 | 100 |
| project_health.py | 70 | 100 |
| projects.py | 65 | 100 |
| report_schedules.py | 70 | 99 (DB) |
| rollup.py | 65 | 100 |
| rounds.py | 71 | 99 |
| routing.py | 66 | 97 |
| sandbox.py | 43 | 100 (DB) |
| search_index.py | 59 | 99 |
| shifts.py | 48 | 99 |
| sidebar.py | 71 | 100 |
| spares_book.py | 59 | 100 |
| table_import.py | 66 | 98 |
| tenant_admin.py | 48 | 100 |
| ticket_files.py | 58 | 100 |
| ticket_views.py | 77 | 100 |
| usage_meters.py | 53 | 100 |
| weekly_review.py | 78 | 100 |
| weekly_review_meeting.py | 49 | 96 (DB) |
| what_changed.py | 59 | 94 (DB) |

Modules at 80% or more before this brief are not listed.

## Store modules

| Module | Before | Now |
|---|---|---|
| access.py | 45 | 100 |
| changeovers.py | 32 | 100 |
| contribution.py | 33 | 100 |
| department_work.py | 47 | 100 |
| fault_history.py | 49 | 100 |
| kpi_values.py | 55 | 98 |
| line_setup.py | 56 | 99 |
| loss_tree.py | 35 | 99 |
| manager_views.py | 67 | 100 |
| my_lines.py | 55 | 100 |
| org.py | 48 | 99 |
| permissions.py | 70 | 99 |
| person_onboarding.py | 56 | 100 |
| project_health.py | 27 | 100 |
| report_pack_data.py | 26 | 100 |
| rollup.py | 56 | 100 |
| rounds.py | 20 | 100 |
| search_docs.py | 46 | 100 |
| search_index.py | 42 | 100 |
| sidebar_prefs.py | 35 | 100 |
| ticket_views.py | 50 | 99 |
| tickets.py | 55 | 100 |
| usage_meters.py | 48 | 100 |
| weekly_review.py | 36 | 100 |
| work_orders.py | 78 | 98 |

## Rules (lowest five)

| Module | Now |
|---|---|
| kpi_library/run.py | 54 |
| goals.py | 88 |
| kpi_library/formulas.py | 92 |
| firmware.py | 92 |
| my_team.py | 93 |

KPI formulas have hypothesis property tests (`packages/rules/tests/test_kpi_properties.py`): never negative, bounded 0-100 where defined, same answer for reordered input.

## Known gaps

- `v3_harness.make_client` overrides scope checks, so `require(...)` 403s are tested only in files using `cov_pg.make_real` or `cov267_api`.
- `api/reports/line_health/gather.py`, `reports/impact.py`: not route modules, still under 80%.
