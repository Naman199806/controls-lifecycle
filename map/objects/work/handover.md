---
type: object
cluster: work
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: Two things share the word: the line's Handover tab (the `shift` route) and an ownership handover when a person leaves.
entity: apps/web/features/lines/tabs.ts
---

# Handover

Product Handover tab = route segment `shift` (daily meeting, shift report). The table `handover` is a different thing: moving a person's items to someone else.

## Why this shape

The tab groups what the next shift needs (stops, fixes, open items, the daily meeting). The table records an ownership move so nothing is deleted when someone leaves.

## Shape

- A shift report (and the older `shift_handover` draft) says when part of its shift was not read; signing keeps that line (brief 358, `store/not_read.py`).
- Top of a handover (brief 359, both kinds): safety (never blank), at most three first-hour picks (`rules/carried.py`), temporary repairs, open items with how long they were carried (`routes/carry.py`, `handover_carry` in `0363_repair_carry.sql`). Signing freezes it; a live-data handover cannot be signed with safety unanswered.
- Tab: `{ key: "handover", ..., seg: "shift" }` (`tabs.ts:45`); routes `shifts.py:40`; `shift_report` and `line_shift_calendar` (`0028_shifts.sql:39`, `:19`).
- Ownership: `handover` table (`0053_line_hub.sql:208`), endpoints in `line_hub.py:40`.
- The old meeting URL redirects to the Handover daily view (`nav-items.test.ts:35`).

Citations: `apps/web/features/lines/tabs.ts:45`; `services/api/src/api/routes/shifts.py:40`; `db/migrations/0053_line_hub.sql:208`; `services/api/src/api/routes/line_hub.py:40`

## Connected to

- **owned-by:** [line](../plant-model/line.md)
- **joins:** [stop](../live-data/stop.md), [fix](../work/fix.md), [ticket](../work/ticket.md) on the tab
- **looks-like-but-is-not:** the tab and the ownership row are not each other; neither is a work order

## If you change this

- **Hits:** the shift report, the daily meeting, line hub member removal. Pick the half first.
- **Does not hit:** alert rules; KPI definitions.

## Surfaces

| Surface | Role |
|---|---|
| Web `/lines/[id]/shift` | reads |
| Line hub | writes ownership rows |

## See

- Source: [apps/web/features/lines/tabs.ts](../../../apps/web/features/lines/tabs.ts)
