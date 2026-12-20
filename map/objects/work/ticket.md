---
type: object
cluster: work
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: The native task (maintenance, improvement or request) with assignees, files, sign-off and an enforced status machine.
entity: db/migrations/0074_tickets.sql
---

# Ticket

A ticket is a row of `ticket` with events, attachments, links, followers and notices.

## Why this shape

Moves between statuses are checked in one function so a ticket cannot jump states (`check_move`), and closing can ask the fix question that feeds fault history.

## Shape

- `ticket` and children (`0074_tickets.sql:24`, `ticket_event :80`, `ticket_attachment :97`).
- Sign-off `ticket_signoff` (`0200_teams_routing.sql:83`); views and batches (`0237_ticket_views.sql`).
- `check_move` (`store/tickets.py:71`).

Citations: `db/migrations/0074_tickets.sql:24`; `packages/store/src/store/tickets.py:71`; `services/api/src/api/routes/tickets.py:37`

## Connected to

- **joins:** [machine](../plant-model/machine.md), [fix](../work/fix.md) (one fix per closed ticket)
- **looks-like-but-is-not:** [work-order](../work/work-order.md)

## If you change this

- **Hits:** the inbox, notifications, routing, fault history on close, ticket files, the states in `docs/tickets.md`.
- **Does not hit:** alerts to line owners (separate events and rules).

## Surfaces

| Surface | Role |
|---|---|
| Web tickets | read and write |
| Worker escalation jobs | write |

## See

- Source: [packages/store/src/store/tickets.py](../../../packages/store/src/store/tickets.py)
- As-built: [docs/tickets.md](../../../docs/tickets.md)
