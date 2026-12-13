# 201 Projects: plan work as boards, tables and timelines

Depends on 195 (tickets). Start after 195 is merged.

Why: engineering projects exist per line (brief 124: kind, milestones, budget, payback, measured impact), but the work inside a project lives nowhere. Teams need to plan a shutdown, a changeover upgrade, a CAPA or a line install as a set of tickets they can see on a board, a table or a timeline. Inspiration: GitHub Projects (views, templates, fields, roadmap). Make it Racklore: plant words, ties to lines, machines, downtime and measured results.

Own: `features/projects/**`, `app/projects/**` and `app/lines/[id]/projects/**`, API routes for project views/fields/items in `services/api` (extend the brief 124 project routes, don't replace them), browser specs under your own names. `features/tickets/**` only to show the Project field. Other agents run in parallel: stay in your files.

## Decisions (fixed)
- A **project** keeps everything from brief 124 (kind, budget, milestones, payback, impact) and gains **items**: tickets (from 195) and simple draft items that can be turned into tickets.
- Projects can be per line or plant-wide (e.g. annual shutdown across 3 lines).
- Visible to everyone in the plant, like tickets; editing by members and admins.

## Build
1. **Templates** when creating: Planned shutdown, Changeover/retrofit, Quality CAPA (8D steps as items), New line install (uses 196's steps), Kaizen/improvement, Blank. Each sets statuses, fields and starter items; all editable.
2. **Views** (saved, named, per project; several per project):
   - **Board:** columns by status (or by team, owner, machine); drag cards; card shows number, title, owner/assignee, due, kind, attachment and comment counts; WIP limit per column optional.
   - **Table:** rows of items with editable fields inline; group by; sort; sum of estimates/cost.
   - **Timeline:** items with start and due dates as bars by week/month, milestones as markers, "today" line, drag to move dates; shutdown windows shaded.
3. **Fields:** built-in (status, owner, assignee, team, kind, priority, line, machine, start, due, milestone) plus custom (text, number, single select, date, cost). Filter bar with the same filters as the ticket list.
4. **Add items:** "+ Add item" at the bottom of any view (type a title: draft; or `#` to pick an existing ticket); bulk add from a ticket filter.
5. **Project home:** goal, line/machines, dates, budget vs spent, progress (done/total items, overdue), milestones, latest updates (status updates posted by the owner: on track / at risk / off track with a note), and the measured result from brief 124 when done.
6. **Projects list** per plant and per line: status, owner, progress, next milestone, at-risk flag.
7. **Ticket side panel** shows its project(s) and status within the project.
8. Phone: board scrolls horizontally with snap; table becomes cards; timeline read-only.

## Tests first
Unit tests for view config, grouping, timeline positions, template creation, progress math; API tests for items/fields/views; e2e: create shutdown project from template → add tickets → move on board → timeline dates → mark done with measured impact; browser specs for each view, drag on board, phone 390px.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
