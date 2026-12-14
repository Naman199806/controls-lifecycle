# Project board (brief 201)

Projects (brief 124) hold **items**: tickets (brief 195) or drafts that can become tickets. Work is shown as a **board**,
a **table** and a **timeline**, in saved, named **views** per project.

- **Tables** (`db/migrations/0201_project_board.sql`): `project_item`, `project_view`, `project_status_post`; `project` gains
  `goal` and `board` (statuses with WIP limits, custom fields, template, scope, shutdown windows); `ticket.project_id` now has its FK.
  A plant-wide project keeps a home `line_id` (brief 124 routes keep working) and `board.scope = "plant"`.
- **Store**: `packages/store/src/store/project_board.py`. **Routes**: `services/api/src/api/routes/project_board.py`
  (list in its docstring). A ticket's item keeps only its own status inside the project, dates and planning numbers; the ticket's
  title, owner, team, priority and counts are read live.
- **Web**: `apps/web/features/projects/` (`board-logic.ts` is the pure core; `templates.ts` the six templates). Until the lead wires
  the routes, items, views, fields and status posts are kept in the browser (`board-store.ts`, like tickets in brief 195).
- Nothing here uses an LLM, computes a KPI or money result, or writes to a PLC, MES or CMMS. The measured result is brief 124's.
