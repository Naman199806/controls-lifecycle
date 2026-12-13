# 195 Tickets everyone can see, with owner, assignee, comments and files

Why: work orders today are rows with an assignee. People need one shared ticket per problem that everyone on the plant can open, see who owns it and who is doing it, follow updates in comments, and attach photos, drawings or PLC screenshots. Inspiration: GitHub issues (number, status, timeline, side panel). Make it Racklore: plant words, line and machine first, phone-friendly.

Own: new `features/tickets/**`, `app/tickets/**`, `features/work-orders/**` (work orders become tickets), API routes/tables in `services/api` for tickets, comments, attachments and history, browser specs under your own names. Agents for 194, 196 to 199 run in parallel: stay in your files. Briefs 200 (routing) and 201 (projects) build on this after it merges: keep the model clean and documented.

## Decisions (fixed)
- **One ticket model.** Kinds: Work order, Quality hold, Rework, Controls check, Follow-up, Improvement idea. Existing work orders migrate to kind "Work order" with history kept; old URLs redirect.
- **Number per plant:** `#1042`, shown everywhere and searchable (Ctrl K).
- **Owner vs assignee:** Owner is accountable (usually the machine/area owner or a lead) and must exist; Assignee is doing the work (can be empty, can be several people). Both shown on the ticket and in lists.
- **Visible to everyone in the plant** (any role) unless marked Restricted (e.g. HR/safety incident), which limits it to owner, assignees and admins.
- **Statuses:** New → To do → In progress → Waiting (parts, vendor, approval: pick one) → Done → Verified (optional, for fixes that 185 checks). Closed reason: fixed, not a problem, duplicate (links to the other), won't fix.

## Ticket page (desktop and phone)
1. **Header:** `#1042 · Filler 2 · Capper torque fault`, status pill, kind, priority, line › machine breadcrumb.
2. **Timeline (main column):** the description first, then comments and events in time order: status changes, assignment, owner change, linked stop/alarm/PLC change, parts reserved, "verified by fix check". Comments in plain text with simple formatting (bold, lists, @mentions of people, #ticket links, machine links). Edit own comment (shows "edited"), no delete after 15 minutes (strike-through instead) so the record stays honest.
3. **Attachments:** drop, paste or take a photo on phone; images show inline with a thumbnail, PDFs and other files as cards. Limit 25 MB per file; images resized for phone view, original kept. Stored per tenant, never public links; demo uses sample files labelled sample.
4. **Side panel:** Owner, Assignees, Team (text field now; 200 makes it routed), Kind, Priority, Due, Line/Machine, Labels (plant-defined: e.g. safety, PM, changeover, recurring), Linked (stops, alarms, work orders, other tickets: "blocks", "caused by", "duplicate of"), Parts (from 198 when merged; until then a note), Project (filled by 201), Subscribe/Following.
5. **Following:** owner, assignees, commenters and @mentioned people follow automatically; in-app notification on new comment or status change (email/Teams preview only, nothing sent from demo).

## Lists
6. **Tickets list** per plant, per line and per machine: open/closed tabs with counts, filters (status, kind, owner, assignee, team, label, priority, line, machine, overdue, "mine", "following"), saved filters, sort, bulk change. Each row: number, title, kind, status, owner and assignee avatars, comment count, attachment icon, age.
7. **New ticket:** title, description, kind, line/machine, priority, owner (defaults to machine owner if known, else line owner), assignee, labels, attachments; "Create more" checkbox. Also from a stop, alarm, fix check or Ask the line answer, prefilled and linked.
8. Machine page and line page show their open tickets.

## Tests first
Unit tests for status rules, owner required, restricted visibility, comment edit window, numbering; API tests for comments/attachments/permissions; e2e: stop → ticket → comment with photo → assigned → done → verified; browser specs for list filters, ticket page, attachments, phone 390px, keyboard.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
