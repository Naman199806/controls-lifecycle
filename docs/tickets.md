# Tickets everyone can see (brief 195)

One shared record per problem. Work orders are tickets of kind `work_order`; quality holds, rework, controls checks,
follow-ups and improvement ideas are the other kinds. Briefs 198 (parts), 200 (teams routing) and 201 (projects)
build on this model.

## Model (`db/migrations/0074_tickets.sql`, `store.tickets`)
- `ticket`: number per plant (`#1001` upward, from `ticket_counter`), kind, status, priority, **owner** (accountable,
  required), team text, labels, line/machine, due date, `restricted`, wait/close reason, `duplicate_of`, source
  (stop, fault, alarm, fix check, Ask the line), `parts_note` (198), `project_id` (201: plain uuid, FK added there).
- `ticket_assignee` (none, one or several), `ticket_event` (timeline: created, status, assign, owner, field, link,
  attachment, comment), `ticket_attachment` (metadata; bytes live in object storage under `tickets/<tenant>/…`, never
  a public link), `ticket_link`, `ticket_follower`, `ticket_notice` (in-app only; nothing is sent by email or Teams).
- Statuses: New → To do → In progress → Waiting (one reason: parts, vendor, approval) → Done → Verified. Done closes as
  `fixed` unless another reason is given (`not_a_problem`, `duplicate` + the other ticket, `wont_fix`). Verified only
  follows Done. Giving a New ticket an assignee makes it To do; clearing the last one on a To do ticket makes it New.
- Comments: authors can edit (`edited_at`); delete inside 15 minutes, after that the row is struck through
  (`struck_at`) and the text stays in the record.

## Visibility
Everyone in the tenant reads every ticket unless it is `restricted`: then only the owner, its assignees and tenant
admins can (`ticket_visible()` backs restrictive RLS policies on the ticket and every child table). A restricted
ticket is a 404 to anyone else. The store never filters by viewer; the database does.

## Rules live in two places
`store.tickets` (Python, API) and `apps/web/features/tickets/logic.ts` (the offline demo) implement the same rules;
each has its own unit tests. The demo keeps data in localStorage (`racklore.tickets.v1`) and migrates the old
`racklore.workorders.v1` key (RL-000N → #100N, kind Work order, history kept).

## API (`services/api/src/api/routes/tickets.py`, not yet registered in `api.main`)
`GET|POST /plants/{id}/tickets`, `GET|PATCH /tickets/{id}`, `POST /tickets/{id}/status`, `PUT …/assignees`,
`PUT …/owner`, `POST …/comments`, `PATCH|DELETE /ticket-comments/{id}`, `POST|DELETE …/links`, `POST …/attachments`,
`PUT …/following`, `GET /ticket-notices`, `POST /ticket-notices/read`.

## Still to wire (lead-owned)
Router registration, `store/__init__.py` export, `contracts/openapi.json`, object-storage upload, Ctrl K indexing by
`#number`, and the drop-in components in `features/tickets/links.tsx` on stop, alarm, fix check, machine and line pages.
