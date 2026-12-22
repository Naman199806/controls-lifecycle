---
type: object
cluster: numbers
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: The before and after proof of a pilot: baseline lock, criteria and results, turned into printable proof.
entity: packages/rules/src/rules/pilot_scorecard.py
---

# Pilot scorecard

The scorecard is built from `pilot`, `pilot_result`, `pilot_criteria` and a locked baseline.

## Why this shape

The baseline is locked before the pilot so the result cannot be flattered later; the case study uses approved snapshots only.

## Shape

- `pilot`, `pilot_result` (`0040_pilot.sql:11`, `:37`); `pilot_criteria` (`0047_plans.sql:69`); `pilot_baseline_lock` (`0243_import_mappings.sql:11`).
- `BaselineLock` (`rules/pilot_scorecard.py:66`).
- Reports: `reports/pilot_proof.py:47`.

Citations: `db/migrations/0040_pilot.sql:11`; `packages/rules/src/rules/pilot_scorecard.py:66`; `packages/reports/src/reports/pilot_proof.py:47`; `services/api/src/api/routes/pilot.py:25`

## Pilot command center (brief 306)

Racklore staff's one page per pilot, `/admin/pilot-command` (admin only, read-only, no AI). Risk, go / no-go and weekly
note rules are in `services/api/src/api/routes/pilot_command.py`; its cross-tenant reads are in
`packages/store/src/store/pilot_command.py`. It reads this scorecard's rule, `rules.impact`, the locked baseline, the
stop log, the line member list, teams, reviews, handovers, tickets, papercuts, connections and collectors. Adoption is
aggregated by role and team in SQL, never by person. A change to any of those records' shape hits this page.

## Connected to

- **joins:** [weekly-review](../numbers/weekly-review.md), [oee](../numbers/oee.md)
- **looks-like-but-is-not:** the pilot playbook in `docs/pilot/`, which is prose

## If you change this

- **Hits:** case study, LOI one-pager, pilot-week page, the numbers in `docs/goal-q1-2027.md`.
- **Does not hit:** alert rules.

## Surfaces

| Surface | Role |
|---|---|
| Web pilot pages | read and write |
| Customers | receive the printable proof |

## See

- Source: [packages/rules/src/rules/pilot_scorecard.py](../../../packages/rules/src/rules/pilot_scorecard.py)
