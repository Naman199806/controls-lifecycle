---
type: object
cluster: work
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: What the people who closed a ticket wrote down about the cause and the fix, matched next time by fixed rules.
entity: db/migrations/0242_fault_history.sql
---

# Fix (fault history)

A fix is a `fault_fix` row, one per closed maintenance ticket (a skipped question is also recorded).

## Why this shape

Machine, model, fault code and alarm text are copied at write time so a rename or ticket edit does not move the history; the last-time match is rules, not AI.

## Shape

- `fault_fix` (`0242_fault_history.sql:10`).
- Matching: `rules/fault_match.py` (`normalise_code`, `normalise_alarm`); routes `fault_history.py:32`.
- AI only summarises: `ai/features/fault_history_summary`.

Citations: `db/migrations/0242_fault_history.sql:10`; `packages/store/src/store/fault_history.py`; `packages/rules/src/rules/fault_match.py:44`; `services/api/src/api/routes/fault_history.py:32`

A stopped machine on the line map (brief 344) shows these fixes and writes new ones: `POST /machines/{id}/fix` makes or closes one ticket and its `fault_fix` (`routes/machine_help.py`), with `rules/machine_help.py` counting how often. "I'm on it" is `machine_on_it` (`0344_machine_on_it.sql`): who is helping now, never counted.
Lasting or temporary (brief 359): `repair_answer` (`0363_repair_carry.sql`, `store/repairs.py`), one per ticket or incident fix. No row reads "not said", never fixed. A temporary one stays on the handover, the machine card and the line page until a person closes it with a name and a reason (`routes/carry.py`); it can never be re-answered lasting.

## Connected to

- **owned-by:** [ticket](../work/ticket.md)
- **joins:** [machine](../plant-model/machine.md), [alarm](../live-data/alarm.md), [stop](../live-data/stop.md)
- **looks-like-but-is-not:** an SOP from a fix (`sop_from_fix`), which is a generated document

## If you change this

- **Hits:** Act-now cards on live pages, troubleshooting, SOP drafts.
- **Does not hit:** alerts; KPI values.

## Surfaces

| Surface | Role |
|---|---|
| Web close-ticket dialog and live Act-now card | read and write |
| Line map machine card (`features/line-map/fix-card.tsx`) | read and write |

## See

- Source: [packages/rules/src/rules/fault_match.py](../../../packages/rules/src/rules/fault_match.py)
