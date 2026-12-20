---
type: object
cluster: numbers
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: One page per line per week: a frozen snapshot plus meeting notes.
entity: db/migrations/0212_weekly_review.sql
---

# Weekly review

The weekly review is `weekly_review_snapshot` rows built by `rules.weekly_review` and shown at `/lines/[id]/review`.

## Why this shape

A snapshot freezes the week so a later data fix does not rewrite what the meeting saw; the week boundary is local midnight in the plant's time zone.

## Shape

- `weekly_review_snapshot` (`0212_weekly_review.sql:5`).
- `Week`, `zone` (`rules/weekly_review.py:48`, `:38`); store `store/weekly_review.py`.
- Routes `weekly_review.py:22`; meeting in `weekly_review_meeting.py`.

Citations: `db/migrations/0212_weekly_review.sql:5`; `packages/rules/src/rules/weekly_review.py:48`; `services/api/src/api/routes/weekly_review.py:22`

## Connected to

- **owned-by:** [line](../plant-model/line.md)
- **joins:** [oee](../numbers/oee.md), [stop](../live-data/stop.md), [pilot-scorecard](../numbers/pilot-scorecard.md) (approved snapshots feed it)
- **looks-like-but-is-not:** the live page, which reads current data

## If you change this

- **Hits:** the review meeting page, the weekly note, case study snapshots.
- **Does not hit:** the live page (it reads current data, not snapshots).

## Surfaces

| Surface | Role |
|---|---|
| Web review page | reads and approves |
| Runbook | [docs/runbooks/weekly-review.md](../../../docs/runbooks/weekly-review.md) |

## See

- Source: [packages/rules/src/rules/weekly_review.py](../../../packages/rules/src/rules/weekly_review.py)
