# 179 Work orders that planners and techs actually use

Why: the work-orders module lists records, but a planner needs to see what is open, overdue and unassigned at a glance and act in bulk, and a tech needs "my jobs today". Stops, faults and work orders must link both ways.

Own: `features/work-orders/**`, `app/work-orders/**`, `app/my-work/**`, browser specs under your own names.

1. Two views of the same list: List (default for planners) and Board (columns by status: Open, Assigned, In progress, Waiting for parts, Done). Toggle remembered per user.
2. Filters that stay: line, machine, status, assignee, priority, overdue; saved as named views ("Line 1 overdue"); counts shown on each filter.
3. Act: assign, change status, set due date, add a note, one at a time or in bulk (select rows). Every change shows who and when.
4. Create from where the problem is: "Create work order" on a stop, a fault and a machine page, pre-filled (machine, fault, stop minutes, cited cause if any); the new order links back, and the stop shows its order.
5. "My work" for a tech: assigned to me, due today first, big targets on a phone.
6. Read-only toward the plant's CMMS: orders created here are Racklore's own; an export (CSV) is the hand-off. Say so on the page.
7. Tests first: specs for board/list toggle, a saved view, bulk assign, create from a stop and the back-link.

Done means: web tests, tsc, lint, your specs and `ui-regressions` pass (`--workers=1`). Normal PR. Report under 200 words.
